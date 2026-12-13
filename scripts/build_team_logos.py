#!/usr/bin/env python3
"""Build a team-name -> logo-URL lookup from frertommy/team-logos and ESPN NHL logos.

Output (web/data/team-logos.json) maps normalized team names and common
aliases to small white-disc badge URLs. Soccer, NFL, NBA, and MLB badges
come from the frertommy/team-logos manifest; NHL 128x128 white-disc badges
are generated from ESPN's public NHL teams API into web/images/team-logos/nhl/.
Renderers fall back to monogram crests for anything unmapped (MLS, rugby/cricket
nations, ...).
"""

import io
import json
import math
import re
import unicodedata
import urllib.parse
import urllib.request
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
MANIFEST_URL = "https://raw.githubusercontent.com/frertommy/team-logos/main/manifest.json"
ESPN_NHL_TEAMS_URL = "https://site.web.api.espn.com/apis/site/v2/sports/hockey/nhl/teams?limit=50"
OUTPUT_PATH = ROOT / "web" / "data" / "team-logos.json"
NHL_BADGE_DIR = ROOT / "web" / "images" / "team-logos" / "nhl"
NHL_BADGE_WEB_PREFIX = "images/team-logos/nhl/"
BASE_URL = "https://raw.githubusercontent.com/frertommy/team-logos/main/"
BADGE_SIZE = 128
CIRCLE_PAD = 0.10
USER_AGENT = "Mozilla/5.0 (whatson-logo-fetch)"

