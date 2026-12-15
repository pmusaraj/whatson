#!/usr/bin/env python3
"""Build a live/upcoming soccer radio multiplex feed from ESPN fixtures and curated stations."""

from __future__ import annotations

import argparse
import json
import re
import sys
import tempfile
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path

try:
    from build_web_data import (
        _competition_from_espn_season_slug,
        extract_matchup_key,
        is_excluded_pick_sport,
    )
except ModuleNotFoundError:
    from scripts.build_web_data import (
        _competition_from_espn_season_slug,
        extract_matchup_key,
        is_excluded_pick_sport,
    )

ROOT = Path(__file__).resolve().parents[1]
STATIONS_PATH = ROOT / "data" / "radio-multiplex-stations.json"
SOCCER_SCHEDULE_PATH = ROOT / "data" / "normalized" / "soccer-schedule.json"
WEB_DATA_DIR = ROOT / "web" / "data"
LIVE_SPORTS_PATH = WEB_DATA_DIR / "live-sports.json"
OUTPUT_PATH = WEB_DATA_DIR / "live-soccer-radio.json"
DEFAULT_LOOKAHEAD_HOURS = 60
DEFAULT_MATCH_DURATION = timedelta(hours=2)
MULTIPLEX_CLUSTER_GAP = timedelta(minutes=90)
MERGE_WINDOW = timedelta(minutes=90)

NON_EPG_DATA_FILES = {
    "countries.json",
    "editors-picks.json",
    "team-logos.json",
    "live-sports.json",
    "live-soccer-radio.json",
}

SOCCER_COMPETITIONS = {
    "premier league",
    "efl championship",
    "fa cup",
    "efl cup",
    "scottish premiership",
    "scottish championship",
    "laliga",
    "la liga",
    "laliga hypermotion",
    "liga f",
    "copa del rey",
    "serie a",
    "serie b",
    "coppa italia",
    "ligue 1",
    "ligue 2",
    "coupe de france",
    "bundesliga",
    "2. bundesliga",
    "primeira liga",
    "taca de portugal",
    "taça de portugal",
    "brasileirao",
    "brasileirão",
    "copa do brasil",
    "copa libertadores",
    "women's champions league",
    "champions league",
    "europa league",
    "conference league",
    "uefa nations league",
    "fifa world cup",
    "liga mx",
    "mls",
    "eredivisie",
    "super lig",
    "süper lig",
    "fa women's super league",
}

NON_SOCCER_EVENT_RE = re.compile(
    r"\b(?:"
    r"wse|ehf|cev|len|fiba|hockey|hoquei|patins|roller|futsal|"
    r"handball|basketball|volleyball|rugby|american\s+football|"
    r"nfl|nhl|nba|mlb|water\s*polo|lacrosse|cricket|tennis|golf|champions\s+cup"
    r")\b",
    re.I,
)


def parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)


def format_utc_iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def strip_provider_prefix(channel_id: str) -> str:
    if ":" not in channel_id:
        return channel_id
    return channel_id.split(":", 1)[1]


def normalize_competition(name: str | None) -> str:
    text = str(name or "").strip()
    if not text:
        return ""
    folded = "".join(
        ch for ch in unicodedata.normalize("NFKD", text) if not unicodedata.combining(ch)
    )
    compact = re.sub(r"\s+", " ", folded).strip().lower()
    if compact == "la liga":
        return "laliga"
    if compact == "la liga hypermotion":
        return "laliga hypermotion"
    return compact


def load_station_registry(path: Path = STATIONS_PATH) -> tuple[list[str], list[dict]]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    languages = [str(lang).strip().lower() for lang in payload.get("languages") or [] if str(lang).strip()]
    stations = list(payload.get("stations") or [])
    return languages, stations


