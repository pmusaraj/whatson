#!/usr/bin/env python3
"""Build a compact consolidated XMLTV guide (public-tv-epg.xml.gz) for data/public-tv.m3u."""

from __future__ import annotations

import argparse
import gzip
import io
import json
import re
import ssl
import sys
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

DEFAULT_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

TIMESTAMP_RE = re.compile(
    r"^\s*(\d{14})(?:\s*([+-])(\d{2}):?(\d{2}))?\s*$"
)
ATTR_RE = re.compile(r'([A-Za-z0-9_-]+)="([^"]*)"')
PRESERVED_PROGRAMME_TAGS = ("title", "sub-title", "desc", "category", "icon")


def parse_xmltv_timestamp(raw: str | None) -> datetime | None:
    """Parse an XMLTV timestamp into a timezone-aware UTC datetime."""
    if not raw:
        return None
    match = TIMESTAMP_RE.match(raw)
    if not match:
        return None
    base, sign, hh, mm = match.groups()
    try:
        dt = datetime.strptime(base, "%Y%m%d%H%M%S")
    except ValueError:
        return None
    if sign and hh and mm:
        offset = timedelta(hours=int(hh), minutes=int(mm))
        if sign == "-":
            offset = -offset
        tz = timezone(offset)
    else:
        tz = timezone.utc
    return dt.replace(tzinfo=tz).astimezone(timezone.utc)


def format_xmltv_utc(dt: datetime) -> str:
    """Format a datetime as UTC XMLTV timestamp string."""
    return dt.astimezone(timezone.utc).strftime("%Y%m%d%H%M%S +0000")


def parse_m3u_metadata(m3u_path: Path) -> dict[str, dict[str, str]]:
    """Extract channel display names and logos keyed by tvg-id from an M3U file."""
    channels: dict[str, dict[str, str]] = {}
    for raw_line in m3u_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line.startswith("#EXTINF:"):
            continue
        header, _, display_name = line.partition(",")
        attrs = dict(ATTR_RE.findall(header))
        tvg_id = attrs.get("tvg-id", "").strip()
        if not tvg_id:
            continue
        channels[tvg_id] = {
            "name": (display_name or attrs.get("tvg-name", "")).strip() or tvg_id,
            "logo": attrs.get("tvg-logo", "").strip(),
            "group": attrs.get("group-title", "").strip(),
        }
    return channels


def download_source_xml(url: str, timeout: int = 45, retries: int = 2) -> bytes:
    """Download and decompress a source XMLTV (.xml or .xml.gz) payload."""
    ctx = ssl.create_default_context()
    last_err: Exception | None = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(
                url,
                headers={
                    "User-Agent": DEFAULT_UA,
                    "Accept-Encoding": "identity",
                },
            )
            with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
                raw = resp.read()
            if raw[:2] == b"\x1f\x8b" or url.lower().endswith(".gz"):
                return gzip.decompress(raw)
            return raw
        except (urllib.error.URLError, TimeoutError, OSError, gzip.BadGzipFile) as exc:
            last_err = exc
            if attempt < retries:
                time.sleep(1.5 * (attempt + 1))
    assert last_err is not None
    raise last_err


def clone_programme_for_channel(
    elem: ET.Element,
    target_channel_id: str,
    start_utc: datetime,
    stop_utc: datetime,
) -> ET.Element:
    """Copy a programme element with UTC-normalized timestamps and target channel ID."""
    prog = ET.Element(
        "programme",
        {
            "start": format_xmltv_utc(start_utc),
            "stop": format_xmltv_utc(stop_utc),
            "channel": target_channel_id,
        },
    )
    for child in elem:
        if child.tag not in PRESERVED_PROGRAMME_TAGS:
            continue
        copy_child = ET.SubElement(prog, child.tag, dict(child.attrib))
        if child.text:
            copy_child.text = child.text.strip()
    return prog


