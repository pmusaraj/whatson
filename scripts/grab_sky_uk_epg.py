#!/usr/bin/env python3
"""Fetch Sky UK's public linear EPG JSON in batches for selected channels."""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
import time
from urllib.request import Request, urlopen
from xml.etree import ElementTree as ET

ENDPOINT = "https://awk.epgsky.com/hawk/linear/schedule"
BATCH_SIZE = 15
USER_AGENT = "Mozilla/5.0"

SKY_SPORTS_SUBGENRES = {
    1: "American Football",
    3: "Sports News",
    4: "Basketball",
    5: "Boxing",
    6: "Cricket",
    7: "Fishing",
    8: "Football",
    9: "Golf",
    10: "Ice Hockey",
    11: "Motorsport",
    12: "Horse Racing",
    13: "Rugby",
    14: "Equestrian",
    15: "Winter Sports",
    16: "Snooker",
    17: "Tennis",
    19: "Darts",
    20: "Watersports",
    21: "Cycling",
}


def fetch_schedule(url: str) -> list[dict]:
    for attempt in range(3):
        try:
            with urlopen(Request(url, headers={"User-Agent": USER_AGENT}), timeout=25) as response:
                data = json.load(response)
            if not isinstance(data, dict) or not isinstance(data.get("schedule"), list):
                raise ValueError(f"Expected a schedule list from {url}")
            return data["schedule"]
        except (OSError, ValueError):
            if attempt == 2:
                raise
            time.sleep(attempt + 1)
    raise AssertionError("unreachable")


def xmltv_time(epoch_seconds: int | float) -> str:
    return datetime.fromtimestamp(epoch_seconds, timezone.utc).strftime("%Y%m%d%H%M%S %z")


def chunk_site_ids(channels: ET.Element, batch_size: int = BATCH_SIZE) -> list[list[str]]:
    seen: set[str] = set()
    unique_ids: list[str] = []
    for channel in channels:
        site_id = str(channel.get("site_id") or "").strip()
        if site_id and site_id not in seen:
            seen.add(site_id)
            unique_ids.append(site_id)
    return [unique_ids[idx:idx + batch_size] for idx in range(0, len(unique_ids), batch_size)]


def build_guide(channels: ET.Element, schedules: list[list[dict]]) -> ET.ElementTree:
    tv = ET.Element("tv", {"generator-info-name": "heywhatson.tv Sky UK"})
    by_site_id: dict[str, list[ET.Element]] = {}
    for channel in channels:
        site_id = str(channel.get("site_id") or "").strip()
        xmltv_id = channel.attrib["xmltv_id"]
        by_site_id.setdefault(site_id, []).append(channel)
        output = ET.SubElement(tv, "channel", {"id": xmltv_id})
        ET.SubElement(output, "display-name", {"lang": "en"}).text = channel.text

    programmes: dict[tuple[str, str, str], ET.Element] = {}
    for schedule in schedules:
        for listing in schedule:
            matched_channels = by_site_id.get(str(listing.get("sid") or ""), [])
            if not matched_channels:
                continue
            for item in listing.get("events", []):
                title = (item.get("t") or "").strip()
                start_epoch = item.get("st")
                duration = item.get("d")
                if not title or start_epoch is None or duration is None or int(duration) <= 0:
                    continue
                start = xmltv_time(int(start_epoch))
                stop = xmltv_time(int(start_epoch) + int(duration))
                synopsis = (item.get("sy") or "").strip()
                is_new = item.get("new") is True
                eg = item.get("eg")
                esg = item.get("esg")
                is_ppv = bool(item.get("ippv") or item.get("oppv"))

                for channel in matched_channels:
                    channel_id = channel.attrib["xmltv_id"]
                    programme = ET.Element("programme", {"channel": channel_id, "start": start, "stop": stop})
                    ET.SubElement(programme, "title", {"lang": "en"}).text = title
                    if synopsis:
                        ET.SubElement(programme, "desc", {"lang": "en"}).text = synopsis
                    if is_new:
                        ET.SubElement(programme, "new")
                    if eg == 7:
                        ET.SubElement(programme, "category", {"lang": "en"}).text = "Sports"
                        subgenre = SKY_SPORTS_SUBGENRES.get(esg)
                        if subgenre:
                            ET.SubElement(programme, "category", {"lang": "en"}).text = subgenre
                    if is_ppv:
                        ET.SubElement(programme, "category", {"lang": "en"}).text = "PPV"
                    programmes[(channel_id, start, stop)] = programme

    for key in sorted(programmes):
        tv.append(programmes[key])
    if not programmes:
        raise ValueError("Sky UK returned no programmes for the selected channels")
    ET.indent(tv, space="  ")
    return ET.ElementTree(tv)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--channels", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--start-date", type=date.fromisoformat, default=datetime.now(timezone.utc).date())
    parser.add_argument("--days", type=int, default=4)
    args = parser.parse_args()
    if args.days < 1:
        parser.error("--days must be positive")

    channels = ET.parse(args.channels).getroot()
    batches = chunk_site_ids(channels)
    if not batches:
        raise ValueError(f"No site_ids found in {args.channels}")

    urls = [
        f"{ENDPOINT}/{args.start_date + timedelta(days=day):%Y%m%d}/{','.join(batch)}"
        for day in range(args.days)
        for batch in batches
    ]
    with ThreadPoolExecutor(max_workers=4) as pool:
        schedules = list(pool.map(fetch_schedule, urls))

    tree = build_guide(channels, schedules)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    temporary = args.output.with_suffix(".xml.tmp")
    tree.write(temporary, encoding="utf-8", xml_declaration=True)
    temporary.replace(args.output)
    print(f"Sky UK: {len(urls)} requests, {len(tree.getroot().findall('programme'))} programmes", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
