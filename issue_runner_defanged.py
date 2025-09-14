#!/usr/bin/env python3
"""
issue_runner_defanged.py

- Aggregates matches by repository (input JSON).
- Defangs .ru domains at issue creation time (replace ".ru" with "[.]ru").
- Skips repositories in SKIP_REPOS (Ajay312kumar/SwiftUI-Learning by default).
- Dry-run: writes per-repo issue payloads to /mnt/data/issue_payload_{owner}_{repo}.json
- --post: actually posts issues (requires GITHUB_TOKEN with issue write scope)

Usage:
    python issue_runner_defanged.py --input search_results_with_blame.json
    python issue_runner_defanged.py --input search_results_with_blame.json --post
    python issue_runner_defanged.py --input search_results_with_blame.json --target owner/repo

"""
from __future__ import annotations
import os
import re
import json
import argparse
import requests
from collections import defaultdict
from typing import List, Dict, Any

# Config
MEDIUM_URL = "https://medium.com/@itsmayank227/xcsset-malware-2025-updated-techniques-and-payloads-05153f666d04"
DEFAULT_INPUT = "search_results_with_blame.json"
SUMMARY_OUTPUT = "issues_created_summary.json"
SKIP_REPOS = {"Ajay312kumar/SwiftUI-Learning"}  # default skip list (you requested this)

GITHUB_API = "https://api.github.com"
GH_TOKEN = os.getenv("GITHUB_TOKEN")
HEADERS = {"Accept": "application/vnd.github+json"}
if GH_TOKEN:
    HEADERS["Authorization"] = f"token {GH_TOKEN}"

# -----------------------
# Helpers
# -----------------------
def load_input(path: str) -> List[Dict[str, Any]]:
    if not os.path.exists(path):
        raise SystemExit(f"Input file not found: {path}")
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    # support both list-form and {"items": [...]}
    if isinstance(data, dict) and "items" in data and isinstance(data["items"], list):
        return data["items"]
    if isinstance(data, list):
        return data
    raise SystemExit("Input JSON must be a list of match objects or a dict with an 'items' list.")

def normalize_repo_keys(item: Dict[str, Any]):
    # prefer repository.full_name
    repo_obj = item.get("repository")
    if isinstance(repo_obj, dict) and repo_obj.get("full_name"):
        parts = repo_obj["full_name"].split("/", 1)
        if len(parts) == 2:
            return parts[0], parts[1]

    # blame block
    blame = item.get("blame") or {}
    if blame.get("owner") and blame.get("repo"):
        return blame["owner"], blame["repo"]

    # parse html_url / raw_url
    html = item.get("html_url") or item.get("url") or item.get("raw_url")
    if html and "github.com" in html:
        parts = html.split("/")
        try:
            i = parts.index("github.com")
            return parts[i+1], parts[i+2]
        except Exception:
            pass
    return None, None

def group_by_repo(items: List[Dict[str, Any]]):
    grouped = defaultdict(list)
    unknown = []
    for it in items:
        owner, repo = normalize_repo_keys(it)
        if owner and repo:
            grouped[(owner, repo)].append(it)
        else:
            unknown.append(it)
    return grouped, unknown

# -----------------------
# Defanging: replace ".ru" with "[.]ru" (case-insensitive)
# -----------------------
RU_RE = re.compile(r'\.ru\b', re.IGNORECASE)

def defang_text(s: str | None) -> str:
    if s is None:
        return ""
    # replace .ru -> [.]ru everywhere in text
    return RU_RE.sub("[.]ru", str(s))

# -----------------------
# Issue body builder (defangs matched_line and decoded_output)
# -----------------------
def preview_text(s: str | None, limit: int = 1200):
    if s is None:
        return ""
    s = str(s)
    return s if len(s) <= limit else s[:limit] + "\n\n...[truncated]"

