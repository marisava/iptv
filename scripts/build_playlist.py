#!/usr/bin/env python3
"""Build filtered IPTV playlists and a compressed EPG guide.

Only standard-library modules are required. Source failures are isolated so one
unavailable playlist does not prevent the remaining outputs from being built.
"""
from __future__ import annotations

import gzip
import hashlib
import json
import re
import sys
import time
import unicodedata
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path
from urllib.error import URLError, HTTPError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
DOCS.mkdir(exist_ok=True)

USER_AGENT = "Mozilla/5.0 (compatible; IPTVPlaylistBuilder/1.0)"
TIMEOUT = 45
EPG_URL = "https://epg.one/epg.xml.gz"
EPG_OUTPUT_URL = "https://raw.githubusercontent.com/marisava/iptv/main/docs/epg.xml.gz"
ORG_TV_URL = "https://tva.org.ua/ip/test/org.m3u"
AVTO_IPTV_URL = "https://iptv.org.ua/iptv/avto.m3u"
ANTENNA_JSON_PART_URLS = [
    "https://raw.githubusercontent.com/marisava/iptv/main/docs/antenna-source-part-01.jsonpart",
    "https://raw.githubusercontent.com/marisava/iptv/main/docs/antenna-source-part-02.jsonpart",
    "https://raw.githubusercontent.com/marisava/iptv/main/docs/antenna-source-part-03.jsonpart",
    "https://raw.githubusercontent.com/marisava/iptv/main/docs/antenna-source-part-04.jsonpart",
    "https://raw.githubusercontent.com/marisava/iptv/main/docs/antenna-source-part-05.jsonpart",
]
ANTENNA_EPG_URL = "https://pls.antenna-tv.com/pl/fbvC2kDY9F.xml"

# Language/category policy: Ukrainian, Russian-language (regardless of country
# of origin), and Belarusian channels. No unrelated foreign-language channels.
SOURCES = {
    # Filter by broadcast language, not country of origin.
    "channels_ukr": ("Україномовні", "https://iptv-org.github.io/iptv/languages/ukr.m3u"),
    "channels_rus": ("Російськомовні", "https://iptv-org.github.io/iptv/languages/rus.m3u"),
    "channels_bel": ("Білоруськомовні", "https://iptv-org.github.io/iptv/languages/bel.m3u"),
    # These are video-on-demand catalogs, not live TV channel lists.
    "movies": ("Фільми VOD", "https://dearbulut.github.io/iptv/playlists/vod/movies.m3u"),
    "series": ("Серіали VOD", "https://dearbulut.github.io/iptv/playlists/vod/series.m3u"),
}

def download(url: str) -> bytes:
    req = Request(url, headers={"User-Agent": USER_AGENT, "Accept": "*/*"})
    with urlopen(req, timeout=TIMEOUT) as response:
        return response.read()

def parse_attributes(line: str) -> dict[str, str]:
    attrs = {}
    for match in re.finditer(r'([\w-]+)="([^"]*)"', line):
        attrs[match.group(1).lower()] = match.group(2).strip()
    return attrs

def parse_m3u(data: bytes, source: str) -> list[dict[str, str]]:
    text = data.decode("utf-8-sig", errors="replace")
    entries = []
    meta = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#EXTINF:"):
            title = line.rsplit(",", 1)[-1].strip() if "," in line else ""
            meta = parse_attributes(line)
            meta["name"] = title
            meta["source"] = source
        elif not line.startswith("#") and meta is not None:
            if line.startswith(("http://", "https://", "rtsp://", "rtmp://")):
                item = dict(meta)
                item["url"] = line
                entries.append(item)
            meta = None
    return entries

def norm(value: str) -> str:
    value = unicodedata.normalize("NFKD", value or "")
    value = "".join(c for c in value if not unicodedata.combining(c))
    value = value.lower().replace("ё", "е")
    value = re.sub(r"\b(hd|fhd|uhd|4k|sd|hevc|тест|test)\b", " ", value)
    value = re.sub(r"[^a-zа-яіїєґ0-9]+", " ", value)
    return " ".join(value.split())

def channel_key(item: dict[str, str]) -> str:
    return norm(item.get("tvg-name") or item.get("name", ""))

def deduplicate(items: list[dict[str, str]]) -> list[dict[str, str]]:
    seen = set()
    result = []
    for item in items:
        key = item.get("tvg-id", "").strip().lower() or (channel_key(item), item.get("url", ""))
        if key in seen:
            continue
        seen.add(key)
        result.append(item)
    return result

def deduplicate_streams(items: list[dict[str, str]]) -> list[dict[str, str]]:
    """Remove only identical stream URLs; keep alternate URLs for the same channel."""
    seen = set()
    result = []
    for item in items:
        url = item.get("url", "").strip()
        if not url or url in seen:
            continue
        seen.add(url)
        result.append(item)
    return result

