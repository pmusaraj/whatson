#!/usr/bin/env python3
"""Build an uncapped deterministic live/upcoming sports schedule feed."""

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
        GENERIC_SPORTS_TITLE_RE,
        HISTORICAL_YEAR_RE,
        LIVE_SIGNAL_RE,
        PPV_SIGNAL_RE,
        REPLAY_OR_SHOULDER_RE,
        SOCCER_SCHEDULE_PATH,
        SPORT_KEYWORDS,
        _HYPHEN_MATCHUP_SPORTS,
        _NON_SPORTS_CHANNEL_RE,
        _TITLE_REPLAY_OR_SHOULDER_RE,
        canonical_network_id,
        enrich_program_with_soccer_schedule,
        extract_matchup_key,
        infer_competition,
        infer_sport_type,
        is_excluded_pick_sport,
        load_soccer_schedule,
    )
except ModuleNotFoundError:
    from scripts.build_web_data import (
        GENERIC_SPORTS_TITLE_RE,
        HISTORICAL_YEAR_RE,
        LIVE_SIGNAL_RE,
        PPV_SIGNAL_RE,
        REPLAY_OR_SHOULDER_RE,
        SOCCER_SCHEDULE_PATH,
        SPORT_KEYWORDS,
        _HYPHEN_MATCHUP_SPORTS,
        _NON_SPORTS_CHANNEL_RE,
        _TITLE_REPLAY_OR_SHOULDER_RE,
        canonical_network_id,
        enrich_program_with_soccer_schedule,
        extract_matchup_key,
        infer_competition,
        infer_sport_type,
        is_excluded_pick_sport,
        load_soccer_schedule,
    )

ROOT = Path(__file__).resolve().parents[1]
WEB_DATA_DIR = ROOT / "web" / "data"
OUTPUT_PATH = WEB_DATA_DIR / "live-sports.json"
DEFAULT_LOOKAHEAD_HOURS = 60
SIMULCAST_WINDOW = timedelta(minutes=90)
REPEAT_WINDOW = timedelta(minutes=30)
MAX_EVENT_DURATION = timedelta(hours=12)

GENERIC_TITLE_RE = GENERIC_SPORTS_TITLE_RE
DOCUMENTARY_OR_SERIES_CATEGORY_RE = re.compile(
    r"documentary|documentaire|documental|dokument|series|s[eé]rie|drama",
    re.I,
)
PLACEHOLDER_TITLE_RE = re.compile(
    r"^(?:untitled|no events?|no upcoming events?|aucun [eé]v[eé]nement|sin eventos|nessun evento.*|"
    r"(?:\.\.\s*)?programmes coming soon|fin des programmes|pas de diffusion|"
    r"vivez en direct les [eé]v[eé]nements de canal\+.*|"
    r"bein sports, le plus grand des spectacles|cha[îi]ne [eé]v[eé]nementielle.*)$",
    re.I,
)
SPORT_CATEGORIES = SPORT_KEYWORDS
US_OPEN_RE = re.compile(r"\bu\.?s\.? open\b|amerika a[cç][ıi]k", re.I)
WRAPPER_STRIP_RE = re.compile(
    r"^(?:live|en direct|en directo|en vivo|ao vivo|em direto|directo|direto|diretta|canl[ıi])\s*[:\-–—|]+\s*",
    re.I,
)
UEFA_WOMENS_CHAMPIONS_LEAGUE_PREFIX_RE = re.compile(r"^UEFA\s+Women['’]?s\s+Champions\s+League\s*:\s*", re.I)
UEFA_CHAMPIONS_LEAGUE_PREFIX_RE = re.compile(r"^UEFA\s+Champions\s+League\s*:\s*", re.I)


def clean_event_title(title: str) -> str:
    """Strip a leading 'UEFA Champions League:' or 'UEFA Women's Champions League:' prefix from an event title."""
    cleaned = title.strip()
    trimmed = UEFA_WOMENS_CHAMPIONS_LEAGUE_PREFIX_RE.sub("", cleaned).strip()
    if trimmed == cleaned:
        trimmed = UEFA_CHAMPIONS_LEAGUE_PREFIX_RE.sub("", cleaned).strip()
    return trimmed or cleaned


def parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)


def normalized_text(value: str) -> str:
    folded = "".join(
        char for char in unicodedata.normalize("NFKD", str(value)) if not unicodedata.combining(char)
    )
    return " ".join("".join(char.lower() if char.isalnum() else " " for char in folded).split())


def strip_provider_prefix(channel_id: str) -> str:
    if ":" not in channel_id:
        return channel_id
    return channel_id.split(":", 1)[1]


def repetition_key(program: dict) -> str:
    return normalized_text(f"{program.get('title') or ''} {program.get('subtitle') or ''}")