def build_issue_body(repo_full: str, items: List[Dict[str, Any]],
                     medium_url: str = MEDIUM_URL,
                     include_full_decoded: bool = False) -> str:
    lines = []
    lines.append(f"## Possible XCSSET-like payloads detected in **{repo_full}**")
    lines.append("")
    lines.append(
        "An automated scan detected obfuscated `echo | base64 -D` payloads in this repository. "
        "This report aims to assist triage and provides evidence and high-level impact details. "
        "If you are not the repo owner/maintainer, please forward to the appropriate contact."
    )
    lines.append("")
    lines.append("---")
    lines.append("")

    for idx, it in enumerate(items, 1):
        path = it.get("path") or it.get("file") or it.get("name") or "<unknown path>"
        html_url = it.get("html_url") or it.get("url") or it.get("raw_url")
        sha = it.get("sha")
        line_number = it.get("line_number")
        # defang matched_line and decoded_output now
        matched_line = defang_text(it.get("matched_line") or "")
        base64_count = int(it.get("base64_count", matched_line.count("base64 -D") if matched_line else 0))
        encoded_string = it.get("encoded_string") or ""
        decoded_output = defang_text(it.get("decoded_output") or "")
        decoded_steps = it.get("decoded_steps", []) or []

        lines.append(f"### {idx}. File: `{path}`")
        if html_url:
            # also defang URL display (so .ru domains are defanged in the issue)
            lines.append(f"- **Location (blob):** {defang_text(html_url)}")
        if sha:
            lines.append(f"- **Blob SHA:** `{sha}`")
        if line_number:
            lines.append(f"- **Line number:** {line_number}")
        lines.append("")
        lines.append("- **Matched line (snippet):**")
        lines.append("```")
        lines.append(preview_text(matched_line, 900))
        lines.append("```")
        lines.append("")
        lines.append(f"- **Base64 decode count:** `{base64_count}` (number of `| base64 -D` pipes found)")
        if encoded_string:
            # do not defang encoded base64 strings (they don't contain .ru in cleartext)
            lines.append(f"- **Encoded string (preview):** `{preview_text(encoded_string, 500)}`")
        if decoded_output:
            lines.append("- **Decoded payload (preview):**")
            lines.append("```")
            if include_full_decoded:
                lines.append(decoded_output)
            else:
                lines.append(preview_text(decoded_output, 2000))
            lines.append("```")
        else:
            lines.append("- **Decoded payload:** _(empty or decode error)_")

        # show a few intermediate steps (defanged)
        if decoded_steps:
            lines.append(f"- **Intermediate decode steps:** (first {min(3, len(decoded_steps))} shown)")
            for i, step in enumerate(decoded_steps[:3], start=1):
                lines.append(f"  - step {i}: `{preview_text(defang_text(step), 400)}`")
        lines.append("")
        lines.append("---")
        lines.append("")

    # impact summary
    lines.append("## High-level impact (summary, non-actionable)")
    lines.append("")
    lines.append(
        "The observed payloads are *obfuscated* and invoke remote commands when executed. "
        "Based on the decoded payloads and public XCSSET patterns, this behavior may enable:"
    )
    lines.append("")
    lines.append("- Remote code execution during developer workflows or automated builds (e.g., invoked in Xcode project scripts).")
    lines.append("- Silent execution of shell commands that download and run further payloads.")
    lines.append("- Potential exfiltration of sensitive user data from macOS devices where malicious components run, such as:")
    lines.append("  - Browser data (cookies, stored tokens, autofill),")
    lines.append("  - Local app data (notes or other files),")
    lines.append("  - Credentials stored in insecure locations (Keychain requires escalation).")
    lines.append("")
    lines.append("**Important:** this is a high-level impact summary. The issue intentionally omits step-by-step instructions to avoid enabling abuse.")
    lines.append("")
    lines.append("## Evidence & recommended next steps")
    lines.append("")
    lines.append("Suggested triage (in order):")
    lines.append("1. Verify the file(s) and commit(s) listed above with owners.")
    lines.append("2. If malicious or unauthorized, remove the offending lines and revert commits.")
    lines.append("3. Rotate any secrets and inspect CI/build logs for unexpected connections or commands.")
    lines.append("4. Notify downstream consumers if builds could have executed remote payloads.")
    lines.append("5. Contact reporter for coordinated disclosure if desired.")
    lines.append("")
    if medium_url:
        lines.append("## Additional reading")
        lines.append("")
        lines.append(f"- Technical write-up by reporter: {defang_text(medium_url)}")
        lines.append("")
    lines.append("## Contact / disclosure")
    lines.append("")
    lines.append("- This report was generated by automated tooling. If you're the maintainer and want coordinated disclosure, reply here or follow the project's security process.")
    lines.append("- The reporter's write-up is linked above for further context.")
    lines.append("")
    lines.append("_This issue intentionally omits exploitation steps._")
    return "\n".join(lines)

# -----------------------
# GitHub helpers
# -----------------------
def find_existing_issue(owner: str, repo: str, title: str) -> str | None:
    url = f"{GITHUB_API}/repos/{owner}/{repo}/issues"
    params = {"state": "open", "per_page": 100}
    r = requests.get(url, headers=HEADERS, params=params)
    if r.status_code != 200:
        return None
    for iss in r.json():
        if iss.get("title") == title:
            return iss.get("html_url")
    return None