def m3u_text(items: list[dict[str, str]], epg_url: bool = False) -> str:
    header = "#EXTM3U"
    if epg_url:
        header += f' x-tvg-url="{EPG_OUTPUT_URL}"'
    lines = [header]
    for item in items:
        attrs = []
        for key in ("tvg-id", "tvg-name", "tvg-logo", "group-title"):
            value = item.get(key, "").strip()
            if value:
                value = value.replace('"', "'")
                attrs.append(f'{key}="{value}"')
        name = (item.get("name") or item.get("tvg-name") or "Без назви").replace("\n", " ").strip()
        lines.append("#EXTINF:-1" + ((" " + " ".join(attrs)) if attrs else "") + "," + name)
        lines.append(item["url"])
    return "\n".join(lines) + "\n"

def save_m3u(filename: str, items: list[dict[str, str]], epg_url: bool = False) -> None:
    (DOCS / filename).write_text(m3u_text(items, epg_url), encoding="utf-8")

def build_epg(items: list[dict[str, str]]) -> dict[str, int]:
    raw = download(EPG_URL)
    if raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    root = ET.fromstring(raw)
    # Add the user-authorized Antena TV XMLTV feed without replacing the existing guide.
    antenna_cache = DOCS / "antena-epg.xml.gz"
    try:
        try:
            antenna_raw = download(ANTENNA_EPG_URL)
            if antenna_raw[:2] == b"\x1f\x8b":
                antenna_raw = gzip.decompress(antenna_raw)
            with gzip.open(antenna_cache, "wb", compresslevel=9) as cache_file:
                cache_file.write(antenna_raw)
        except Exception as download_exc:
            if not antenna_cache.exists():
                raise download_exc
            with gzip.open(antenna_cache, "rb") as cache_file:
                antenna_raw = cache_file.read()
            print(f"WARNING: Antena TV EPG refreshed from saved cache: {download_exc}", file=sys.stderr)
        antenna_root = ET.fromstring(antenna_raw)
        existing_channel_ids = {node.get("id", "") for node in root.findall("channel")}
        for node in antenna_root.findall("channel"):
            if node.get("id", "") not in existing_channel_ids:
                root.append(node)
                existing_channel_ids.add(node.get("id", ""))
        for node in antenna_root.findall("programme"):
            root.append(node)
        print(f"Antena TV EPG: {len(antenna_root.findall('channel'))} channels, {len(antenna_root.findall('programme'))} programmes")
    except Exception as exc:
        print(f"WARNING: Antena TV EPG unavailable: {exc}", file=sys.stderr)
    epg_channels = {}
    for channel in root.findall("channel"):
        cid = channel.get("id", "").strip()
        names = [norm(x.text or "") for x in channel.findall("display-name")]
        if cid:
            epg_channels[cid] = set(names)
    by_id = set(epg_channels)
    name_index: dict[str, list[str]] = {}
    for cid, names in epg_channels.items():
        for name in names:
            if name:
                name_index.setdefault(name, []).append(cid)

    matched = 0
    for item in items:
        current = item.get("tvg-id", "").strip()
        if current in by_id:
            matched += 1
            continue
        candidates = []
        for value in (item.get("tvg-name", ""), item.get("name", "")):
            key = norm(value)
            if key:
                candidates.extend(name_index.get(key, []))
            # Antena channel display names include the package prefix; XMLTV names often omit it.
            alias = re.sub(r"^(?:ANTENNA|КАДР)\s+", "", value, flags=re.IGNORECASE)
            alias_key = norm(alias)
            if alias_key and alias_key != key:
                candidates.extend(name_index.get(alias_key, []))
        if not candidates:
            # Conservative fallback: accept only a unique exact normalized name.
            continue
        chosen = sorted(set(candidates))
        if len(chosen) == 1:
            item["tvg-id"] = chosen[0]
            matched += 1

    output = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    with gzip.open(DOCS / "epg.xml.gz", "wb", compresslevel=9) as f:
        f.write(output)
    return {"epg_channels": len(epg_channels), "matched_channels": matched}