def _fallback_matchup_key(home: str, away: str) -> str:
    def norm(name: str) -> str:
        folded = "".join(
            ch for ch in unicodedata.normalize("NFKD", name) if not unicodedata.combining(ch)
        )
        return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", folded.lower())).strip()

    left, right = norm(home), norm(away)
    if not left or not right:
        return ""
    return "|".join(sorted((left, right)))


def _is_soccer_live_sports_event(event: dict) -> bool:
    if is_excluded_pick_sport(event):
        return False
    sport_type = str(event.get("sportType") or "").strip().lower()
    if sport_type and sport_type not in {"football", "soccer", "sports"}:
        return False
    raw_text = " ".join(str(event.get(key) or "") for key in ("title", "subtitle", "competition"))
    folded = "".join(
        ch for ch in unicodedata.normalize("NFKD", raw_text) if not unicodedata.combining(ch)
    )
    if NON_SOCCER_EVENT_RE.search(folded):
        return False
    if sport_type in {"football", "soccer"}:
        return True
    comp_norm = normalize_competition(event.get("competition"))
    return comp_norm in {normalize_competition(c) for c in SOCCER_COMPETITIONS}


def _canonical_live_sports_competition(value: str | None) -> str:
    raw = str(value or "").strip()
    if not raw:
        return ""
    if raw.lower() == "la liga":
        return "LaLiga"
    return raw


def load_fixtures_from_soccer_schedule(
    path: Path,
    *,
    now: datetime,
    lookahead_hours: int,
) -> list[dict]:
    if not path.exists():
        return []
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []

    window_start = now - timedelta(hours=2)
    window_end = now + timedelta(hours=lookahead_hours)
    fixtures: list[dict] = []

    for raw in payload.get("fixtures") or []:
        if not isinstance(raw, dict):
            continue
        kickoff_raw = str(raw.get("kickoffAt") or "").strip()
        home = str(raw.get("home") or "").strip()
        away = str(raw.get("away") or "").strip()
        if not kickoff_raw or not home or not away:
            continue
        try:
            start_dt = parse_time(kickoff_raw)
        except ValueError:
            continue
        end_dt = start_dt + DEFAULT_MATCH_DURATION
        if end_dt <= now or start_dt < window_start or start_dt > window_end:
            continue

        competition = _competition_from_espn_season_slug(
            str(raw.get("seasonSlug") or ""),
            str(raw.get("leagueId") or ""),
        )
        if not competition:
            continue

        title = f"{home} vs {away}"
        matchup_key = extract_matchup_key(title, allow_hyphen=True) or _fallback_matchup_key(home, away)
        if not matchup_key:
            continue

        event_id = str(raw.get("id") or "").strip() or f"{matchup_key}:{format_utc_iso(start_dt)}"
        fixtures.append(
            {
                "id": f"soccer-{event_id}",
                "matchupKey": matchup_key,
                "title": title,
                "competition": competition,
                "homeTeamId": str(raw.get("homeTeamId") or "").strip(),
                "awayTeamId": str(raw.get("awayTeamId") or "").strip(),
                "startAt": format_utc_iso(start_dt),
                "endAt": format_utc_iso(end_dt),
                "_startDt": start_dt,
                "_endDt": end_dt,
            }
        )

    return fixtures


