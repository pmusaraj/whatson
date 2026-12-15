#!/usr/bin/env python3
"""Prerender editor picks for readers that have not run JavaScript."""

import json
import re
import sys
import unicodedata
from datetime import datetime, timezone
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from build_editor_picks import league_rank
START = "<!-- editor-picks:start -->"
END = "<!-- editor-picks:end -->"


def parse_time(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)


LEAGUE_CHIPS = [
    ("Premier League", "pl", r"\bpremier league\b"),
    ("La Liga", "laliga", r"\bla\s*liga\b"),
    ("Serie A", "seriea", r"\bserie a\b"),
    ("Ligue 1", "ligue1", r"\bligue 1\b"),
    ("Bundesliga", "buli", r"\bbundesliga\b"),
    (
        "Women's Champions League",
        "ucl",
        r"\bwomen['\u2019]?s\s+(?:uefa\s+)?champions league\b|\buwcl\b|"
        r"\bchampions league\s+(?:women|f[eé]minin[ae]?|femenin[ao]|frauen|der\s+frauen)\b|"
        r"\bfrauen[- ]champions league\b|"
        r"\bliga (?:dos campe[oõ]es|de campeones)[^.\n]*f[eé]minin|"
        r"\bliga (?:dos campe[oõ]es|de campeones)[^.\n]*femenin|"
        r"\bligue des champions[^.\n]*f[eé]minin",
    ),
    ("Champions League", "ucl", r"\bchampions league\b"),
    ("Europa League", "uel", r"\beuropa league\b"),
    ("Formula 1", "f1", r"\bformula 1\b|\bf1\b"),
    ("MotoGP", "motogp", r"\bmotogp\b"),
    ("NFL", "nfl", r"\bnfl\b"),
    ("NBA", "nba", r"\bnba\b"),
    ("NHL", "nhl", r"\bnhl\b"),
    ("MLB", "mlb", r"\bmlb\b"),
    ("MLS", "mls", r"\bmls\b"),
    ("UFC", "ufc", r"\bufc\b"),
]

def pick_league(pick):
    import re
    text = " ".join(
        str(value)
        for value in (
            pick.get("title"),
            pick.get("subtitle"),
            pick.get("competition"),
            pick.get("sportType"),
            *(pick.get("categories") or []),
        )
        if value
    )
    for label, cls, pattern in LEAGUE_CHIPS:
        if re.search(pattern, text, re.I):
            return label, cls
    known = {"cricket", "rugby", "tennis", "golf", "cycling", "boxing", "mma", "hockey",
             "basketball", "baseball", "football", "soccer", "darts", "snooker",
             "athletics", "swimming", "skiing", "surfing", "sailing", "triathlon",
             "wrestling", "handball", "volleyball", "badminton", "squash"}
    for category in pick.get("categories") or []:
        if str(category).lower() in known:
            return str(category), "generic"
    if re.search(r"\bt20\b|\bashes\b", text, re.I):
        return "Cricket", "generic"
    if pick.get("competition"):
        return pick["competition"], "generic"
    if pick.get("sportType"):
        return pick["sportType"], "generic"
    return None


def display_title(pick):
    labels = []
    if pick.get("competition"):
        labels.append(pick["competition"])
    league = pick_league(pick)
    if league and league[0] not in labels:
        labels.append(league[0])
    title = pick["title"]
    for name in labels:
        label = re.escape(name).replace("'", r"['\u2019]")
        stripped = re.sub(
            r"^(?:uefa\s+)?" + label + r"(?:\s+(?:football|basketball|hockey|baseball|soccer))?\s*[:\u2014\u2013-]\s*",
            "",
            title,
            flags=re.I,
        )
        stripped = re.sub(
            r"\s*(?:\u2014|\u2013|-)\s*(?:uefa\s+)?" + label + r"$|\s*\((?:uefa\s+)?" + label + r"\)$",
            "",
            stripped,
            flags=re.I,
        )
        if stripped and stripped != title:
            return stripped
    return title


CREST_COLORS = ["#126e5a", "#1d4fa3", "#a32323", "#8a4b00", "#4a2d8a", "#0e6e8c", "#7a3b00"]