def display_title(title: str, subtitle: str | None) -> str:
    clean_title = title.strip()
    clean_sub = (subtitle or "").strip()
    if clean_sub and extract_matchup_key(clean_sub) and not extract_matchup_key(clean_title):
        return clean_event_title(f"{clean_title}: {clean_sub}")
    return clean_event_title(clean_title)


def fallback_event_key(title: str, subtitle: str | None, sport_type: str | None) -> tuple[str, ...]:
    cleaned = WRAPPER_STRIP_RE.sub("", title.strip())
    return (
        "event",
        (sport_type or "").lower(),
        normalized_text(cleaned),
        normalized_text(subtitle or ""),
    )


def metadata_score(airing: dict) -> int:
    return sum(
        1
        for key in ("subtitle", "description", "sportType", "competition", "matchupKey", "canonicalNetworkId")
        if airing.get(key)
    ) + (1 if not airing.get("fromPremium", True) else 2)


def is_eligible_airing(
    program: dict,
    *,
    from_premium: bool,
    now: datetime,
    lookahead_hours: int,
    aired_earlier: bool,
    channel_id: str = "",
    channel_name: str = "",
) -> bool:
    title = str(program.get("title") or "").strip()
    subtitle = str(program.get("subtitle") or "").strip()
    description = str(program.get("description") or "").strip()
    if len(title) < 4 or PLACEHOLDER_TITLE_RE.match(title):
        return False
    if GENERIC_TITLE_RE.match(title) and not extract_matchup_key(subtitle):
        return False

    try:
        start = parse_time(program["startAt"])
        end = parse_time(program["endAt"])
    except (KeyError, TypeError, ValueError):
        return False

    if end <= now or start >= end or start >= now + timedelta(hours=lookahead_hours):
        return False
    if end - start > MAX_EVENT_DURATION:
        return False

    if aired_earlier or program.get("previouslyShown") or program.get("isReplay") is True:
        return False

    title_and_sub = f"{title} {subtitle}"
    if _TITLE_REPLAY_OR_SHOULDER_RE.search(title_and_sub) or HISTORICAL_YEAR_RE.search(title_and_sub):
        return False

    combined = f"{title} {subtitle} {description}"
    if REPLAY_OR_SHOULDER_RE.search(combined):
        return False

    categories = {str(cat).lower() for cat in program.get("categories") or []}
    if DOCUMENTARY_OR_SERIES_CATEGORY_RE.search(" ".join(categories)):
        return False

    is_non_sport_channel = bool(_NON_SPORTS_CHANNEL_RE.search(channel_id) or _NON_SPORTS_CHANNEL_RE.search(channel_name))
    is_ppv = False if is_non_sport_channel else (bool(program.get("isPPV")) or bool(PPV_SIGNAL_RE.search(combined)))
    sport_context = " ".join(part for part in (subtitle, description) if part) or None
    sport_type = program.get("sportType") or infer_sport_type(title, sport_context, list(categories), channel_id, channel_name)
    competition = program.get("competition") or infer_competition(title, sport_context, list(categories), channel_id, channel_name)
    if is_excluded_pick_sport(program, sport_type=sport_type, competition=competition):
        return False
    has_sport_signal = bool(
        sport_type
        or competition
        or (categories & SPORT_CATEGORIES)
        or is_ppv
    )
    if not has_sport_signal:
        return False

    if program.get("isLive") is True:
        return True
    if program.get("isLive") is False and not is_ppv:
        return False

    matchup_key = program.get("matchupKey") or extract_matchup_key(
        title,
        subtitle,
        allow_hyphen=sport_type in _HYPHEN_MATCHUP_SPORTS,
    )
    if matchup_key or is_ppv or {"mls", "apple tv"} <= categories or US_OPEN_RE.search(combined):
        return True

    return bool(LIVE_SIGNAL_RE.search(combined)) and (from_premium or bool(sport_type or competition))


