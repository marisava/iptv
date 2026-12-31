#!/usr/bin/env python3
"""Daily, rate-limited discovery of Ukrainian/Russian/Belarusian IPTV candidates.

Candidates are written separately for review; public reachability is NOT proof
that a stream is authorized, so this script never adds candidates to iptv.m3u.
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import URLError, HTTPError

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
DOCS.mkdir(exist_ok=True)
UA = "https://iptv-org.github.io/iptv/languages/ukr.m3u"
RU = "https://iptv-org.github.io/iptv/languages/rus.m3u"
BE = "https://iptv-org.github.io/iptv/languages/bel.m3u"
SOURCES = [("Українська", UA), ("Російська", RU), ("Білоруська", BE)]
USER_AGENT = "Mozilla/5.0 (compatible; IPTVChannelDiscovery/1.0)"
MAX_SOURCE_BYTES = 25 * 1024 * 1024
MAX_CHECKS_PER_RUN = 60
TIMEOUT = 8

def get(url: str, limit: int | None = None) -> bytes:
    req = Request(url, headers={"User-Agent": USER_AGENT, "Accept": "*/*"})
    with urlopen(req, timeout=TIMEOUT) as response:
        return response.read(limit) if limit else response.read()

def attrs(line: str) -> dict[str, str]:
    return {m.group(1).lower(): m.group(2).strip()
            for m in re.finditer(r'([\\w-]+)="([^"]*)"', line)}

def parse(data: bytes, language: str, source: str) -> list[dict[str, str]]:
    rows, meta = [], None
    for raw in data.decode("utf-8-sig", errors="replace").splitlines():
        line = raw.strip()
        if line.startswith("#EXTINF:"):
            meta = attrs(line)
            meta["name"] = line.rsplit(",", 1)[-1].strip()
            meta["language"] = language
            meta["discovery_source"] = source
        elif line and not line.startswith("#") and meta is not None:
            if line.startswith(("https://", "http://")):
                item = dict(meta)
                item["url"] = line
                rows.append(item)
            meta = None
    return rows

def reachable(url: str) -> bool:
    # A tiny ranged GET is more reliable than HEAD for HLS endpoints.
    req = Request(url, headers={"User-Agent": USER_AGENT, "Range": "bytes=0-0"})
    try:
        with urlopen(req, timeout=TIMEOUT) as response:
            response.read(1)
            return 200 <= response.status < 400
    except (HTTPError, URLError, TimeoutError, OSError, ValueError):
        return False

def main() -> int:
    all_rows, errors = [], {}
    for language, source in SOURCES:
        try:
            data = get(source, MAX_SOURCE_BYTES)
            rows = parse(data, language, source)
            print(f"{language}: {len(rows)} candidates fetched")
            all_rows.extend(rows)
        except (HTTPError, URLError, TimeoutError, OSError, ValueError) as exc:
            errors[source] = str(exc)
            print(f"WARNING: {source}: {exc}")

    unique, seen = [], set()
    for row in all_rows:
        key = row["url"]
        if key not in seen:
            seen.add(key)
            unique.append(row)

    checked, active = 0, []
    for row in unique:
        if checked >= MAX_CHECKS_PER_RUN:
            break
        checked += 1
        if reachable(row["url"]):
            active.append(row)
        time.sleep(0.2)

    # Do not claim licensing: these are discovery candidates for review only.
    lines = ["#EXTM3U"]
    for row in active:
        name = (row.get("name") or row.get("tvg-name") or "Без назви").replace('"', "'")
        attrs_out = []
        for key in ("tvg-id", "tvg-name", "tvg-logo", "group-title"):
            value = row.get(key, "").replace('"', "'")
            if value:
                attrs_out.append(f'{key}="{value}"')
        lines.append("#EXTINF:-1" + ((" " + " ".join(attrs_out)) if attrs_out else "") + "," + name)
        lines.append(row["url"])
    (DOCS / "discovery_candidates.m3u").write_text("\n".join(lines) + "\n", encoding="utf-8")
    report = {
        "generated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "source_count": len(SOURCES),
        "unique_candidates_found": len(unique),
        "streams_checked": checked,
        "reachable_candidates": len(active),
        "check_limit_per_run": MAX_CHECKS_PER_RUN,
        "errors": errors,
        "notice": "Reachability does not establish permission or licensing. Review each candidate before adding it to the main playlist.",
    }
    (DOCS / "discovery_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
