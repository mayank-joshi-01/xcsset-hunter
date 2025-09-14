import json
import requests
import re
import os
import base64

SEARCH_PATTERN = re.compile(r'echo\s+([A-Za-z0-9+/=]+).*?(base64\s+-D)+', re.IGNORECASE)

def returnFileItems(filename):
    """Read matches.json and return list of repo items (with all metadata)."""
    with open(filename, "r", encoding="utf-8") as f:
        data = json.load(f)

    items = []
    for item in data.get("items", []):
        html_url = item.get("html_url")
        if html_url:
            # Convert html_url -> raw content URL
            raw_url = html_url.replace("github.com", "raw.githubusercontent.com").replace("/blob/", "/")
            item["raw_url"] = raw_url
            items.append(item)
    return items

def decode_payload(encoded_str, count):
    """Decode base64 string multiple times based on count."""
    decoded = encoded_str
    try:
        for _ in range(count):
            decoded = base64.b64decode(decoded).decode(errors="ignore")
    except Exception as e:
        decoded = f"Decoding error: {str(e)}"
    return decoded

def downloadAndSearch(items, output_file="search_results.json", output_dir="downloads"):
    """Download files, search regex, and store results with decoded payloads."""
    os.makedirs(output_dir, exist_ok=True)
    results = []

    for entry in items:
        url = entry["raw_url"]
        print(f"[+] Downloading: {url}")

        resp = requests.get(url)
        if resp.status_code != 200:
            print(f"    Failed ({resp.status_code})")
            continue

        filename = url.split("/")[-1]
        file_path = os.path.join(output_dir, filename)

        with open(file_path, "w", encoding="utf-8") as f:
            f.write(resp.text)

        # Search each line
        for lineno, line in enumerate(resp.text.splitlines(), start=1):
            match = SEARCH_PATTERN.search(line)
            if match:
                encoded_str = match.group(1)
                base64_count = line.count("base64 -D")

                decoded_output = decode_payload(encoded_str, base64_count)

                # Copy all original keys
                match_entry = dict(entry)
                # Add additional details
                match_entry.update({
                    "line_number": lineno,
                    "matched_line": line.strip(),
                    "base64_count": base64_count,
                    "encoded_string": encoded_str,
                    "decoded_output": decoded_output
                })
                results.append(match_entry)

    # Save results
    with open(output_file, "w", encoding="utf-8") as f:
        json.dump(results, f, indent=4)

    print(f"\n[✓] Search results saved to {output_file}")

if __name__ == "__main__":
    items = returnFileItems("matches.json")
    downloadAndSearch(items)