def collect_live_sports_airings(
    data_dir: Path | str = WEB_DATA_DIR,
    now: datetime | None = None,
    *,
    lookahead_hours: int = DEFAULT_LOOKAHEAD_HOURS,
    soccer_schedule: dict | None = None,
) -> list[dict]:
    now = now or datetime.now(timezone.utc)
    data_path = Path(data_dir)
    paths = sorted([*data_path.glob("premium-*.json"), *data_path.glob("[A-Z][A-Z].json")])

    entries: list[tuple[bool, dict, dict, dict]] = []
    earliest: dict[tuple[str | None, str], datetime] = {}

    for path in paths:
        from_premium = path.name.startswith("premium-")
        payload = json.loads(path.read_text(encoding="utf-8"))
        country = payload.get("country")
        for channel in payload.get("channels") or []:
            channel_id = str(channel.get("id") or "")
            channel_name = str(channel.get("name") or channel_id)
            for program in channel.get("programs") or []:
                if soccer_schedule is not None:
                    program = enrich_program_with_soccer_schedule(
                        program,
                        soccer_schedule,
                        channel_id=channel_id,
                        channel_name=channel_name,
                    )
                entries.append((from_premium, payload, channel, program))
                if program.get("isReplay") is True:
                    continue
                rep = repetition_key(program)
                if not rep:
                    continue
                try:
                    start = parse_time(program["startAt"])
                except (KeyError, TypeError, ValueError):
                    continue
                key = (country, rep)
                if key not in earliest or start < earliest[key]:
                    earliest[key] = start

    deduped: dict[tuple[str, str, str, str], dict] = {}
    for from_premium, payload, channel, program in entries:
        country = str(payload.get("country") or "")
        rep = repetition_key(program)
        aired_earlier = False
        if rep and (country, rep) in earliest:
            try:
                aired_earlier = parse_time(program["startAt"]) > earliest[(country, rep)] + REPEAT_WINDOW
            except (KeyError, TypeError, ValueError):
                aired_earlier = False

        channel_id = str(channel.get("id") or "")
        channel_name = str(channel.get("name") or channel_id)
        if not is_eligible_airing(
            program,
            from_premium=from_premium,
            now=now,
            lookahead_hours=lookahead_hours,
            aired_earlier=aired_earlier,
            channel_id=channel_id,
            channel_name=channel_name,
        ):
            continue

        title = str(program["title"]).strip()
        subtitle = program.get("subtitle")
        description = program.get("description")
        categories = list(program.get("categories") or [])
        sport_context = " ".join(part for part in (subtitle, description) if part) or None
        sport_type = program.get("sportType") or infer_sport_type(title, sport_context, categories, channel_id, channel_name)
        competition = program.get("competition") or infer_competition(title, sport_context, categories, channel_id, channel_name)
        matchup_key = program.get("matchupKey") or extract_matchup_key(
            title,
            subtitle,
            allow_hyphen=sport_type in _HYPHEN_MATCHUP_SPORTS,
        )
        canon = channel.get("canonicalNetworkId") or canonical_network_id(channel_id, channel_name, country)
        is_non_sport_channel = bool(_NON_SPORTS_CHANNEL_RE.search(channel_id) or _NON_SPORTS_CHANNEL_RE.search(channel_name))
        is_ppv = False if is_non_sport_channel else (
            bool(program.get("isPPV")) or bool(PPV_SIGNAL_RE.search(f"{channel_id} {channel_name} {title} {subtitle or ''}"))
        )
        resolved_title = display_title(title, subtitle)

        airing = {
            "country": country,
            "countryName": payload.get("countryName") or country,
            "channelId": channel_id,
            "channelName": channel_name,
            "canonicalNetworkId": canon,
            "sourceTitle": title,
            "title": resolved_title,
            "subtitle": subtitle,
            "description": description,
            "sportType": sport_type,
            "competition": competition,
            "matchupKey": matchup_key,
            "isPPV": is_ppv,
            "startAt": program["startAt"],
            "endAt": program["endAt"],
            "fromPremium": from_premium,
        }

        dedupe_key = (
            country,
            strip_provider_prefix(channel_id).lower(),
            normalized_text(resolved_title),
            program["startAt"],
        )
        existing = deduped.get(dedupe_key)
        if existing is None or metadata_score(airing) > metadata_score(existing):
            deduped[dedupe_key] = airing

    return sorted(
        deduped.values(),
        key=lambda item: (item["startAt"], item["country"], item["channelName"].lower(), item["title"].lower()),
    )


def _group_key_for_airing(airing: dict) -> tuple[str, ...]:
    if airing.get("matchupKey"):
        return ("matchup", airing["matchupKey"])
    return fallback_event_key(airing["sourceTitle"], airing.get("subtitle"), airing.get("sportType"))


def _pick_representative_title(group: list[dict]) -> str:
    def rank(airing: dict) -> tuple[int, int, int, int]:
        title = airing["title"]
        country_pref = 1 if airing["country"] in {"UK", "US", "CA"} else 0
        has_matchup = 1 if airing.get("matchupKey") else 0
        not_wrapper = 0 if WRAPPER_STRIP_RE.match(title) else 1
        return (has_matchup, not_wrapper, country_pref, metadata_score(airing))

    return max(group, key=rank)["title"]


