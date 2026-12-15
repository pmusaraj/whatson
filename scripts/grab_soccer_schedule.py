#!/usr/bin/env python3
"""Fetch ESPN's public worldwide soccer schedule JSON for live/rebroadcast checks."""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
import re
import time
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = ROOT / "data" / "normalized" / "soccer-schedule.json"
ENDPOINT = "https://site.api.espn.com/apis/site/v2/sports/soccer/all/scoreboard"
USER_AGENT = "Mozilla/5.0"
_ESPN_LEAGUE_UID_RE = re.compile(r"(?:^|~)l:(\d+)(?:~|$)")


def _extract_espn_league_id(ev: dict) -> str:
    match = _ESPN_LEAGUE_UID_RE.search(str(ev.get("uid") or ""))
    return match.group(1) if match else ""


def fetch_scoreboard(url: str) -> dict:
    for attempt in range(3):
        try:
            with urlopen(Request(url, headers={"User-Agent": USER_AGENT}), timeout=25) as response:
                data = json.load(response)
            if not isinstance(data, dict) or not isinstance(data.get("events"), list):
                raise ValueError(f"Expected an events list from {url}")
            return data
        except (OSError, ValueError):
            if attempt == 2:
                raise
            time.sleep(attempt + 1)
    raise AssertionError("unreachable")


def _utc_iso(value: str) -> str:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)
    return parsed.strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_fixtures(pages: list[dict]) -> list[dict]:
    by_id: dict[str, dict] = {}
    for page in pages:
        for ev in page.get("events") or []:
            event_id = str(ev.get("id") or "").strip()
            date_raw = str(ev.get("date") or "").strip()
            competitions = ev.get("competitions") or []
            competitors = (competitions[0].get("competitors") or []) if competitions else []
            if not event_id or not date_raw or len(competitors) != 2:
                continue
            home_comp = next((c for c in competitors if c.get("homeAway") == "home"), competitors[0])
            away_comp = next((c for c in competitors if c is not home_comp), competitors[1])
            home_team = home_comp.get("team") or {}
            away_team = away_comp.get("team") or {}
            home_display = str(home_team.get("displayName") or home_team.get("shortDisplayName") or "").strip()
            away_display = str(away_team.get("displayName") or away_team.get("shortDisplayName") or "").strip()
            if not home_display or not away_display:
                continue
            by_id[event_id] = {
                "id": event_id,
                "kickoffAt": _utc_iso(date_raw),
                "leagueId": _extract_espn_league_id(ev),
                "seasonSlug": str((ev.get("season") or {}).get("slug") or "").strip(),
                "status": str(((ev.get("status") or {}).get("type") or {}).get("state") or "").strip().lower(),
                "home": home_display,
                "away": away_display,
                "homeShort": str(home_team.get("shortDisplayName") or "").strip(),
                "awayShort": str(away_team.get("shortDisplayName") or "").strip(),
                "homeName": str(home_team.get("name") or "").strip(),
                "awayName": str(away_team.get("name") or "").strip(),
                "homeTeamId": str(home_team.get("id") or "").strip(),
                "awayTeamId": str(away_team.get("id") or "").strip(),
            }
    fixtures = sorted(by_id.values(), key=lambda item: (item["kickoffAt"], item["id"]))
    if not fixtures:
        raise ValueError("ESPN soccer scoreboard returned no fixtures")
    return fixtures


def build_schedule_payload(pages: list[dict], start_date: date, days: int, now: datetime | None = None) -> dict:
    fixtures = parse_fixtures(pages)
    end_date = start_date + timedelta(days=days - 1)
    generated = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    return {
        "generatedAt": generated,
        "source": "espn-soccer-all-scoreboard",
        "window": {"startDate": start_date.isoformat(), "endDate": end_date.isoformat()},
        "fixtureCount": len(fixtures),
        "fixtures": fixtures,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument(
        "--start-date",
        type=date.fromisoformat,
        default=(datetime.now(timezone.utc) - timedelta(days=1)).date(),
    )
    parser.add_argument("--days", type=int, default=5)
    args = parser.parse_args()
    if args.days < 1:
        parser.error("--days must be positive")

    urls = [
        f"{ENDPOINT}?dates={args.start_date + timedelta(days=offset):%Y%m%d}&limit=1000"
        for offset in range(args.days)
    ]
    with ThreadPoolExecutor(max_workers=4) as pool:
        pages = list(pool.map(fetch_scoreboard, urls))

    payload = build_schedule_payload(pages, args.start_date, args.days)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    temporary = args.output.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(args.output)
    window = payload["window"]
    print(
        f"Soccer schedule: {len(urls)} requests, {payload['fixtureCount']} fixtures "
        f"({window['startDate']}..={window['endDate']})",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
