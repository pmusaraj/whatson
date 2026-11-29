#!/usr/bin/env python3
"""Fetch SFR France's shared daily guide once, then select mapped channels."""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
import re
import time
import unicodedata
from urllib.request import Request, urlopen
from xml.etree import ElementTree as ET

ENDPOINT = "https://static-cdn.tv.sfr.net/data/epg/gen8"

LIVE_EVENT_SPORTS_GENRES = {
    "sport",
    "sports",
    "football",
    "football americain",
    "basket-ball",
    "basketball",
    "rugby",
    "tennis",
    "tennis de table",
    "golf",
    "handball",
    "boxe",
    "arts martiaux",
    "sports de combat",
    "hockey sur glace",
    "hockey",
    "cyclisme",
    "formule 1",
    "moto gp",
    "motocyclisme",
    "automobilisme",
    "ski",
    "biathlon",
    "athletisme",
    "volley-ball",
    "natation",
    "voile",
    "equitation",
}

SYNOPSIS_MATCHUP_RE = re.compile(
    r"(?<!fusion )\b(?:opposant|entre)\s+([^.,;()]{2,55}?)\s+(?:et|[àa])\s+([^.,;()]{2,55})(?:[.,;()]|$)",
    re.I,
)


def _fold_genre(value: str | None) -> str:
    if not value:
        return ""
    stripped = "".join(ch for ch in unicodedata.normalize("NFKD", value) if not unicodedata.combining(ch))
    return " ".join(stripped.lower().split())


def extract_synopsis_matchup(synopsis: str | None, genre: str | None) -> str | None:
    if not synopsis or _fold_genre(genre) not in LIVE_EVENT_SPORTS_GENRES:
        return None
    match = SYNOPSIS_MATCHUP_RE.search(synopsis)
    if not match:
        return None
    team_a = match.group(1).strip()
    team_b = match.group(2).strip()
    if team_a.lower().startswith(("la coupe ", "de la coupe ")) or team_b.lower().startswith(("la coupe ", "de la coupe ")):
        return None
    return f"{team_a} / {team_b}"


def fetch_segment(url: str) -> dict:
    for attempt in range(3):
        try:
            with urlopen(Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=25) as response:
                data = json.load(response)
            if not isinstance(data, dict) or not isinstance(data.get("epg"), dict):
                raise ValueError(f"Expected an EPG channel map from {url}")
            return data["epg"]
        except (OSError, ValueError):
            if attempt == 2:
                raise
            time.sleep(attempt + 1)
    raise AssertionError("unreachable")


def xmltv_time(value: str | int) -> str:
    parsed = (datetime.fromtimestamp(value / 1000, timezone.utc) if isinstance(value, (int, float))
              else datetime.fromisoformat(value.replace("Z", "+00:00")))
    return parsed.astimezone(timezone.utc).strftime("%Y%m%d%H%M%S %z")


def build_guide(channels: ET.Element, segments: list[dict]) -> ET.ElementTree:
    tv = ET.Element("tv", {"generator-info-name": "heywhatson.tv SFR France"})
    by_site_id = {channel.get("site_id"): channel for channel in channels}
    for channel in channels:
        output = ET.SubElement(tv, "channel", {"id": channel.attrib["xmltv_id"]})
        ET.SubElement(output, "display-name", {"lang": "fr"}).text = channel.text
    programmes = {}
    for segment in segments:
        for site_id, events in segment.items():
            channel = by_site_id.get(str(site_id))
            if channel is None:
                continue
            channel_id = channel.attrib["xmltv_id"]
            for item in events:
                start, stop = xmltv_time(item["startDate"]), xmltv_time(item["endDate"])
                if stop <= start or not item.get("title"):
                    continue
                programme = ET.Element("programme", {"channel": channel_id, "start": start, "stop": stop})
                subtitle = item.get("subTitle") or extract_synopsis_matchup(item.get("longSynopsis"), item.get("genre"))
                for tag, value in [("title", item.get("title")), ("sub-title", subtitle), ("desc", item.get("longSynopsis"))]:
                    if value:
                        ET.SubElement(programme, tag, {"lang": "fr"}).text = value
                if item.get("genre"):
                    ET.SubElement(programme, "category", {"lang": "fr"}).text = item["genre"]
                is_live = item.get("isLive")
                if is_live is True:
                    ET.SubElement(programme, "live")
                elif is_live is False and _fold_genre(item.get("genre")) in LIVE_EVENT_SPORTS_GENRES:
                    ET.SubElement(programme, "previously-shown")
                programmes[(channel_id, start, stop)] = programme
    for key in sorted(programmes):
        tv.append(programmes[key])
    if not programmes:
        raise ValueError("SFR returned no programmes for the selected channels")
    ET.indent(tv, space="  ")
    return ET.ElementTree(tv)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--channels", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--start-date", type=date.fromisoformat, default=datetime.now(timezone.utc).date())
    parser.add_argument("--days", type=int, default=3)
    args = parser.parse_args()
    if args.days < 1:
        parser.error("--days must be positive")
    urls = [f"{ENDPOINT}/guide_web_{args.start_date + timedelta(days=day):%Y%m%d}.json"
            for day in range(args.days)]
    with ThreadPoolExecutor(max_workers=4) as pool:
        segments = list(pool.map(fetch_segment, urls))
    tree = build_guide(ET.parse(args.channels).getroot(), segments)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    temporary = args.output.with_suffix(".xml.tmp")
    tree.write(temporary, encoding="utf-8", xml_declaration=True)
    temporary.replace(args.output)
    print(f"SFR: {len(urls)} requests, {len(tree.getroot().findall('programme'))} programmes", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