def group_live_sports(airings: list[dict]) -> list[dict]:
    """Group matching live/upcoming broadcasts across countries into unified events."""
    buckets: dict[tuple[str, ...], list[dict]] = {}
    for airing in airings:
        buckets.setdefault(_group_key_for_airing(airing), []).append(airing)

    clusters: list[list[dict]] = []
    for items in buckets.values():
        items_sorted = sorted(items, key=lambda item: parse_time(item["startAt"]))
        group_windows: list[tuple[datetime, datetime, datetime, list[dict]]] = []

        for item in items_sorted:
            start = parse_time(item["startAt"])
            end = parse_time(item["endAt"])
            placed = False
            for idx, (first_start, last_start, min_end, members) in enumerate(group_windows):
                new_first = min(first_start, start)
                new_last = max(last_start, start)
                new_min_end = min(min_end, end)
                if new_last - new_first <= SIMULCAST_WINDOW and new_last < new_min_end:
                    members.append(item)
                    group_windows[idx] = (new_first, new_last, new_min_end, members)
                    placed = True
                    break
            if not placed:
                group_windows.append((start, start, end, [item]))

        for _, _, _, members in group_windows:
            clusters.append(members)

    events: list[dict] = []
    for members in clusters:
        best_meta = max(members, key=metadata_score)
        channel_by_key: dict[tuple[str, str], dict] = {}
        for item in members:
            chan_identity = item.get("canonicalNetworkId") or normalized_text(item["channelName"])
            key = (item["country"], chan_identity)
            prev = channel_by_key.get(key)
            if prev is None or metadata_score(item) > metadata_score(prev):
                channel_by_key[key] = item

        channels = []
        for item in sorted(channel_by_key.values(), key=lambda c: (c["country"], c["channelName"].lower())):
            channel_entry = {
                "country": item["country"],
                "countryName": item["countryName"],
                "channelId": item["channelId"],
                "channelName": item["channelName"],
                "sourceTitle": item["sourceTitle"],
                "startAt": item["startAt"],
                "endAt": item["endAt"],
            }
            if item.get("canonicalNetworkId"):
                channel_entry["canonicalNetworkId"] = item["canonicalNetworkId"]
            channels.append(channel_entry)

        start_at = min(members, key=lambda item: parse_time(item["startAt"]))["startAt"]
        end_at = max(members, key=lambda item: parse_time(item["endAt"]))["endAt"]
        competition = (
            "Women's Champions League"
            if any(m.get("competition") == "Women's Champions League" for m in members)
            else next((m["competition"] for m in members if m.get("competition")), best_meta.get("competition"))
        )
        event = {
            "id": "",
            "title": _pick_representative_title(members),
            "subtitle": next((m["subtitle"] for m in members if m.get("subtitle")), None),
            "description": next((m["description"] for m in members if m.get("description")), None),
            "sportType": next((m["sportType"] for m in members if m.get("sportType")), best_meta.get("sportType")),
            "competition": competition,
            "highlightType": "liveSport",
            "isLive": True,
            "isPPV": any(item.get("isPPV") for item in members),
            "startAt": start_at,
            "endAt": end_at,
            "channels": channels,
        }
        if best_meta.get("matchupKey"):
            event["matchupKey"] = best_meta["matchupKey"]
        events.append(event)

    events.sort(key=lambda item: (parse_time(item["startAt"]), -len(item["channels"]), item["title"].lower()))
    for index, event in enumerate(events, 1):
        event["id"] = f"live-{index}"
    return events


def build_live_sports_payload(
    data_dir: Path | str = WEB_DATA_DIR,
    now: datetime | None = None,
    *,
    lookahead_hours: int = DEFAULT_LOOKAHEAD_HOURS,
    soccer_schedule: dict | None = None,
) -> dict:
    now = now or datetime.now(timezone.utc)
    airings = collect_live_sports_airings(
        data_dir,
        now=now,
        lookahead_hours=lookahead_hours,
        soccer_schedule=soccer_schedule,
    )
    events = group_live_sports(airings)
    return {
        "generatedAt": now.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
        "eventCount": len(events),
        "picks": events,
    }


def write_live_sports_output(payload: dict, output_path: Path | str = OUTPUT_PATH) -> Path:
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
    parser.add_argument("--data-dir", type=Path, default=WEB_DATA_DIR, help="Guide JSON directory (default: web/data).")
    parser.add_argument("--output", type=Path, default=OUTPUT_PATH, help="Live sports JSON destination.")
    parser.add_argument("--lookahead-hours", type=int, default=DEFAULT_LOOKAHEAD_HOURS, help="Lookahead window in hours.")
    parser.add_argument("--soccer-schedule", type=Path, default=SOCCER_SCHEDULE_PATH, help="Optional ESPN soccer schedule JSON.")
    args = parser.parse_args(argv)

    soccer_schedule = load_soccer_schedule(args.soccer_schedule) if args.soccer_schedule else None
    payload = build_live_sports_payload(args.data_dir, lookahead_hours=args.lookahead_hours, soccer_schedule=soccer_schedule)
    write_live_sports_output(payload, args.output)
    try:
        display = args.output.relative_to(ROOT)
    except ValueError:
        display = args.output
    print(f"Wrote {payload['eventCount']} live sports events to {display}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