def load_fixtures_from_live_sports(
    path: Path,
    *,
    now: datetime,
    lookahead_hours: int,
) -> list[dict]:
    if not path.exists():
        return []
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []

    window_start = now - timedelta(hours=2)
    window_end = now + timedelta(hours=lookahead_hours)
    fixtures: list[dict] = []

    for raw in payload.get("picks") or []:
        if not isinstance(raw, dict) or not _is_soccer_live_sports_event(raw):
            continue
        start_raw = str(raw.get("startAt") or "").strip()
        end_raw = str(raw.get("endAt") or "").strip()
        title = str(raw.get("title") or "").strip()
        if not start_raw or not title:
            continue
        try:
            start_dt = parse_time(start_raw)
            end_dt = parse_time(end_raw) if end_raw else (start_dt + DEFAULT_MATCH_DURATION)
        except ValueError:
            continue
        if end_dt <= now or start_dt < window_start or start_dt > window_end:
            continue

        competition = _canonical_live_sports_competition(raw.get("competition"))
        if not competition:
            continue

        matchup_key = str(raw.get("matchupKey") or "").strip() or (
            extract_matchup_key(title, raw.get("subtitle"), allow_hyphen=True) or ""
        )
        if not matchup_key:
            continue

        event_id = str(raw.get("id") or "").strip() or f"{matchup_key}:{format_utc_iso(start_dt)}"
        fixtures.append(
            {
                "id": event_id,
                "matchupKey": matchup_key,
                "title": title,
                "competition": competition,
                "homeTeamId": "",
                "awayTeamId": "",
                "startAt": format_utc_iso(start_dt),
                "endAt": format_utc_iso(end_dt),
                "_startDt": start_dt,
                "_endDt": end_dt,
            }
        )

    return fixtures


def collect_soccer_fixtures(
    *,
    soccer_schedule_path: Path,
    live_sports_path: Path,
    now: datetime,
    lookahead_hours: int,
) -> list[dict]:
    schedule_fixtures = load_fixtures_from_soccer_schedule(
        soccer_schedule_path,
        now=now,
        lookahead_hours=lookahead_hours,
    )
    live_sports_fixtures = load_fixtures_from_live_sports(
        live_sports_path,
        now=now,
        lookahead_hours=lookahead_hours,
    )
    if not schedule_fixtures:
        return sorted(live_sports_fixtures, key=lambda item: (item["_startDt"], item["title"].lower()))

    merged = list(schedule_fixtures)
    for fallback in live_sports_fixtures:
        already_present = any(
            existing["matchupKey"] == fallback["matchupKey"]
            and abs((existing["_startDt"] - fallback["_startDt"]).total_seconds()) <= MERGE_WINDOW.total_seconds()
            for existing in merged
        )
        if not already_present:
            merged.append(fallback)

    return sorted(merged, key=lambda item: (item["_startDt"], item["title"].lower()))


def load_epg_programs_by_channel(data_dir: Path) -> dict[str, list[dict]]:
    programs_by_channel: dict[str, list[dict]] = {}
    if not data_dir.exists():
        return programs_by_channel

    paths = sorted([*data_dir.glob("premium-*.json"), *data_dir.glob("[A-Z][A-Z].json")])
    for path in paths:
        if path.name in NON_EPG_DATA_FILES:
            continue
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        for channel in payload.get("channels") or []:
            raw_id = str(channel.get("id") or "").strip()
            stripped = strip_provider_prefix(raw_id).lower()
            if not stripped:
                continue
            parsed_programs = []
            for program in channel.get("programs") or []:
                start_raw = str(program.get("startAt") or "").strip()
                end_raw = str(program.get("endAt") or "").strip()
                if not start_raw or not end_raw:
                    continue
                try:
                    start_dt = parse_time(start_raw)
                    end_dt = parse_time(end_raw)
                except ValueError:
                    continue
                if end_dt <= start_dt:
                    continue
                parsed_programs.append(
                    {
                        "title": str(program.get("title") or "").strip(),
                        "subtitle": str(program.get("subtitle") or "").strip(),
                        "startDt": start_dt,
                        "endDt": end_dt,
                    }
                )
            if parsed_programs:
                programs_by_channel.setdefault(stripped, []).extend(parsed_programs)

    return programs_by_channel


def _overlaps_saturday_multiplex_window(start_dt: datetime, end_dt: datetime) -> bool:
    """Fallback Saturday 13:00-17:30 UTC window for Soccer Saturday when EPG is unavailable."""
    day = start_dt.date()
    if day.weekday() != 5:
        return False
    win_start = datetime(day.year, day.month, day.day, 13, 0, tzinfo=timezone.utc)
    win_end = datetime(day.year, day.month, day.day, 17, 30, tzinfo=timezone.utc)
    return start_dt < win_end and end_dt > win_start


