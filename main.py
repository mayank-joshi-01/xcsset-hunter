#!/usr/bin/env python3
"""
Fetch all pages of a GitHub code search query without exceeding a 10 requests/minute
rate (safe default). Stores all returned items into a JSON file.

Usage:
  # set token in env or pass with --token
  export GITHUB_TOKEN="ghp_..."
  python3 fetch_all_search_results.py \
    --query 'echo "base64 -D" filename:project.pbxproj' \
    --out results.json

Notes:
- GitHub Search API will return at most 1000 results for a given search.
- This script uses per_page=100 to minimize requests.
- It respects a conservative limit of 10 requests/minute (6s between requests) and
  also checks X-RateLimit-* headers to pause until reset when necessary.
"""
import os
import time
import math
import json
import argparse
import requests
from datetime import datetime

def now_iso():
    return datetime.utcnow().replace(microsecond=0).isoformat() + "Z"

def sleep_for(seconds, reason=None):
    if reason:
        print(f"Sleeping {seconds:.1f}s ({reason})...")
    else:
        print(f"Sleeping {seconds:.1f}s...")
    time.sleep(seconds)

def fetch_all(query, token, per_page=100, out_path="results.json", max_requests_per_minute=10):
    headers = {
        "Authorization": f"token {token}",
        "Accept": "application/vnd.github.v3+json",
        "User-Agent": "fetch-search-script"
    }
    base_url = "https://api.github.com/search/code"
    page = 1
    all_items = []
    request_count = 0
    sleep_interval = max(60.0 / max_requests_per_minute, 6.1)  # ~6s between requests for 10/min

    # First request to get total_count
    params = {"q": query, "per_page": per_page, "page": page}
    print(f"Running initial request (page {page})...")
    resp = requests.get(base_url, headers=headers, params=params)
    request_count += 1

    # handle common errors / rate-limit
    if resp.status_code == 403:
        # check for rate limit headers
        reset = resp.headers.get("X-RateLimit-Reset")
        if reset:
            reset = int(reset)
            wait = max(reset - int(time.time()) + 5, 10)
            sleep_for(wait, "rate limit reached (X-RateLimit-Reset)")
            resp = requests.get(base_url, headers=headers, params=params)
            request_count += 1
        else:
            # general backoff
            sleep_for(60, "received 403; backing off")
            resp = requests.get(base_url, headers=headers, params=params)
            request_count += 1

    if resp.status_code != 200:
        # try to show helpful info and exit
        try:
            j = resp.json()
        except Exception:
            j = {"message": resp.text}
        raise SystemExit(f"Initial request failed: {resp.status_code} - {j}")

    data = resp.json()
    total_count = data.get("total_count", 0)
    print(f"Total_count reported by API: {total_count}")
    items = data.get("items", [])
    all_items.extend(items)

    # calculate max pages (GitHub caps search results to 1000)
    effective_total = min(total_count, 1000)
    max_pages = math.ceil(effective_total / per_page) if effective_total > 0 else 0
    print(f"Fetching up to {effective_total} results across {max_pages} pages (per_page={per_page})")

    page = 2
    while page <= max_pages:
        params = {"q": query, "per_page": per_page, "page": page}
        # Respect header-based remaining allowance if present
        remaining = resp.headers.get("X-RateLimit-Remaining")
        reset = resp.headers.get("X-RateLimit-Reset")
        if remaining is not None:
            try:
                remaining = int(remaining)
            except ValueError:
                remaining = None
        if remaining is not None and remaining <= 1 and reset:
            reset = int(reset)
            wait = max(reset - int(time.time()) + 5, sleep_interval)
            sleep_for(wait, "approaching rate limit (X-RateLimit-Remaining <= 1)")
        else:
            # enforce minimal spacing to ensure <= max_requests_per_minute
            sleep_for(sleep_interval, f"respecting {max_requests_per_minute}/minute limit")

        print(f"Fetching page {page} ...")
        resp = requests.get(base_url, headers=headers, params=params)
        request_count += 1

        # handle secondary rate limit or temporary blocks with backoff
        if resp.status_code == 202:
            # search is being indexed, wait and retry
            sleep_for(5, "search still being indexed (202); retrying")
            resp = requests.get(base_url, headers=headers, params=params)
            request_count += 1

        if resp.status_code == 403:
            # possibly rate-limited or secondary limit triggered
            j = {}
            try:
                j = resp.json()
            except Exception:
                pass
            msg = j.get("message", "")
            if "rate limit" in msg.lower() or "secondary rate" in msg.lower() or "abuse" in msg.lower():
                reset = resp.headers.get("X-RateLimit-Reset")
                if reset:
                    reset = int(reset)
                    wait = max(reset - int(time.time()) + 5, 30)
                    sleep_for(wait, "rate-limited; waiting until X-RateLimit-Reset")
                    resp = requests.get(base_url, headers=headers, params=params)
                    request_count += 1
                else:
                    # exponential backoff
                    backoff = 30
                    while resp.status_code == 403 and backoff <= 600:
                        sleep_for(backoff, "403: backing off")
                        resp = requests.get(base_url, headers=headers, params=params)
                        request_count += 1
                        backoff *= 2

        if resp.status_code != 200:
            try:
                j = resp.json()
            except Exception:
                j = {"message": resp.text}
            print(f"Warning: page {page} returned {resp.status_code}: {j}")
            # decide to break or continue; we'll break to avoid infinite looping
            break

        data = resp.json()
        items = data.get("items", [])
        if not items:
            print(f"No items on page {page}; stopping early.")
            break

        all_items.extend(items)
        print(f"Collected {len(all_items)} / {effective_total} items so far.")
        page += 1

    # Save output
    out_obj = {
        "query": query,
        "fetched_at": now_iso(),
        "reported_total_count": total_count,
        "saved_items_count": len(all_items),
        "items": all_items,
    }
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(out_obj, f, indent=2)
    print(f"Done. Saved {len(all_items)} items to {out_path}. Total HTTP requests: {request_count}")

def main():
    p = argparse.ArgumentParser(description="Fetch all GitHub code search results while respecting rate limits.")
    p.add_argument("--query", required=True, help="Search query (put filename:... etc in the query)")
    p.add_argument("--token", default=os.getenv("GITHUB_TOKEN"), help="GitHub token (or set GITHUB_TOKEN env var)")
    p.add_argument("--per-page", type=int, default=100, choices=[30,50,100], help="Results per page (100 recommended)")
    p.add_argument("--out", default="results.json", help="Output JSON file")
    p.add_argument("--max-requests-per-minute", type=int, default=10, help="Max requests per minute to respect")
    args = p.parse_args()

    # token = ""

    # if not args.token:
    #     raise SystemExit("Error: GitHub token not provided. Set GITHUB_TOKEN or pass --token")

    fetch_all(args.query, args.token, per_page=args.per_page, out_path=args.out, max_requests_per_minute=args.max_requests_per_minute)

if __name__ == "__main__":
    main()


    # python3 fetch_all_search_results.py --query 'echo "base64 -D" filename:project.pbxproj' --out matches.json