def _normalize_team(name):
    text = unicodedata.normalize("NFD", str(name or ""))
    text = "".join(char for char in text if not unicodedata.combining(char))
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", text.lower())).strip()


def _team_logos():
    global _TEAM_LOGOS_CACHE
    try:
        return _TEAM_LOGOS_CACHE
    except NameError:
        pass
    try:
        _TEAM_LOGOS_CACHE = json.loads((ROOT / "web" / "data" / "team-logos.json").read_text(encoding="utf-8"))
    except OSError:
        _TEAM_LOGOS_CACHE = {}
    return _TEAM_LOGOS_CACHE


TEAM_NAME_SUFFIXES = ("town", "city", "united", "hotspur", "wanderers", "albion", "rovers",
                       "county", "fc", "cf", "sc", "ac", "ud", "rcd", "rc", "ssc", "ss", "cd")


def team_logo(name):
    logos = _team_logos()
    key = _normalize_team(name)
    if not key or key in logos:
        return logos.get(key)
    # Club names vary ("Leeds United" vs "Leeds"): strip trailing suffixes.
    parts = key.split(" ")
    while len(parts) > 1 and parts[-1] in TEAM_NAME_SUFFIXES:
        parts.pop()
        if " ".join(parts) in logos:
            return logos[" ".join(parts)]
    return None


def crest(name):
    import re
    words = [word for word in re.split(r"\s+", name) if word]
    initials = (words[0][0] + words[1][0]).upper() if len(words) > 1 else name[:3].upper()
    hashed = 0
    for char in name:
        hashed = (hashed * 31 + ord(char)) % (2 ** 32)
    logo = team_logo(name)
    if not logo:
        return (f'<span class="editor-pick-crest" style="background:{CREST_COLORS[hashed % len(CREST_COLORS)]}">'
                f'{escape(initials)}</span>')
    img = (f'<img class="editor-pick-crest-logo" src="{escape(logo)}" alt="" loading="lazy" '
           f'onerror="this.parentNode.style.background=\'#69635b\';this.remove()">')
    return f'<span class="editor-pick-crest">{escape(initials)}{img}</span>'


NON_TEAM_AT_SPORTS = {
    "golf",
    "tennis",
    "cycling",
    "boxing",
    "mma",
    "combat sports",
    "motorsport",
    "motorsports",
    "formula 1",
    "f1",
    "motogp",
    "ufc",
    "athletics",
    "swimming",
    "skiing",
    "surfing",
    "sailing",
    "triathlon",
    "wrestling",
    "badminton",
    "squash",
    "poker",
}
NON_TEAM_AT_SIDE_RE = re.compile(
    r"\b(?:fight night|grand prix|championship|invitational|open|tour|stage|preliminary|main card|arena|stadium|garden|home)\b",
    re.I,
)


def split_teams(pick):
    title = display_title(pick)
    vs_parts = re.split(r"\s+vs\.?\s+|\s+v\s+|\s+@\s+", title, flags=re.I)
    if len(vs_parts) == 2:
        home = vs_parts[0].strip()
        away = re.split(r"\s+[\u2014\u2013-]\s+", vs_parts[1].strip())[0].strip()
        return (home, away) if home and away else None
    at_parts = re.split(r"\s+at\s+", title, flags=re.I)
    if len(at_parts) != 2:
        return None
    left = at_parts[0].strip()
    right = re.split(r"\s+[\u2014\u2013-]\s+", at_parts[1].strip())[0].strip()
    if not left or not right:
        return None
    if not team_logo(left) and not team_logo(right):
        league = pick_league(pick)
        sport_labels = [
            str(value).lower()
            for value in (
                league[0] if league else None,
                league[1] if league else None,
                pick.get("sportType"),
                *(pick.get("categories") or []),
            )
            if value
        ]
        if any(label in NON_TEAM_AT_SPORTS for label in sport_labels):
            return None
        if NON_TEAM_AT_SIDE_RE.search(left) or NON_TEAM_AT_SIDE_RE.search(right):
            return None
    return (left, right)


def day_label(start, now):
    diff = (start.date() - now.date()).days
    if diff <= 0:
        return "Tonight"
    if diff == 1:
        return "Tomorrow"
    return start.strftime("%A")


