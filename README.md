# XCSSET Hunter Toolkit

> A small, efficient toolkit to find obfuscated `echo | base64 -D` payloads in Xcode projects, decode suspicious lines for review, and optionally prepare **defanged** triage issues for maintainers.
> Yes, it scans `project.pbxproj`. Yes, it decodes multiple layers of base64. No, it will not hand attackers a cheat sheet. You're welcome.

---

## Table of contents
- [Overview](#overview)
- [Components](#components)
- [Installation](#installation)
- [Quick start](#quick-start)
- [Configuration](#configuration)
- [Workflow](#workflow)
- [Outputs](#outputs)
- [Safety and disclosure](#safety-and-disclosure)
- [Notes on XCSSET](#notes-on-xcsset)
- [Disclaimer](#disclaimer)
- [Contributing](#contributing)
- [License](#license)

---

## Overview
This project targets encoded shell payloads embedded in Xcode project files (for example `project.pbxproj`) and specifically looks for `echo <base64> | base64 -D` patterns — a common pattern observed in XCSSET variants and similar malicious build-time artifacts.

The workflow:
1. Fetch GitHub Code Search results (safe, paginated).  
2. Download matched files.  
3. Scan files for suspicious lines and count the number of `base64 -D` decode passes.  
4. Attempt multi-layer decoding.  
5. Aggregate and optionally produce **defanged** triage issues for maintainers to review.

No drama. Just evidence for maintainers so they can fix things.

---

## Components
- `main.py`  
  - Paginates GitHub Code Search results with conservative rate limiting and backoff (handles `403`/`202`) and writes a single JSON of items (up to the API cap) for downstream scanning.
- `download-infected-proj.py`  
  - Reads the search results JSON, downloads each matched file, finds lines matching `echo <base64> ... | base64 -D`, counts decode passes, decodes multiple layers, and writes consolidated findings to `search_results.json` and raw files to `downloads/`.
- `issue_runner_defanged.py`  
  - Groups matches by repository, defangs suspicious indicators (e.g. `.ru` → `[.]ru`), supports skip lists and labels, and can post per-repo issues with high-level, non-actionable summaries for maintainers.

---

## Installation
Requires Python **3.10+**.

Install dependencies:

```bash
python3 -m venv venv
source venv/bin/activate
pip install --upgrade pip
pip install requests
```

(We use `requests` for HTTP operations. Keep your environment neat. Also, don't hardcode tokens. Seriously.)

---

## Quick start

1. **Collect matches with GitHub Code Search** (conservative, paginated)
```bash
python3 main.py --query 'echo "base64 -D | base64 -D" filename:project.pbxproj' --out matches.json
```
OR (Another Type of encoding used of XCSSET Malware)
```bash
python3 main.py --query 'echo "xxd -p -r | xxd -p -r" filename:project.pbxproj' --out matches.json
```

2. **Download & scan matched files**
```bash
# Expects matches.json in working directory
python3 download-infected-proj.py
# Produces search_results.json and downloads/
```

3. **Aggregate & prepare defanged issues (dry-run)**
```bash
python3 issue_runner_defanged.py --input search_results.json
# Creates issue_payload_{owner}_{repo}.json files (dry-run)
```

4. **Post issues (only when authorized & ready)**
```bash
# Ensure GITHUB_TOKEN is set
python3 issue_runner_defanged.py --input search_results.json --post --labels "security triage"
```

---

## Configuration
- **Tokens**: Use environment variables (e.g. `GITHUB_TOKEN`). Do not store tokens in repo or output files.
- **Scope / targeting**:
  - `--target owner/repo` — test a single repo
  - `--skip owner/repo` — omit specific repos from runs
- **Evidence detail**:
  - Default is truncated, defanged previews. If you use `--include-full-decoded`, be cautious: full decoded payloads may contain sensitive indicators.

---

## Workflow (what the scripts actually do)
1. `main.py` queries GitHub Code Search, handles pagination and rate limits, and writes `matches.json`.
2. `download-infected-proj.py` downloads matched files into `downloads/`, uses a regex to find `echo ... | base64 -D` patterns, counts `base64 -D` occurrences (to infer decode layers), decodes iteratively, and creates `search_results.json` with metadata and previews.
3. `issue_runner_defanged.py` groups results per repository, defangs risky tokens (e.g., `example.ru` → `example[.]ru`), prepares human-friendly issue bodies, and optionally posts issues via the GitHub API.

---

## Outputs
- `matches.json` — full set of GitHub Code Search items, including API `total_count`.
- `downloads/` — raw copies of matched files for archival/review.
- `search_results.json` — consolidated findings with:
  - file metadata
  - matched line
  - base64 decode count
  - encoded string preview
  - decoded payload preview (truncated & defanged by default)
- `issue_payload_{owner}_{repo}.json` — per-repo dry-run payloads (title, body, match count) for manual review before posting.
- `issues_created_summary.json` — summary of created/skipped issues and paths to dry-run payloads.

---

## Safety and disclosure
- **Defanging by default.** The issue runner replaces obvious TLDs like `.ru` with `[.]ru` and does not include exploitation steps. It intentionally avoids step-by-step instructions.
- **Responsible use only.** Treat findings as **indicators**. Verify with repository owners and follow standard responsible disclosure policies.
- **Authorization**: Only run against repos you are authorized to scan in aggressive workflows. Use `--target` for narrow tests.

---

## Notes on XCSSET
XCSSET is a macOS malware family that has historically injected malicious build-time scripts into Xcode projects. Recent variants have used Base64 encoding and multiple obfuscation layers; hunting for `echo | base64 -D` pipelines in shared project files helps surface suspicious artifacts that warrant triage.

---

## Disclaimer
This toolkit is for **defensive research** and maintainer notification. It intentionally avoids providing actionable exploitation details. Use only with appropriate authorization. Keep tokens & secrets out of source control.

---

## Contributing
Contributions are welcome — open an issue or a PR. Keep changes defensive in nature and avoid adding features that could enable offensive misuse.

---

## License
Choose an appropriate license for your org/project (e.g., MIT). This README makes no claims — you pick the license and add it to the repo.