def extract_source_programmes(
    xml_bytes: bytes,
    needed_ids: set[str],
    window_start: datetime,
    window_end: datetime,
) -> dict[str, list[tuple[datetime, datetime, ET.Element]]]:
    """Stream-parse XMLTV bytes and return filtered programmes keyed by source channel ID."""
    found: dict[str, list[tuple[datetime, datetime, ET.Element]]] = defaultdict(list)
    if not needed_ids:
        return found

    for _, elem in ET.iterparse(io.BytesIO(xml_bytes), events=("end",)):
        if elem.tag == "programme":
            src_cid = (elem.attrib.get("channel") or "").strip()
            if src_cid in needed_ids:
                start_dt = parse_xmltv_timestamp(elem.attrib.get("start"))
                stop_dt = parse_xmltv_timestamp(elem.attrib.get("stop"))
                if (
                    start_dt is not None
                    and stop_dt is not None
                    and stop_dt > start_dt
                    and stop_dt > window_start
                    and start_dt < window_end
                ):
                    title_el = elem.find("title")
                    if title_el is not None and (title_el.text or "").strip():
                        # Copy minimal needed element so clearing parent won't wipe children
                        copied = ET.Element("programme", dict(elem.attrib))
                        for child in elem:
                            if child.tag in PRESERVED_PROGRAMME_TAGS:
                                sub = ET.SubElement(copied, child.tag, dict(child.attrib))
                                sub.text = child.text
                        found[src_cid].append((start_dt, stop_dt, copied))
            elem.clear()
        elif elem.tag == "channel":
            elem.clear()
    return found


def build_public_epg_tree(
    mapping: dict[str, Any],
    m3u_meta: dict[str, dict[str, str]],
    source_data: dict[str, dict[str, list[tuple[datetime, datetime, ET.Element]]]],
) -> tuple[ET.Element, dict[str, Any]]:
    """Build consolidated XMLTV root element and channel/programme summary stats."""
    root = ET.Element(
        "tv",
        {
            "generator-info-name": "whatson-public-tv-epg",
            "generator-info-url": "https://github.com/pmusaraj/whatson",
        },
    )

    channels_out: list[ET.Element] = []
    programmes_out: list[tuple[str, datetime, ET.Element]] = []
    channel_breakdown: list[dict[str, Any]] = []
    missing_channels: list[dict[str, str]] = []

    for entry in mapping.get("channels", []):
        tvg_id = entry["tvg_id"].strip()
        meta = m3u_meta.get(tvg_id, {})
        display_name = (meta.get("name") or entry.get("name") or tvg_id).strip()
        logo = (meta.get("logo") or "").strip()
        group = (meta.get("group") or entry.get("group") or "").strip()

        chosen_cand: dict[str, str] | None = None
        chosen_raw: list[tuple[datetime, datetime, ET.Element]] = []

        for cand in entry.get("candidates", []):
            src_key = cand["source"]
            src_id = cand["source_id"]
            progs = source_data.get(src_key, {}).get(src_id, [])
            if progs:
                chosen_cand = cand
                chosen_raw = progs
                break

        if not chosen_cand or not chosen_raw:
            missing_channels.append({"tvg_id": tvg_id, "name": display_name, "group": group})
            continue

        # Deduplicate programmes by (start_utc, stop_utc, normalized_title)
        seen_keys: set[tuple[str, str, str]] = set()
        deduped: list[tuple[datetime, datetime, ET.Element]] = []
        sample_titles: list[str] = []
        for start_dt, stop_dt, raw_el in sorted(chosen_raw, key=lambda x: (x[0], x[1])):
            title_txt = (raw_el.findtext("title") or "").strip()
            dedup_key = (
                format_xmltv_utc(start_dt),
                format_xmltv_utc(stop_dt),
                title_txt.lower(),
            )
            if dedup_key in seen_keys:
                continue
            seen_keys.add(dedup_key)
            cloned = clone_programme_for_channel(raw_el, tvg_id, start_dt, stop_dt)
            deduped.append((start_dt, stop_dt, cloned))
            if len(sample_titles) < 3 and title_txt not in sample_titles:
                sample_titles.append(title_txt)

        if not deduped:
            missing_channels.append({"tvg_id": tvg_id, "name": display_name, "group": group})
            continue

        ch_el = ET.Element("channel", {"id": tvg_id})
        dn_el = ET.SubElement(ch_el, "display-name")
        dn_el.text = display_name
        if logo:
            ET.SubElement(ch_el, "icon", {"src": logo})
        channels_out.append(ch_el)

        for start_dt, _, cloned in deduped:
            programmes_out.append((tvg_id, start_dt, cloned))

        channel_breakdown.append(
            {
                "tvg_id": tvg_id,
                "name": display_name,
                "group": group,
                "source": chosen_cand["source"],
                "source_id": chosen_cand["source_id"],
                "programmes": len(deduped),
                "sample_titles": sample_titles,
            }
        )

    for ch_el in channels_out:
        root.append(ch_el)
    for _, _, prog_el in programmes_out:
        root.append(prog_el)

    summary = {
        "mappedChannels": len(mapping.get("channels", [])),
        "channelsWithPrograms": len(channel_breakdown),
        "totalPrograms": len(programmes_out),
        "missingMappedChannels": missing_channels,
        "channelBreakdown": channel_breakdown,
    }
    return root, summary