# Hand aliases: normalized short name -> normalized manifest team name.
ALIASES = {
    "man united": "manchester united",
    "man utd": "manchester united",
    "manchester utd": "manchester united",
    "man city": "manchester city",
    "spurs": "tottenham",
    "tottenham": "tottenham",
    "west ham": "west ham",
    "wolves": "wolves",
    "wolverhampton wanderers": "wolves",
    "wolverhampton": "wolves",
    "leeds": "leeds",
    "newcastle": "newcastle",
    "aston villa": "aston villa",
    "nottingham": "nottingham forest",
    "forest": "nottingham forest",
    "brighton": "brighton",
    "bournemouth": "bournemouth",
    "palace": "crystal palace",
    "sunderland": "sunderland",
    "coventry": "coventry",
    "hull": "hull city",
    "ipswich": "ipswich",
    "burnley": "burnley",
    "fulham": "fulham",
    "everton": "everton",
    "barca": "barcelona",
    "fc barcelona": "barcelona",
    "atletico": "atletico madrid",
    "atletico de madrid": "atletico madrid",
    "athletic": "athletic club",
    "athletic bilbao": "athletic club",
    "bilbao": "athletic club",
    "betis": "real betis",
    "sociedad": "real sociedad",
    "celta": "celta vigo",
    "deportivo de la coruna": "deportivo la coruna",
    "brighton hove albion": "brighton",
    "brighton hove": "brighton",
    "alaves": "alaves",
    "levante": "levante",
    "rayo": "rayo vallecano",
    "vallecano": "rayo vallecano",
    "mallorca": "mallorca",
    "espanyol": "espanyol",
    "osasuna": "osasuna",
    "getafe": "getafe",
    "girona": "girona",
    "sevilla": "sevilla",
    "juve": "juventus",
    "napoli": "napoli",
    "roma": "as roma",
    "lazio": "lazio",
    "milan": "ac milan",
    "inter": "inter",
    "inter milan": "inter",
    "internazionale": "inter",
    "fc internazionale": "inter",
    "atalanta": "atalanta",
    "torino": "torino",
    "fiorentina": "fiorentina",
    "bologna": "bologna",
    "udinese": "udinese",
    "como": "como",
    "cagliari": "cagliari",
    "verona": "hellas verona",
    "hellas": "hellas verona",
    "sassuolo": "sassuolo",
    "genoa": "genoa",
    "lecce": "lecce",
    "parma": "parma",
    "bayern": "bayern munchen",
    "bayern munich": "bayern munchen",
    "fc bayern munich": "bayern munchen",
    "fc bayern munchen": "bayern munchen",
    "dortmund": "borussia dortmund",
    "leverkusen": "bayer leverkusen",
    "leipzig": "rb leipzig",
    "stuttgart": "vfb stuttgart",
    "frankfurt": "eintracht frankfurt",
    "wolfsburg": "vfl wolfsburg",
    "gladbach": "borussia monchengladbach",
    "werder": "werder bremen",
    "bremen": "werder bremen",
    "schalke": "fc schalke 04",
    "hamburg": "hamburger sv",
    "koln": "1 fc koln",
    "cologne": "1 fc koln",
    "mainz": "fsv mainz 05",
    "augsburg": "fc augsburg",
    "hoffenheim": "1899 hoffenheim",
    "freiburg": "sc freiburg",
    "st pauli": "fc st pauli",
    "union": "union berlin",
    "heidenheim": "1 fc heidenheim",
    "psg": "paris saint germain",
    "paris sg": "paris saint germain",
    "marseille": "marseille",
    "olympique marseille": "marseille",
    "lyon": "lyon",
    "olympique lyon": "lyon",
    "monaco": "monaco",
    "lille": "lille",
    "lens": "lens",
    "nice": "nice",
    "sporting": "sporting cp",
    # NBA
    "hawks": "atlanta hawks",
    "celtics": "boston celtics",
    "nets": "brooklyn nets",
    "hornets": "charlotte hornets",
    "bulls": "chicago bulls",
    "cavaliers": "cleveland cavaliers",
    "cavs": "cleveland cavaliers",
    "mavericks": "dallas mavericks",
    "mavs": "dallas mavericks",
    "nuggets": "denver nuggets",
    "pistons": "detroit pistons",
    "warriors": "golden state warriors",
    "gs warriors": "golden state warriors",
    "rockets": "houston rockets",
    "pacers": "indiana pacers",
    "los angeles clippers": "la clippers",
    "clippers": "la clippers",
    "lakers": "los angeles lakers",
    "la lakers": "los angeles lakers",
    "grizzlies": "memphis grizzlies",
    "heat": "miami heat",
    "bucks": "milwaukee bucks",
    "timberwolves": "minnesota timberwolves",
    "pelicans": "new orleans pelicans",
    "no pelicans": "new orleans pelicans",
    "knicks": "new york knicks",
    "ny knicks": "new york knicks",
    "thunder": "oklahoma city thunder",
    "okc thunder": "oklahoma city thunder",
    "magic": "orlando magic",
    "76ers": "philadelphia 76ers",
    "sixers": "philadelphia 76ers",
    "suns": "phoenix suns",
    "phx suns": "phoenix suns",
    "trail blazers": "portland trail blazers",
    "blazers": "portland trail blazers",
    "sac kings": "sacramento kings",
    "sa spurs": "san antonio spurs",
    "raptors": "toronto raptors",
    "jazz": "utah jazz",
    "wizards": "washington wizards",
    # NFL
    "falcons": "atlanta falcons",
    "ravens": "baltimore ravens",
    "bills": "buffalo bills",
    "bears": "chicago bears",
    "bengals": "cincinnati bengals",
    "browns": "cleveland browns",
    "cowboys": "dallas cowboys",
    "broncos": "denver broncos",
    "lions": "detroit lions",
    "packers": "green bay packers",
    "gb packers": "green bay packers",
    "texans": "houston texans",
    "colts": "indianapolis colts",
    "jaguars": "jacksonville jaguars",
    "jags": "jacksonville jaguars",
    "chiefs": "kansas city chiefs",
    "kc chiefs": "kansas city chiefs",
    "raiders": "las vegas raiders",
    "lv raiders": "las vegas raiders",
    "chargers": "los angeles chargers",
    "la chargers": "los angeles chargers",
    "rams": "los angeles rams",
    "la rams": "los angeles rams",
    "dolphins": "miami dolphins",
    "vikings": "minnesota vikings",
    "patriots": "new england patriots",
    "ne patriots": "new england patriots",
    "pats": "new england patriots",
    "saints": "new orleans saints",
    "no saints": "new orleans saints",
    "ny giants": "new york giants",
    "ny jets": "new york jets",
    "eagles": "philadelphia eagles",
    "steelers": "pittsburgh steelers",
    "49ers": "san francisco 49ers",
    "niners": "san francisco 49ers",
    "sf 49ers": "san francisco 49ers",
    "seahawks": "seattle seahawks",
    "buccaneers": "tampa bay buccaneers",
    "bucs": "tampa bay buccaneers",
    "tb buccaneers": "tampa bay buccaneers",
    "titans": "tennessee titans",
    "commanders": "washington commanders",
    # NHL
    "ducks": "anaheim ducks",
    "bruins": "boston bruins",
    "sabres": "buffalo sabres",
    "flames": "calgary flames",
    "hurricanes": "carolina hurricanes",
    "canes": "carolina hurricanes",
    "blackhawks": "chicago blackhawks",
    "avalanche": "colorado avalanche",
    "avs": "colorado avalanche",
    "blue jackets": "columbus blue jackets",
    "stars": "dallas stars",
    "red wings": "detroit red wings",
    "oilers": "edmonton oilers",
    "la kings": "los angeles kings",
    "wild": "minnesota wild",
    "canadiens": "montreal canadiens",
    "habs": "montreal canadiens",
    "predators": "nashville predators",
    "preds": "nashville predators",
    "devils": "new jersey devils",
    "nj devils": "new jersey devils",
    "islanders": "new york islanders",
    "isles": "new york islanders",
    "ny islanders": "new york islanders",
    "ny rangers": "new york rangers",
    "senators": "ottawa senators",
    "sens": "ottawa senators",
    "flyers": "philadelphia flyers",
    "penguins": "pittsburgh penguins",
    "pens": "pittsburgh penguins",
    "sharks": "san jose sharks",
    "sj sharks": "san jose sharks",
    "kraken": "seattle kraken",
    "blues": "st louis blues",
    "saint louis blues": "st louis blues",
    "lightning": "tampa bay lightning",
    "bolts": "tampa bay lightning",
    "tb lightning": "tampa bay lightning",
    "maple leafs": "toronto maple leafs",
    "leafs": "toronto maple leafs",
    "mammoth": "utah mammoth",
    "utah hockey club": "utah mammoth",
    "utah hc": "utah mammoth",
    "canucks": "vancouver canucks",
    "golden knights": "vegas golden knights",
    "las vegas golden knights": "vegas golden knights",
    "capitals": "washington capitals",
    "caps": "washington capitals",
    # MLB
    "yankees": "new york yankees",
    "dodgers": "los angeles dodgers",
    "red sox": "boston red sox",
    "cubs": "chicago cubs",
}