def main() -> int:
    all_lists: dict[str, list[dict[str, str]]] = {}
    errors = {}
    for key, (label, url) in SOURCES.items():
        try:
            all_lists[key] = parse_m3u(download(url), label)
            print(f"{key}: {len(all_lists[key])} entries")
        except (HTTPError, URLError, TimeoutError, OSError, ValueError) as exc:
            errors[key] = str(exc)
            all_lists[key] = []
            print(f"WARNING: source {key} unavailable: {exc}", file=sys.stderr)

    # ORG TV is explicitly authorized by the repository owner for inclusion.
    # Import every parsed channel entry, including currently offline streams;
    # stream health is monitored separately and must not erase source entries.
    org_channels = []
    try:
        org_channels = parse_m3u(download(ORG_TV_URL), "ORG TV — дозволене джерело")
        print(f"ORG TV: {len(org_channels)} entries imported")
    except (HTTPError, URLError, TimeoutError, OSError, ValueError) as exc:
        errors["org_tv"] = str(exc)
        print(f"WARNING: ORG TV source unavailable: {exc}", file=sys.stderr)

    # Import every record from the exact Antena JSON playlist supplied by the user.
    antenna_channels = []
    try:
        source_json = b"".join(download(url) for url in ANTENNA_JSON_PART_URLS)
        source_data = json.loads(source_json.decode("utf-8-sig", errors="replace"))
        for source_group in source_data.get("groups", []):
            group_name = str(source_group.get("name") or "Інше").replace('"', "'")
            for channel in source_group.get("channels", []):
                stream_url = str(channel.get("url") or "").strip()
                if not stream_url:
                    continue
                item = {
                    "name": str(channel.get("name") or "Без назви").replace("\n", " ").strip(),
                    "url": stream_url,
                    "group-title": "Antena TV;Antena TV / " + group_name,
                    "source": "Antena TV — повний наданий пакет",
                }
                if channel.get("tvgId"):
                    item["tvg-id"] = str(channel["tvgId"])
                if channel.get("logo"):
                    item["tvg-logo"] = str(channel["logo"])
                antenna_channels.append(item)
        print(f"Antena TV: {len(antenna_channels)} entries from {len(source_data.get('groups', []))} original groups")
    except (HTTPError, URLError, TimeoutError, OSError, ValueError, KeyError, TypeError) as exc:
        errors["antena_tv"] = str(exc)
        # Keep the last published complete package if source parts are temporarily unavailable.
        cached_path = DOCS / "antena-tv.m3u"
        if cached_path.exists():
            try:
                antenna_channels = parse_m3u(cached_path.read_bytes(), "Antena TV — кешований пакет")
                print(f"Antena TV: {len(antenna_channels)} cached entries retained")
            except (OSError, ValueError) as cache_exc:
                errors["antena_tv_cache"] = str(cache_exc)
        print(f"WARNING: Antena TV source unavailable: {exc}", file=sys.stderr)

    # User confirmed permission to include the IPTV.ORG.UA auto playlist.
    # Preserve the source's group-title categories; assign a fallback group when absent.
    avto_channels = []
    try:
        avto_channels = parse_m3u(download(AVTO_IPTV_URL), "IPTV.ORG.UA — avto.m3u")
        for item in avto_channels:
            if not item.get("group-title", "").strip():
                item["group-title"] = "IPTV.ORG.UA — Інше"
        print(f"IPTV.ORG.UA avto: {len(avto_channels)} entries imported")
    except (HTTPError, URLError, TimeoutError, OSError, ValueError) as exc:
        errors["iptv_org_ua_avto"] = str(exc)
        print(f"WARNING: IPTV.ORG.UA avto source unavailable: {exc}", file=sys.stderr)

    discovered_path = DOCS / "approved_discovered_channels.m3u"
    discovered = []
    if discovered_path.exists():
        try:
            discovered = parse_m3u(discovered_path.read_bytes(), "Автоматично перевірені публічні джерела")
        except (OSError, ValueError) as exc:
            errors["approved_discovered_channels"] = str(exc)

    base_channels = deduplicate_streams(
        all_lists["channels_ukr"] + all_lists["channels_rus"] + all_lists["channels_bel"] + org_channels + avto_channels + discovered
    )
    # Keep every Antena TV entry in the main playlist, including alternate or repeated source records.
    channels = base_channels + antenna_channels
    movies = deduplicate(all_lists["movies"])
    series = deduplicate(all_lists["series"])
    combined = channels + deduplicate_streams(movies + series)

    epg_stats = {"epg_channels": 0, "matched_channels": 0}
    try:
        epg_stats = build_epg(channels)
    except Exception as exc:
        errors["epg"] = str(exc)
        print(f"WARNING: EPG update failed: {exc}", file=sys.stderr)

    save_m3u("antena-tv.m3u", antenna_channels, epg_url=True)
    save_m3u("channels.m3u", channels)
    save_m3u("movies.m3u", movies)
    save_m3u("series.m3u", series)
    save_m3u("iptv.m3u", combined, epg_url=True)

    manifest = {
        "generated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "counts": {
            "channels": len(channels), "movies": len(movies),
            "series": len(series), "total": len(combined),
        },
        "epg": epg_stats,
        "sources": {k: v[1] for k, v in SOURCES.items()},
        "errors": errors,
    }
    (DOCS / "build_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(manifest, ensure_ascii=False, indent=2))
    # A partial source outage is recorded but does not fail a useful build.
    return 0 if combined else 1

if __name__ == "__main__":
    raise SystemExit(main())