def _station_matches_fixture(
    station: dict,
    fixture: dict,
    programs_by_channel: dict[str, list[dict]],
) -> bool:
    comp_norm = normalize_competition(fixture.get("competition"))
    station_comps = {normalize_competition(c) for c in station.get("competitions") or []}
    if not comp_norm or comp_norm not in station_comps:
        return False

    epg_patterns = [str(p).strip().lower() for p in station.get("epgShowPatterns") or [] if str(p).strip()]
    if not epg_patterns:
        return True

    epg_channel_ids = [
        strip_provider_prefix(str(cid)).strip().lower()
        for cid in (station.get("epgChannelIds") or station.get("tvgIds") or [])
        if str(cid).strip()
    ]
    channel_programs: list[dict] = []
    for cid in epg_channel_ids:
        channel_programs.extend(programs_by_channel.get(cid, []))

    start_dt: datetime = fixture["_startDt"]
    end_dt: datetime = fixture["_endDt"]

    if channel_programs:
        for prog in channel_programs:
            if not (prog["startDt"] < end_dt and prog["endDt"] > start_dt):
                continue
            haystack = f"{prog['title']} {prog['subtitle']}".lower()
            if any(pat in haystack for pat in epg_patterns):
                return True
        return False

    return _overlaps_saturday_multiplex_window(start_dt, end_dt)


def _build_active_multiplexes(
    stations: list[dict],
    matched_events_by_station: dict[str, list[dict]],
) -> list[dict]:
    station_by_id = {s["stationId"]: s for s in stations}
    multiplexes: list[dict] = []

    for station_id, events in matched_events_by_station.items():
        station = station_by_id.get(station_id)
        if not station or not events:
            continue
        sorted_events = sorted(events, key=lambda item: (item["_startDt"], item["title"].lower()))
        clusters: list[list[dict]] = []
        current_cluster: list[dict] = []
        current_end: datetime | None = None

        for event in sorted_events:
            if not current_cluster:
                current_cluster = [event]
                current_end = event["_endDt"]
                continue
            assert current_end is not None
            if event["_startDt"] - current_end <= MULTIPLEX_CLUSTER_GAP:
                current_cluster.append(event)
                if event["_endDt"] > current_end:
                    current_end = event["_endDt"]
            else:
                clusters.append(current_cluster)
                current_cluster = [event]
                current_end = event["_endDt"]

        if current_cluster:
            clusters.append(current_cluster)

        for cluster in clusters:
            start_dt = min(item["_startDt"] for item in cluster)
            end_dt = max(item["_endDt"] for item in cluster)
            competitions = sorted({item["competition"] for item in cluster if item.get("competition")})
            event_ids = [item["id"] for item in cluster]
            first_title = cluster[0]["title"]
            summary_title = (
                first_title
                if len(cluster) == 1
                else f"{first_title} + {len(cluster) - 1} more"
            )
            start_iso = format_utc_iso(start_dt)
            multiplexes.append(
                {
                    "id": f"{station_id}:{start_iso}",
                    "stationId": station_id,
                    "stationName": station["name"],
                    "shortName": station["shortName"],
                    "showName": station["showName"],
                    "language": station["language"],
                    "country": station["country"],
                    "mediaKind": station["mediaKind"],
                    "competitions": competitions,
                    "eventIds": event_ids,
                    "eventCount": len(cluster),
                    "summaryTitle": summary_title,
                    "startAt": start_iso,
                    "endAt": format_utc_iso(end_dt),
                }
            )

    return sorted(
        multiplexes,
        key=lambda item: (item["startAt"], -item["eventCount"], item["stationName"].lower()),
    )


def _public_station_dict(station: dict) -> dict:
    return {
        "stationId": station["stationId"],
        "name": station["name"],
        "shortName": station["shortName"],
        "showName": station["showName"],
        "language": station["language"],
        "country": station["country"],
        "mediaKind": station["mediaKind"],
        "aliases": list(station.get("aliases") or []),
        "tvgIds": list(station.get("tvgIds") or []),
        "competitions": list(station.get("competitions") or []),
    }