def write_epg_outputs(
    root: ET.Element,
    out_gz: Path,
    out_xml: Path | None = None,
) -> int:
    """Serialize XMLTV root, write gzipped (and optional raw XML) outputs, and verify round-trip."""
    tree = ET.ElementTree(root)
    ET.indent(tree, space="  ")
    buf = io.BytesIO()
    tree.write(buf, encoding="utf-8", xml_declaration=True)
    xml_bytes = buf.getvalue() + b"\n"

    out_gz.parent.mkdir(parents=True, exist_ok=True)
    gz_bytes = gzip.compress(xml_bytes, compresslevel=9, mtime=0)
    out_gz.write_bytes(gz_bytes)

    if out_xml is not None:
        out_xml.parent.mkdir(parents=True, exist_ok=True)
        out_xml.write_bytes(xml_bytes)

    # Round-trip self-verification
    parsed = ET.fromstring(gzip.decompress(out_gz.read_bytes()))
    assert parsed.tag == "tv", f"Unexpected root tag: {parsed.tag}"
    return len(gz_bytes)


def build_from_config(
    map_path: Path,
    m3u_path: Path,
    out_gz: Path,
    out_summary: Path | None = None,
    out_xml: Path | None = None,
    hours_back: int = 4,
    hours_ahead: int = 84,
    workers: int = 6,
    min_channels: int = 50,
    fetcher: Callable[[str], bytes] = download_source_xml,
    now_utc: datetime | None = None,
) -> dict[str, Any]:
    """Fetch upstream feeds, filter to mapped channels, write gzipped XMLTV and summary."""
    mapping = json.loads(map_path.read_text(encoding="utf-8"))
    m3u_meta = parse_m3u_metadata(m3u_path)

    now = now_utc or datetime.now(timezone.utc)
    window_start = now - timedelta(hours=hours_back)
    window_end = now + timedelta(hours=hours_ahead)

    needed_by_source: dict[str, set[str]] = defaultdict(set)
    for ch in mapping.get("channels", []):
        for cand in ch.get("candidates", []):
            needed_by_source[cand["source"]].add(cand["source_id"])

    sources_cfg: dict[str, str] = mapping.get("sources", {})
    source_urls = {k: sources_cfg[k] for k in needed_by_source if k in sources_cfg}

    source_data: dict[str, dict[str, list[tuple[datetime, datetime, ET.Element]]]] = {}
    sources_status: dict[str, dict[str, Any]] = {}

    def process_source(item: tuple[str, str]) -> tuple[str, dict[str, Any], dict[str, list[Any]]]:
        src_key, src_url = item
        needed_ids = needed_by_source[src_key]
        try:
            raw_xml = fetcher(src_url)
            extracted = extract_source_programmes(
                raw_xml, needed_ids, window_start, window_end
            )
            prog_count = sum(len(v) for v in extracted.values())
            status = {
                "ok": True,
                "url": src_url,
                "xmlBytes": len(raw_xml),
                "matchedSourceIds": len(extracted),
                "requestedSourceIds": len(needed_ids),
                "programmes": prog_count,
            }
            return src_key, status, extracted
        except Exception as exc:
            status = {
                "ok": False,
                "url": src_url,
                "error": str(exc),
                "matchedSourceIds": 0,
                "requestedSourceIds": len(needed_ids),
                "programmes": 0,
            }
            return src_key, status, {}

    print(f"Fetching {len(source_urls)} upstream XMLTV feeds using {workers} workers...")
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for src_key, status, extracted in pool.map(process_source, source_urls.items()):
            sources_status[src_key] = status
            source_data[src_key] = extracted
            if status["ok"]:
                print(
                    f"  [OK] {src_key:20s}: {status['matchedSourceIds']}/{status['requestedSourceIds']} "
                    f"channels, {status['programmes']} programmes"
                )
            else:
                print(f"  [WARN] {src_key:18s}: FAILED ({status['error']})", file=sys.stderr)

    root, summary = build_public_epg_tree(mapping, m3u_meta, source_data)
    gz_bytes = write_epg_outputs(root, out_gz, out_xml=out_xml)

    full_summary: dict[str, Any] = {
        "generatedAt": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "windowStart": window_start.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "windowEnd": window_end.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "m3uTotalChannels": len(m3u_meta),
        "gzBytes": gz_bytes,
        "sourcesStatus": sources_status,
        **summary,
    }

    if out_summary is not None:
        out_summary.parent.mkdir(parents=True, exist_ok=True)
        out_summary.write_text(
            json.dumps(full_summary, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

    if summary["channelsWithPrograms"] < min_channels:
        raise RuntimeError(
            f"Only {summary['channelsWithPrograms']} channels had programmes "
            f"(minimum required: {min_channels})"
        )

    return full_summary


def main() -> int:
    repo_root = Path(__file__).resolve().parent.parent
    parser = argparse.ArgumentParser(description="Build consolidated public-tv XMLTV guide")
    parser.add_argument(
        "--map",
        type=Path,
        default=repo_root / "data" / "public-tv-epg-map.json",
        help="Path to public-tv-epg-map.json",
    )
    parser.add_argument(
        "--m3u",
        type=Path,
        default=repo_root / "data" / "public-tv.m3u",
        help="Path to public-tv.m3u",
    )
    parser.add_argument(
        "--out-gz",
        type=Path,
        default=Path("/tmp/public-tv-epg.xml.gz"),
        help="Output gzipped XMLTV path",
    )
    parser.add_argument(
        "--out-xml",
        type=Path,
        default=None,
        help="Optional uncompressed XMLTV output path",
    )
    parser.add_argument(
        "--out-summary",
        type=Path,
        default=Path("/tmp/public-tv-epg-summary.json"),
        help="Output JSON build summary path",
    )
    parser.add_argument("--hours-back", type=int, default=4)
    parser.add_argument("--hours-ahead", type=int, default=84)
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--min-channels", type=int, default=50)
    args = parser.parse_args()

    summary = build_from_config(
        map_path=args.map,
        m3u_path=args.m3u,
        out_gz=args.out_gz,
        out_summary=args.out_summary,
        out_xml=args.out_xml,
        hours_back=args.hours_back,
        hours_ahead=args.hours_ahead,
        workers=args.workers,
        min_channels=args.min_channels,
    )

    print("\n=== PUBLIC TV EPG SUMMARY ===")
    print(
        f"Channels with programmes: {summary['channelsWithPrograms']} / "
        f"{summary['mappedChannels']} mapped ({summary['m3uTotalChannels']} in M3U)"
    )
    print(f"Total programmes: {summary['totalPrograms']} | Size: {summary['gzBytes'] / 1024:.1f} KB")
    if summary["missingMappedChannels"]:
        print(f"Missing mapped channels ({len(summary['missingMappedChannels'])}):")
        for item in summary["missingMappedChannels"]:
            print(f"  - [{item['group']}] {item['tvg_id']} ({item['name']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
