#!/usr/bin/env python3
"""Fetch Canal+ France's public TV guide JSON broadcasts without per-event detail fetches."""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
import json
from pathlib import Path
import re
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from xml.etree import ElementTree as ET
from zoneinfo import ZoneInfo

PARIS = ZoneInfo("Europe/Paris")
AUTH_URL = "https://hodor.canalplus.pro/api/v2/mycanal/authenticate.json/webapp/6.0?experiments=beta-test-one-tv-guide:control"
BROADCASTS_URL = "https://hodor.canalplus.pro/api/v2/mycanal/channels/{token}/{channel_id}/broadcasts/day/{diff}"
# hodor.canalplus.pro rejects full browser User-Agent strings with HTTP 403.
USER_AGENT = "Mozilla/5.0"

SPORT_SUBTITLE_RE = re.compile(
    r"(premier league|bundesliga|ligue 1|ligue 2|la ?liga|serie a|top 14|"
    r"champions league|europa league|conference league|championship|s[uü]per lig|"
    r"\bnba\b|\bnfl\b|\bnhl\b|\bski\b|coupe du monde|grand prix|\bmoto\b|formule 1|"
    r"tennis|golf|rugby|boxe|\bmma\b|\bufc\b|handball|basket|pro d2|eredivisie|"
    r"coupe de france|coupe davis|f[eé]d[eé]rale|athl[eé]tisme|cyclisme|biathlon)",
    re.I,
)
MAG_SPORT_RE = re.compile(
    r"sport|foot|basket|rugby|tennis|golf|f1|formule|moto|nba|nfl|nhl|ligue|champions|boxe|mma|ufc|hockey",
    re.I,
)


def normalize_site_id(site_id: str | None) -> str:
    return str(site_id or "").strip().rsplit("#", 1)[-1].strip()


def fetch_json(url: str) -> dict:
    for attempt in range(3):
        try:
            with urlopen(Request(url, headers={"User-Agent": USER_AGENT}), timeout=25) as response:
                data = json.load(response)
            if not isinstance(data, dict):
                raise ValueError(f"Expected JSON object from {url}")
            return data
        except HTTPError as error:
            if error.code == 404 or attempt == 2:
                raise
            time.sleep(attempt + 1)
        except (OSError, ValueError):
            if attempt == 2:
                raise
            time.sleep(attempt + 1)
    raise AssertionError("unreachable")


def fetch_token() -> str:
    data = fetch_json(AUTH_URL)
    token = str(data.get("token") or "").strip()
    if not token:
        raise ValueError("Canal+ authenticate endpoint returned no token")
    return token


def fetch_day_broadcasts(token: str, channel_id: str, diff: int) -> tuple[str, list[dict]]:
    url = BROADCASTS_URL.format(token=token, channel_id=channel_id, diff=diff)
    try:
        data = fetch_json(url)
    except (HTTPError, OSError, ValueError) as error:
        print(f"warning: Canal+ channel {channel_id} day/{diff} skipped: {error}", flush=True)
        return channel_id, []
    events = [
        content
        for slice_item in data.get("timeSlices") or []
        for content in slice_item.get("contents") or []
    ]
    return channel_id, events


def xmltv_time(value: str | int | float) -> str:
    parsed = (
        datetime.fromtimestamp(value / 1000, timezone.utc)
        if isinstance(value, (int, float))
        else datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    )
    return parsed.astimezone(timezone.utc).strftime("%Y%m%d%H%M%S %z")


def is_placeholder_broadcast(title: str, subtitle: str | None) -> bool:
    t = title.strip().casefold()
    sub = (subtitle or "").strip().casefold()
    if sub == "pas de diffusion":
        return True
    if t.startswith(
        (
            "vivez en direct les évènements de canal+",
            "vivez en direct les événements de canal+",
            "vivez en direct les evenements de canal+",
            "a venir :",
            "à venir :",
            "terminé :",
            "termine :",
        )
    ):
        return True
    if t in {"bein sports, le plus grand des spectacles", "fin des programmes"}:
        return True
    return False


def infer_category(subtitle: str | None) -> str | None:
    sub = (subtitle or "").strip()
    if not sub:
        return None
    lowered = sub.casefold()
    if lowered.startswith("doc."):
        return "Documentaire"
    if lowered.startswith("mag."):
        return "Magazine sportif" if MAG_SPORT_RE.search(sub) else "Magazine"
    if SPORT_SUBTITLE_RE.search(sub):
        return "Sports"
    return None


def build_guide(channels: ET.Element, channel_events: list[tuple[str, list[dict]]]) -> ET.ElementTree:
    tv = ET.Element("tv", {"generator-info-name": "heywhatson.tv Canal+ France"})
    by_site_id: dict[str, list[ET.Element]] = {}
    for channel in channels:
        cid = normalize_site_id(channel.get("site_id"))
        by_site_id.setdefault(cid, []).append(channel)
        output = ET.SubElement(tv, "channel", {"id": channel.attrib["xmltv_id"]})
        ET.SubElement(output, "display-name", {"lang": "fr"}).text = channel.text

    programmes: dict[tuple[str, str, str], ET.Element] = {}
    for cid, events in channel_events:
        matched_channels = by_site_id.get(normalize_site_id(cid), [])
        if not matched_channels:
            continue
        for item in events:
            title = (item.get("title") or "").strip()
            subtitle = (item.get("subtitle") or "").strip() or None
            start_raw = item.get("startTime")
            end_raw = item.get("endTime")
            if not title or start_raw is None or end_raw is None:
                continue
            if is_placeholder_broadcast(title, subtitle):
                continue
            start = xmltv_time(start_raw)
            stop = xmltv_time(end_raw)
            if stop <= start:
                continue
            category = infer_category(subtitle)
            for channel in matched_channels:
                xmltv_id = channel.attrib["xmltv_id"]
                programme = ET.Element("programme", {"channel": xmltv_id, "start": start, "stop": stop})
                ET.SubElement(programme, "title", {"lang": "fr"}).text = title
                if subtitle:
                    ET.SubElement(programme, "sub-title", {"lang": "fr"}).text = subtitle
                if category:
                    ET.SubElement(programme, "category", {"lang": "fr"}).text = category
                programmes[(xmltv_id, start, stop)] = programme

    for key in sorted(programmes):
        tv.append(programmes[key])
    if not programmes:
        raise ValueError("Canal+ returned no programmes for the selected channels")
    ET.indent(tv, space="  ")
    return ET.ElementTree(tv)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--channels", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--start-date", type=date.fromisoformat, default=datetime.now(PARIS).date())
    parser.add_argument("--days", type=int, default=4)
    args = parser.parse_args()
    if args.days < 1:
        parser.error("--days must be positive")

    channels = ET.parse(args.channels).getroot()
    unique_cids = list(dict.fromkeys(normalize_site_id(ch.get("site_id")) for ch in channels if normalize_site_id(ch.get("site_id"))))
    if not unique_cids:
        raise ValueError(f"No site_ids found in {args.channels}")

    token = fetch_token()
    paris_today = datetime.now(PARIS).date()
    base_diff = (args.start_date - paris_today).days
    jobs = [(cid, base_diff + offset) for cid in unique_cids for offset in range(args.days)]

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(lambda job: fetch_day_broadcasts(token, job[0], job[1]), jobs))

    tree = build_guide(channels, results)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    temporary = args.output.with_suffix(".xml.tmp")
    tree.write(temporary, encoding="utf-8", xml_declaration=True)
    temporary.replace(args.output)
    print(f"Canal+: {len(jobs)} requests, {len(tree.getroot().findall('programme'))} programmes", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