def normalize(name):
    text = unicodedata.normalize("NFD", str(name or ""))
    text = "".join(char for char in text if not unicodedata.combining(char))
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", text.lower())).strip()


def slugify(name):
    return normalize(name).replace(" ", "-")


def pick_espn_logo(logos):
    if not logos:
        return None

    def score(entry):
        rel = set(entry.get("rel") or [])
        return ("dark" in rel, -("full" in rel or "default" in rel))

    return sorted(logos, key=score)[0].get("href")


def make_circle_badge(master_bytes: bytes, size: int = BADGE_SIZE) -> Image.Image:
    """Render a transparent-master logo onto a white anti-aliased circular disc."""
    logo = Image.open(io.BytesIO(master_bytes)).convert("RGBA")
    bbox = logo.getchannel("A").getbbox()
    if bbox:
        logo = logo.crop(bbox)

    supersample = size * 4
    mask = Image.new("L", (supersample, supersample), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, supersample - 1, supersample - 1), fill=255)
    mask = mask.resize((size, size), Image.Resampling.LANCZOS)

    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    white = Image.new("RGBA", (size, size), (255, 255, 255, 255))
    disc = Image.composite(white, canvas, mask)

    diam = size * (1 - 2 * CIRCLE_PAD)
    w, h = logo.size
    diag = math.hypot(w, h)
    ratio = diam / diag
    scaled = logo.resize(
        (max(1, round(w * ratio)), max(1, round(h * ratio))),
        Image.Resampling.LANCZOS,
    )
    disc.alpha_composite(scaled, ((size - scaled.width) // 2, (size - scaled.height) // 2))
    return disc


def build_nhl_logos() -> dict[str, str]:
    """Fetch ESPN NHL team logos and write 128x128 white-disc PNG badges locally."""
    req = urllib.request.Request(ESPN_NHL_TEAMS_URL, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=60) as response:
        payload = json.loads(response.read())

    NHL_BADGE_DIR.mkdir(parents=True, exist_ok=True)
    nhl_by_name: dict[str, str] = {}
    for entry in payload["sports"][0]["leagues"][0]["teams"]:
        team = entry["team"]
        display_name = team["displayName"]
        logo_url = pick_espn_logo(team.get("logos"))
        if not logo_url:
            raise SystemExit(f"NHL team missing logo URL: {display_name}")

        img_req = urllib.request.Request(logo_url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(img_req, timeout=60) as img_response:
            badge = make_circle_badge(img_response.read(), BADGE_SIZE)

        slug = slugify(display_name)
        out_path = NHL_BADGE_DIR / f"{slug}.png"
        badge.save(out_path, format="PNG", optimize=True)
        nhl_by_name[normalize(display_name)] = f"{NHL_BADGE_WEB_PREFIX}{slug}.png"

    assert len(nhl_by_name) >= 32, f"expected at least 32 NHL teams, got {len(nhl_by_name)}"
    return nhl_by_name


def main():
    with urllib.request.urlopen(MANIFEST_URL, timeout=60) as response:
        manifest = json.loads(response.read())
    by_name = {}
    for team in manifest["teams"]:
        badge = next(path for path in team["files"] if "small_circle_badge" in path)
        by_name[normalize(team["team"])] = BASE_URL + urllib.parse.quote(badge)
    nhl_logos = build_nhl_logos()
    nhl_collisions = sorted(set(nhl_logos) & set(by_name))
    if nhl_collisions:
        raise SystemExit(f"NHL keys collide with manifest teams: {nhl_collisions}")
    by_name.update(nhl_logos)
    missing = sorted(set(ALIASES.values()) - set(by_name))
    if missing:
        raise SystemExit(f"alias targets missing from manifest: {missing}")
    collisions = {}
    for alias, target in ALIASES.items():
        if alias in by_name and by_name[alias] != by_name[target]:
            collisions.setdefault(alias, []).append(target)
    if collisions:
        raise SystemExit(f"alias keys collide with real teams: {collisions}")
    mapping = dict(by_name)
    for alias, target in ALIASES.items():
        mapping.setdefault(alias, by_name[target])
    OUTPUT_PATH.write_text(json.dumps(mapping, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(f"Wrote {len(mapping)} logo keys ({len(nhl_logos)} NHL badges) to {OUTPUT_PATH.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