def build_live_soccer_radio_payload(
    *,
    stations_path: Path = STATIONS_PATH,
    soccer_schedule_path: Path = SOCCER_SCHEDULE_PATH,
    live_sports_path: Path = LIVE_SPORTS_PATH,
    data_dir: Path = WEB_DATA_DIR,
    now: datetime | None = None,
    lookahead_hours: int = DEFAULT_LOOKAHEAD_HOURS,
) -> dict:
    now = now or datetime.now(timezone.utc)
    languages, stations = load_station_registry(stations_path)
    fixtures = collect_soccer_fixtures(
        soccer_schedule_path=soccer_schedule_path,
        live_sports_path=live_sports_path,
        now=now,
        lookahead_hours=lookahead_hours,
    )
    programs_by_channel = load_epg_programs_by_channel(data_dir)

    matched_events_by_station: dict[str, list[dict]] = {}
    published_events: list[dict] = []

    for fixture in fixtures:
        station_ids: list[str] = []
        for station in stations:
            if _station_matches_fixture(station, fixture, programs_by_channel):
                sid = station["stationId"]
                station_ids.append(sid)
                matched_events_by_station.setdefault(sid, []).append(fixture)

        if not station_ids:
            continue

        event_payload = {
            "id": fixture["id"],
            "matchupKey": fixture["matchupKey"],
            "title": fixture["title"],
            "competition": fixture["competition"],
            "startAt": fixture["startAt"],
            "endAt": fixture["endAt"],
            "radioStationIds": station_ids,
        }
        if fixture.get("homeTeamId"):
            event_payload["homeTeamId"] = fixture["homeTeamId"]
        if fixture.get("awayTeamId"):
            event_payload["awayTeamId"] = fixture["awayTeamId"]
        published_events.append(event_payload)

    active_multiplexes = _build_active_multiplexes(stations, matched_events_by_station)

    return {
        "generatedAt": now.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
        "sport": "Football",
        "languages": languages,
        "stations": [_public_station_dict(station) for station in stations],
        "activeMultiplexes": active_multiplexes,
        "eventCount": len(published_events),
        "events": published_events,
    }


def write_live_soccer_radio_output(payload: dict, output_path: Path | str = OUTPUT_PATH) -> Path:
    destination = Path(output_path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=destination.parent, delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
        temporary.replace(destination)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return destination


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stations", type=Path, default=STATIONS_PATH, help="Curated radio stations JSON.")
    parser.add_argument("--soccer-schedule", type=Path, default=SOCCER_SCHEDULE_PATH, help="ESPN soccer schedule JSON.")
    parser.add_argument("--live-sports", type=Path, default=LIVE_SPORTS_PATH, help="Fallback live-sports.json path.")
    parser.add_argument("--data-dir", type=Path, default=WEB_DATA_DIR, help="Guide JSON directory (default: web/data).")
    parser.add_argument("--output", type=Path, default=OUTPUT_PATH, help="Output JSON destination.")
    parser.add_argument("--lookahead-hours", type=int, default=DEFAULT_LOOKAHEAD_HOURS, help="Lookahead window in hours.")
    args = parser.parse_args(argv)

    payload = build_live_soccer_radio_payload(
        stations_path=args.stations,
        soccer_schedule_path=args.soccer_schedule,
        live_sports_path=args.live_sports,
        data_dir=args.data_dir,
        lookahead_hours=args.lookahead_hours,
    )
    write_live_soccer_radio_output(payload, args.output)
    try:
        display = args.output.relative_to(ROOT)
    except ValueError:
        display = args.output
    print(
        f"Wrote {payload['eventCount']} soccer radio events and {len(payload['activeMultiplexes'])} multiplexes to {display}",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
