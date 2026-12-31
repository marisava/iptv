#!/usr/bin/env python3
"""Discover public playlist sources and channel candidates.

Newly found repositories and provider playlists are candidates, not trusted
sources. Provider-restricted feeds are recorded but never fetched. A reachable
URL is not evidence of redistribution permission.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
DOCS.mkdir(exist_ok=True)
REGISTRY_PATH = ROOT / "scripts" / "source_registry.json"
CANDIDATES_PATH = DOCS / "source_candidates.json"
USER_AGENT = "Mozilla/5.0 (compatible; IPTVChannelDiscovery/2.0)"
TIMEOUT = 12
MAX_SOURCE_BYTES = 20 * 1024 * 1024
MAX_CHECKS_PER_RUN = 100
MAX_REPOS_PER_QUERY = 12
MAX_M3U_PER_REPO = 5
MAX_SOURCES_TO_SCAN = 40
SEARCH_QUERIES = [
    "iptv playlist m3u",
    "ukraine tv playlist m3u",
    "russian language tv playlist m3u",
    "belarus tv playlist m3u",
]

def request_bytes(url: str, limit: int = MAX_SOURCE_BYTES, accept: str = "*/*") -> bytes:
    req = Request(url, headers={"User-Agent": USER_AGENT, "Accept": accept})
    with urlopen(req, timeout=TIMEOUT) as response:
        return response.read(limit + 1)

def attrs(line: str) -> dict[str, str]:
    return {m.group(1).lower(): m.group(2).strip()
            for m in re.finditer(r'([\w-]+)="([^"]*)"', line)}

def parse_m3u(data: bytes, source: str, source_status: str, source_language: str = "") -> list[dict[str, str]]:
    rows, meta = [], None
    for raw in data.decode("utf-8-sig", errors="replace").splitlines():
        line = raw.strip()
        if line.startswith("#EXTINF:"):
            meta = attrs(line)
            meta["name"] = line.rsplit(",", 1)[-1].strip()
            meta["discovery_source"] = source
            meta["source_status"] = source_status
            meta["source_language"] = source_language
        elif line and not line.startswith("#") and meta is not None:
            if line.startswith(("https://", "http://")):
                row = dict(meta)
                row["url"] = line
                rows.append(row)
            meta = None
    return rows

def relevant(row: dict[str, str]) -> bool:
    lang = " ".join(row.get(k, "") for k in ("tvg-language", "language", "audio-language")).lower()
    country = " ".join(row.get(k, "") for k in ("tvg-country", "country")).lower()
    name = row.get("name", "") + " " + row.get("tvg-name", "")
    # Strong metadata matches.
    if any(x in lang for x in ("ukr", "ukrain", "rus", "russian", "bel", "belarus")):
        return True
    if any(x in country for x in ("ua", "ukraine", "by", "belarus")):
        return True
    # Ukrainian-specific letters provide a useful, conservative name signal.
    if re.search(r"[іїєґІЇЄҐ]", name):
        return True
    # Cyrillic channel names are retained as candidates; language is confirmed later.
    if re.search(r"[А-Яа-яЁё]", name):
        return True
    return False

def reachable(url: str) -> bool:
    req = Request(url, headers={"User-Agent": USER_AGENT, "Range": "bytes=0-1023"})
    try:
        with urlopen(req, timeout=TIMEOUT) as response:
            response.read(1024)
            return 200 <= response.status < 400
    except (HTTPError, URLError, TimeoutError, OSError, ValueError):
        return False

def probe_video(url: str) -> tuple[bool, str]:
    """Use ffprobe to confirm the URL exposes a decodable video stream."""
    executable = shutil.which("ffprobe")
    if not executable:
        return False, "ffprobe is not installed"
    command = [
        executable, "-v", "error",
        "-rw_timeout", "12000000",
        "-analyzeduration", "6000000",
        "-probesize", "6000000",
        "-show_entries", "stream=codec_type,codec_name",
        "-of", "json", url,
    ]
    try:
        result = subprocess.run(
            command, capture_output=True, text=True, timeout=18, check=False
        )
        if result.returncode != 0:
            detail = (result.stderr or "ffprobe failed").strip().splitlines()
            return False, detail[-1][:240] if detail else "ffprobe failed"
        payload = json.loads(result.stdout or "{}")
        streams = payload.get("streams", [])
        video = [x for x in streams if x.get("codec_type") == "video"]
        if not video:
            return False, "No video stream detected"
        return True, ",".join(sorted({x.get("codec_name", "unknown") for x in video}))
    except subprocess.TimeoutExpired:
        return False, "ffprobe timed out after 18 seconds"
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        return False, str(exc)[:240]


def discover_github_sources() -> list[dict[str, str]]:
    found: dict[str, dict[str, str]] = {}
    for query in SEARCH_QUERIES:
        api = "https://api.github.com/search/repositories?q=" + quote(query) + "&sort=updated&per_page=" + str(MAX_REPOS_PER_QUERY)
        try:
            payload = json.loads(request_bytes(api, 4_000_000, "application/vnd.github+json"))
            for repo in payload.get("items", []):
                full_name = repo.get("full_name", "")
                branch = repo.get("default_branch", "main")
                if not full_name or repo.get("archived") or repo.get("fork"):
                    continue
                tree_url = f"https://api.github.com/repos/{full_name}/git/trees/{quote(branch, safe='')}?recursive=1"
                try:
                    tree = json.loads(request_bytes(tree_url, 8_000_000, "application/vnd.github+json"))
                except Exception:
                    continue
                added = 0
                for node in tree.get("tree", []):
                    path = node.get("path", "")
                    low = path.lower()
                    if node.get("type") != "blob" or not low.endswith((".m3u", ".m3u8")):
                        continue
                    if any(part in low for part in (".github/", "node_modules/", "archive/", "backup/")):
                        continue
                    raw_url = f"https://raw.githubusercontent.com/{full_name}/{branch}/{path}"
                    found[raw_url] = {
                        "name": f"GitHub: {full_name}/{path}",
                        "url": raw_url,
                        "status": "discovered_unverified",
                        "type": "github_repository",
                        "repository": full_name,
                    }
                    added += 1
                    if added >= MAX_M3U_PER_REPO:
                        break
        except Exception as exc:
            print(f"GitHub discovery warning for {query!r}: {exc}")
    return list(found.values())

def load_registry() -> list[dict[str, str]]:
    data = json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
    return data.get("sources", [])

def main() -> int:
    registry = load_registry()
    discovered = discover_github_sources()
    previous = []
    if CANDIDATES_PATH.exists():
        try:
            previous = json.loads(CANDIDATES_PATH.read_text(encoding="utf-8")).get("sources", [])
        except (OSError, ValueError):
            previous = []
    # Prioritize the curated registry, then retain recent discoveries. The
    # scan cap prevents a growing GitHub search index from making Actions slow.
    source_map = {}
    for source in registry:
        if source.get("url"):
            source_map[source["url"]] = source
    for source in discovered:
        source_map.setdefault(source["url"], source)
    for source in previous:
        if source.get("url"):
            source_map.setdefault(source["url"], source)

    scan_sources = list(source_map.values())[:MAX_SOURCES_TO_SCAN]
    all_rows, errors = [], {}
    scanned_sources = 0
    for source in scan_sources:
        if source.get("fetch", True) is False:
            continue
        url = source.get("url", "")
        if not url.startswith("https://"):
            errors[url] = "Skipped: source must use HTTPS"
            continue
        scanned_sources += 1
        try:
            data = request_bytes(url)
            if len(data) > MAX_SOURCE_BYTES:
                raise ValueError("Playlist exceeds size limit")
            rows = parse_m3u(data, url, source.get("status", "discovered_unverified"), source.get("language", ""))
            all_rows.extend(row for row in rows if relevant(row))
            print(f"{source.get('name', url)}: {len(rows)} total, {sum(relevant(x) for x in rows)} relevant candidates")
        except (HTTPError, URLError, TimeoutError, OSError, ValueError) as exc:
            errors[url] = str(exc)

    unique, seen = [], set()
    for row in all_rows:
        key = row["url"]
        if key not in seen:
            seen.add(key)
            unique.append(row)

    active, checked = [], 0
    probe_errors = {}
    for row in unique:
        if checked >= MAX_CHECKS_PER_RUN:
            break
        checked += 1
        if not reachable(row["url"]):
            probe_errors[row["url"]] = "HTTP reachability check failed"
            continue
        valid_video, probe_detail = probe_video(row["url"])
        if valid_video:
            row["video_probe"] = probe_detail
            active.append(row)
        else:
            probe_errors[row["url"]] = probe_detail
        time.sleep(0.15)

    allowed_languages = {"ukr", "rus", "bel"}
    publishable = [
        row for row in active
        if row.get("source_status") == "approved_public"
        and row.get("source_language", "").lower() in allowed_languages
    ]

    def playlist_text(rows):
        lines = ["#EXTM3U"]
        for row in rows:
            name = (row.get("name") or row.get("tvg-name") or "Без назви").replace('"', "'")
            keep = ("tvg-id", "tvg-name", "tvg-logo", "group-title")
            out_attrs = [f'{k}="{row[k].replace(chr(34), chr(39))}"' for k in keep if row.get(k)]
            lines.append("#EXTINF:-1" + ((" " + " ".join(out_attrs)) if out_attrs else "") + "," + name)
            lines.append(row["url"])
        return "\n".join(lines) + "\n"

    (DOCS / "discovery_candidates.m3u").write_text(playlist_text(active), encoding="utf-8")
    (DOCS / "approved_discovered_channels.m3u").write_text(playlist_text(publishable), encoding="utf-8")

    candidate_doc = {
        "updated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "discovery_method": "GitHub repository search and playlist tree scan",
        "sources": sorted(source_map.values(), key=lambda x: x.get("name", "")),
        "note": "Newly discovered sources require review before being trusted or used in public playlists.",
    }
    CANDIDATES_PATH.write_text(json.dumps(candidate_doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    report = {
        "generated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "registered_sources": len(registry),
        "discovered_playlist_sources": len(discovered),
        "source_scan_limit": MAX_SOURCES_TO_SCAN,
        "sources_scanned": scanned_sources,
        "unique_relevant_candidates": len(unique),
        "streams_checked": checked,
        "http_reachable_candidates": checked - sum(1 for v in probe_errors.values() if v == "HTTP reachability check failed"),\n        "video_verified_candidates": len(active),\n        "video_probe_failures": probe_errors,
        "auto_publishable_candidates": len(publishable),
        "check_limit_per_run": MAX_CHECKS_PER_RUN,
        "errors": errors,
        "notice": "Auto-published streams passed HTTP reachability and ffprobe video-stream detection. This does not establish redistribution permission or guarantee uninterrupted playback.",
    }
    (DOCS / "discovery_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