def create_issue(owner: str, repo: str, title: str, body: str, labels: List[str] | None = None) -> str:
    if not GH_TOKEN:
        raise SystemExit("GITHUB_TOKEN not set; cannot create issues.")
    url = f"{GITHUB_API}/repos/{owner}/{repo}/issues"
    payload = {"title": title, "body": body}
    if labels:
        payload["labels"] = labels
    r = requests.post(url, headers=HEADERS, json=payload)
    if r.status_code in (200, 201):
        return r.json().get("html_url")
    else:
        raise RuntimeError(f"Failed to create issue {owner}/{repo}: {r.status_code} {r.text}")

# -----------------------
# Main flow
# -----------------------
def main():
    parser = argparse.ArgumentParser(description="Create aggregated GitHub issues from scan results (defang .ru, skip some repos).")
    parser.add_argument("--input", "-i", default=DEFAULT_INPUT, help="Input JSON (default: search_results_with_blame.json)")
    parser.add_argument("--target", "-t", help="Optional single repo test-run (owner/repo). If omitted, process all repos.")
    parser.add_argument("--post", action="store_true", help="Actually post issues to GitHub (requires GITHUB_TOKEN). Default: dry-run.")
    parser.add_argument("--labels", "-l", nargs="*", help="Optional labels to add to created issues.")
    parser.add_argument("--include-full-decoded", action="store_true", help="Include full decoded payloads in the issue body (caution).")
    parser.add_argument("--skip", "-s", nargs="*", help="Extra repos to skip. Format owner/repo")
    args = parser.parse_args()

    # extend skip set from CLI
    skip_set = set(SKIP_REPOS)
    if args.skip:
        skip_set.update(args.skip)

    items = load_input(args.input)
    grouped, unknown = group_by_repo(items)

    # apply target filter
    if args.target:
        if "/" not in args.target:
            raise SystemExit("Target must be owner/repo.")
        owner, repo = args.target.split("/", 1)
        key = (owner, repo)
        if key not in grouped:
            print(f"[!] No matches found for target {args.target} in {args.input}. Exiting.")
            return
        grouped = {key: grouped[key]}

    print(f"[i] Repos discovered: {len(grouped)}; Unknown items: {len(unknown)}; Skipping: {len(skip_set)} repos")

    summary = {"created": [], "skipped": [], "dry_run_payloads": []}

    for (owner, repo), matches in list(grouped.items()):
        repo_full = f"{owner}/{repo}"
        if repo_full in skip_set:
            print(f"[i] Skipping {repo_full} (in skip list).")
            summary["skipped"].append({"owner_repo": repo_full, "reason": "skip_list"})
            continue

        title = f"[Security] Possible XCSSET-like payloads detected ({len(matches)} match(es))"
        # Build defanged body
        body = build_issue_body(repo_full, matches, medium_url=MEDIUM_URL, include_full_decoded=args.include_full_decoded)

        # Prepare payload and save dry-run file
        payload_obj = {"owner_repo": repo_full, "title": title, "body": body, "matches_count": len(matches)}
        safe_filename = f"issue_payload_{owner}_{repo}.json".replace("/", "_")
        outdir = "/mnt/data" if os.path.exists("/mnt/data") else "."
        outpath = os.path.join(outdir, safe_filename)
        with open(outpath, "w", encoding="utf-8") as f:
            json.dump(payload_obj, f, indent=2)
        summary["dry_run_payloads"].append(outpath)
        print(f"[i] Dry-run payload saved: {outpath}")

        if args.post:
            # Verify token perms by attempting to check existing issues (non-fatal)
            existing = find_existing_issue(owner, repo, title)
            if existing:
                print(f"[!] Existing open issue found for {repo_full}: {existing}. Skipping creation.")
                summary["skipped"].append({"owner_repo": repo_full, "reason": "existing_issue", "existing": existing})
                continue
            try:
                issue_url = create_issue(owner, repo, title, body, labels=args.labels)
                print(f"[+] Created issue for {repo_full}: {issue_url}")
                summary["created"].append({"owner_repo": repo_full, "issue_url": issue_url})
            except Exception as e:
                print(f"[!] Failed to create issue for {repo_full}: {e}")
                summary["skipped"].append({"owner_repo": repo_full, "error": str(e)})

    # Save summary
    with open(SUMMARY_OUTPUT, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)
    print(f"[✓] Summary written to {SUMMARY_OUTPUT}")
    print(f"[i] Dry-run payloads: {summary['dry_run_payloads']}")

if __name__ == "__main__":
    main()