def render_picks(picks, now, generated_at=None):
    events = []
    for pick in picks:
        if pick.get("highlightType") != "liveSport" or league_rank(pick) < 0:
            continue
        airings = [airing for airing in pick.get("channels", [pick]) if parse_time(airing["endAt"]) > now]
        if not airings:
            continue
        start = parse_time(pick["startAt"])
        names = []
        seen = set()
        countries = {}
        for airing in airings:
            key = (airing.get("country", ""), airing["channelName"])
            if key in seen or countries.get(key[0], 0) >= 3:
                continue
            seen.add(key)
            countries[key[0]] = countries.get(key[0], 0) + 1
            names.append(airing["channelName"])
        league = pick_league(pick)
        league_html = (f'<span class="editor-pick-league editor-pick-league-{league[1]}">{escape(league[0])}</span>'
                       if league else "")
        teams = split_teams(pick)
        if teams:
            home, away = teams
            team_rows = (
                f'<div class="editor-pick-team">{crest(home)}<span class="editor-pick-team-name">{escape(home)}</span></div>'
                f'<div class="editor-pick-team">{crest(away)}<span class="editor-pick-team-name">{escape(away)}</span></div>')
        else:
            team_rows = f'<div class="editor-pick-team"><span class="editor-pick-team-name">{escape(display_title(pick))}</span></div>'
        extra = f" +{len(names) - 1} more" if len(names) > 1 else ""
        league_row = (f'  <div class="editor-pick-league-row">{league_html}</div>\n' if league else "")
        events.append(((start, league_rank(pick)), day_label(start, now), (
            '<article class="editor-pick-result">\n'
            f'{league_row}'
            '  <div class="editor-pick-fixture">\n'
            f'    <div class="editor-pick-teams">{team_rows}</div>\n'
            f'    <div class="editor-pick-kickoff">{start:%H:%M}</div>\n'
            '  </div>\n'
            f'  <span class="editor-pick-watch">Catch it live on <strong>{escape(names[0])}</strong>{extra}</span>\n'
            '</article>'
        )))
    groups = []
    for (_, _rank), label, html in sorted(events, key=lambda event: event[0]):
        if groups and groups[-1][0] == label:
            groups[-1][1].append(html)
        else:
            groups.append((label, [html]))
    rows = []
    for label, htmls in groups:
        rows.append(
            f'<section class="editor-pick-day-group">'
            f'<div class="editor-pick-day-head">{escape(label)}<span class="editor-pick-day-count">{len(htmls)} match{"es" if len(htmls) != 1 else ""}</span></div>'
            + "".join(htmls) + '</section>')
    if rows:
        count = f"{sum(len(htmls) for _, htmls in groups)} pick" + ("" if sum(len(htmls) for _, htmls in groups) == 1 else "s")
        updated = f" \u00b7 updated {parse_time(generated_at):%b %d, %H:%M} UTC" if generated_at else ""
        meta = f'<p class="editor-picks-meta">{escape(count + updated + " \u00b7 refreshes throughout the day")}</p>'
    else:
        updated = f" Last updated {parse_time(generated_at):%b %d, %H:%M} UTC \u00b7 picks refresh throughout the day." if generated_at else ""
        meta = ("<p class=\"empty-program\">No upcoming editor\u2019s picks right now \u2014 "
                f"the next slate lands soon.{escape(updated)}</p>")
    visibility = "" if rows else " hidden"
    return (
        f'<section id="editor-picks" class="editor-picks" aria-label="Editor\'s Picks"{visibility}>\n'
        f'  <div id="editor-picks-list" class="show-results-list">{meta}' + "".join(rows) + '</div>\n'
        '</section>'
    )


def build_html(template, picks, now, generated_at=None):
    before, section = template.split(START)
    _, after = section.split(END)
    return before + START + "\n" + render_picks(picks, now, generated_at) + "\n" + END + after


if __name__ == "__main__":
    path = ROOT / "web" / "index.html"
    data = json.loads((ROOT / "web" / "data" / "editors-picks.json").read_text())
    path.write_text(build_html(path.read_text(), data.get("picks", []), datetime.now(timezone.utc), data.get("generatedAt")))
    print("Prerendered editor picks in web/index.html")
