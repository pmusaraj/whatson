#!/usr/bin/env python3
"""Build browser-friendly JSON from XMLTV guide snapshots and premium sports feeds."""

from __future__ import annotations

import difflib
import json
import re
import sys
import unicodedata
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import NamedTuple
from xml.etree import ElementTree as ET

try:
    from xmltv_utils import is_short_programme
except ModuleNotFoundError:
    from scripts.xmltv_utils import is_short_programme

ROOT = Path(__file__).resolve().parents[1]
NORMALIZED_DIR = ROOT / "data" / "normalized"
SOCCER_SCHEDULE_PATH = NORMALIZED_DIR / "soccer-schedule.json"
WEB_DATA_DIR = ROOT / "web" / "data"

COUNTRY_NAMES = {
    "FR": "France",
    "ES": "Spain",
    "CA": "Canada",
    "US": "United States",
    "UK": "United Kingdom",
    "IT": "Italy",
    "DE": "Germany",
    "TR": "Turkiye",
    "PT": "Portugal",
    "MX": "Mexico",
    "BR": "Brazil",
}

IPTV_CHANNELS_API = "https://iptv-org.github.io/api/channels.json"
PROGRAM_WINDOW_START_OFFSET_HOURS = 4
PROGRAM_LOOKAHEAD_HOURS = 72
PROGRAM_WINDOW_HOURS = PROGRAM_WINDOW_START_OFFSET_HOURS + PROGRAM_LOOKAHEAD_HOURS

PREMIUM_SPORTS_TERMS = re.compile(
    r"(canal\+|canal plus|canal\+ live|canal plus live|bein|bein (?:sports )?max|"
    r"dazn|dazn ppv|rmc sport|eurosport|multisports|infosport|"
    r"ligue 1\+|ligue 1 plus|lequipe|l[' ]?equipe|equidia|sport en france|"
    r"movistar|laliga|liga de campeones|champions|vamos|deportes|golf|"
    r"tsn|sportsnet|rds|tva sports|cbs sports|espn|espn\+|espn plus|fox sports|fs1|fs2|"
    r"nbc sports|nfl network|mlb network|nba tv|tennis channel|mls season pass|apple tv mls|"
    r"sky sports|sky sports\+|sky sports plus|sky sports box office|tnt sports|tnt sports box office|"
    r"premier sports|racing tv|\bmutv\b|\blfctv\b|eleven sports|viaplay|fubo|supersport|super sport|fanatiz|"
    r"paramount\+|peacock|stan sport|optus sport|"
    r"box office|\bppv\b|\bufc\b|fight pass|\bwwe\b|"
    r"sky sport|rai sport|sportitalia|sport tv|"
    r"sporttv|s sport|trt spor|sportdigital|benfica tv|sporting tv|tudn|"
    r"claro sports|sporTV|premiere clubes|combate|band sports)",
    re.I,
)

PREMIUM_SPORTS_ID_TERMS = re.compile(
    r"(CanalPlus|CanalPlusLive|beIN|beINMax|beINSportsMax|DAZN|RMCSport|Eurosport|MultiSports|InfosportPlus|"
    r"Ligue1Plus|LEquipe|Equidia|SportenFrance|"
    r"Movistar|LaLiga|LigadeCampeones|Vamos|Deportes|Golf|TSN|Sportsnet|RDS|TVASports|CBSSports|"
    r"ESPN|ESPNPlus|FoxSports|NBCSports|NFLNetwork|MLBNetwork|NBATV|TennisChannel|MLSSeasonPass|AppleTVMLS|"
    r"SkySports|SkySportsPlus|TNTSports|BoxOffice|PPV|UFC|FightPass|ElevenSports|Viaplay|Fubo|SuperSport|"
    r"PremierSports|PremierSportsRugby|RacingTV|MUTV|LFCTV|SkySport|RaiSport|Sportitalia|SportTV|SSport|TRTSpor|Sportdigital|BenficaTV|SportingTV|"
    r"TUDN|ClaroSports|SporTV|PremiereClubes|Combate|BandSports)",
    re.I,
)

_NON_SPORTS_CHANNEL_RE = re.compile(
    r"(?:canal\s*(?:\+|plus)?\s*(?:box\s*office|docs|kids|grand\s*[eé]cran|cin[eé]mas?|series|s[eé]ries|family)|"
    r"canalplus(?:boxoffice|docs|kids|grandecran|cinemas?|series|family))",
    re.I,
)

REPLAY_OR_SHOULDER_RE = re.compile(
    r"\b(replay|reprise|replica|repetici[oó]n|rediffusion|high?lights?|hlts|res[uú]men(?:es)?|resumos?|magazine|news|noticias|"
    r"classic|archive|studio|preview|postgame|pregame|interview|tekrar|compact|rewind|"
    r"greatest(?:\s+games)?|retro|reload|best of|"
    r"pel[ií]cula|documentary|documentaire|documental|onboards|the big interview|films presents|voyages)\b",
    re.I,
)

_TITLE_REPLAY_OR_SHOULDER_RE = re.compile(
    r"(?:\b(?:d[eé]brief|avant[- ]match|apr[eè]s[- ]match|apr[eè]s[- ]course|la grille|le podium|a venir|[àa] venir|termin[eé]|"
    r"pas de diffusion|cha[îi]ne [eé]v[eé]nementielle|le plus grand des spectacles|"
    r"format\s+(?:ufc|boxe|one)|soccer saturday|match of (?:the|ze) day|match day review|"
    r"canal football club|canal rugby club|nba extra|nfl extra|salon vip|snl nfl|"
    r"le club|gameday morning|sunday supplement|pre[- ]?match|previa|pr[oó]ximo partido|reaction|catch[- ]?up|"
    r"match centre|breakdown|notebook|on the fly|the franchise|fin des programmes|"
    r"entre deux courses|avant-course|vorbericht|die analyse|sky90|glanzparade|box2box|build[- ]?up|"
    r"tnt sports original|fractionn[eé]|int[eé]rieur sport|la casa del f[uú]tbol\s+post|el post de dazn)\b|"
    r"^\s*(?:a venir|à venir|terminé|termine|post)\s*[:\-]|"
    r"^\s*(?:the match|(?:\.\.\s*)?programmes coming soon)\s*$|:\s*the match\s*$)",
    re.I,
)

HISTORICAL_YEAR_RE = re.compile(r"(?:(?<!\w)'(?:[5-9]\d|[01]\d)\b|\b(?:19[5-9]\d|20(?:0\d|1\d|2[0-4]))\b)")

GENERIC_SPORTS_TITLE_RE = re.compile(
    r"^(?:live[: -]*)?(?:"
    r"(?:football|basket-?ball|football am[eé]ricain|rugby|tennis|hockey|handball|boxe|mma)\s*:\s*"
    r"(?:premier league|bundesliga(?: 2)?|ligue 1(?: mcdonald'?s)?|ligue 2|la ?liga|serie a|"
    r"champions league|efl championship|s[uü]per lig|nfl|nba|nhl|ncaa|top 14|arkema premi[eè]re ligue)|"
    r"la ?liga|premier league|serie a|ligue 1|bundesliga|nba|nhl|nfl|mlb(?: baseball)?|"
    r"sports?|football|soccer|tennis|golf|rugby"
    r")$",
    re.I,
)

LIVE_SIGNAL_RE = re.compile(
    r"(?:^live\b|\blive\b|\b(?:en direct|en directo|en vivo|ao vivo|em direto|directo|direto|"
    r"diretta|canl[ıi]|rennen|qualifying|sprint race|grand prix)\b)",
    re.I,
)

PPV_SIGNAL_RE = re.compile(
    r"(?:\bppv\b|pay[- ]?per[- ]?view|box office|\bufc\s*\d+\b|ufc.*fight night|"
    r"fight pass|dazn ppv|main card|championship boxing|wrestlemania|royal rumble|summerslam)",
    re.I,
)

DOCUMENTARY_OR_SERIES_CATEGORY_RE = re.compile(
    r"documentary|documentaire|documental|dokument|series|s[eé]rie|drama",
    re.I,
)

WRAPPER_PREFIX_RE = re.compile(
    r"^(?:"
    r"live\s+(?:pl|efl|spfl|nfl|nba|nhl|laliga|top\s*14|snf|mnf|fnf|super\s*sunday|scottish\s*premiership|bundesliga|bl|2\.\s*bl|serie a|ligue 1|argentine\s+primera)\s*(?:[:\-–—|]+\s*|\s+)|"
    r"live\s+[a-z0-9+.-]{2,12}\s*:\s*|"
    r"(?:(?:1st|2nd|3rd|4th|5th)\s+(?:test|t20|odi)(?:,\s*day\s*\d+)?|ufc\s+fight\s+night|scottish\s+premiership\s+football)\s*[:\-–—|]+\s*|"
    r"(?:live|en direct|en directo|en vivo|ao vivo|em direto|directo|direto|diretta|canl[ıi]|"
    r"football|pl\s+match|premier league(?:\s*2)?|pl|efl(?:\s+cup)?|fa\s+cup|spfl|snf|mnf|fnf|"
    r"la\s*liga(?:\s*(?:ea\s+sports|hypermotion))?|serie a|ligue\s+[12](?:\s+mcdonald'?s)?|"
    r"(?:2\.\s*)?(?:bundesliga|bl)|eredivisie|(?:uefa\s+)?(?:champions|europa|conference)\s+league(?:\s+football)?|"
    r"brasileiro\s+serie\s+a|argentine\s+primera|liga\s+profesional\s+de\s+f[uú]tbol|"
    r"league\s+phase|quarter[- ]?finals?|semi[- ]?finals?|round\s+of\s+\d+|\d+e\s+journ[eé]e|matchday\s+\d+|"
    r"t\d+(?:\s*,\s*e\d+)?|"
    r"mls|nba|nhl|nfl|mlb|ufc|tennis|golf|rugby|top\s*14|boxing|f1|formula 1)"
    r"(?:\s+\d{2,4}(?:\s*[/-]\s*\d{2,4})?)?"
    r"\s*[:\-–—|]+\s*"
    r")",
    re.I,
)

WRAPPER_SUFFIX_RE = re.compile(
    r"\s*(?:\((?:live|direto|ao\s+vivo|en\s+vivo|en\s+direct|en\s+directo|diretta|replay)\)|"
    r"[:—–\-|]\s*(?:premier league|la\s*liga(?:\s*(?:ea\s+sports|hypermotion))?|serie a|ligue\s+[12]|"
    r"(?:2\.\s*)?bundesliga|eredivisie|(?:uefa\s+)?(?:champions|europa|conference)\s+league|"
    r"women'?s\s+european\s+qualifier|"
    r"mls|nba|nhl|nfl|mlb|live|direto)(?:\s+\d{2,4}(?:\s*[/-]\s*\d{2,4})?)?|"
    r"(?:,\s*match\s+of\s+the\s+week)?,\s*\d+\.\s*spieltag|"
    r"en\s+vivo)$",
    re.I,
)

MATCHUP_SEP_RE = re.compile(r"\s+(?:vs\.?|v\.?|x|@|/|\bat\b)\s+", re.I)

_HYPHEN_MATCHUP_SPORTS = frozenset({"Football", "Basketball", "Hockey", "American Football", "Baseball", "Rugby", "Handball"})
_EPISODE_PREFIX_RE = re.compile(r"\bT\d+(?:\s*,\s*E\d+)?\s*:")
_SEASON_RANGE_RE = re.compile(r"\b20\d{2}\s*[-/]\s*\d{2,4}\b")
_HYPHEN_NON_TEAM_RE = re.compile(
    r"\b(?:live|direto|en vivo|replay|reprise|highlights?|hlts|resumen(?:es)?|resumos?|show|stories|review|rewind|"
    r"special|programme|programa|episode|ep\s*\d+|round|matchday|spieltag|journee|jornada|part\s*\d+|"
    r"preview|previa|post|analyse|analysis|countdown|vorbericht|final|semifinal|quarterfinal|free|short|"
    r"qualifying|practice|race|rennen|training|kompakt|film|years|into|premier league|la liga|laliga|"
    r"serie a|ligue [12]|bundesliga|champions league|europa league|conference league|"
    r"football|soccer|basketball|hockey|tennis|rugby|golf|boxing|ufc|nfl|nba|nhl|mlb|mls|"
    r"sports?|deportes|futebol|futbol|melhor|legacy|derby|remix|social|build|match|partido|trending|semana|sky90|fu[ßs]{1,2}balldebatte|debatte)\b",
    re.I,
)

TRAILING_DATE_OR_YEAR_RE = re.compile(
    r"\s*(?:\(\s*\d{1,2}[./-]\d{1,2}(?:[./-]\d{2,4})?\s*\)|\b\d{1,2}\.\d{1,2}(?:\.\d{2,4})?\b|\b(?:19|20)\d{2}\b)\s*$"
)

_TEAM_ALIASES = {
    "man utd": "manchester united",
    "man united": "manchester united",
    "man city": "manchester city",
    "spurs": "tottenham hotspur",
    "tottenham": "tottenham hotspur",
    "nott m forest": "nottingham forest",
    "nottm forest": "nottingham forest",
    "n forest": "nottingham forest",
    "brighton and hove albion": "brighton",
    "brighton hove albion": "brighton",
    "newcastle": "newcastle united",
    "wolves": "wolverhampton wanderers",
    "west ham": "west ham united",
    "leeds": "leeds united",
    "ipswich": "ipswich town",
    "cardiff": "cardiff city",
    "swansea": "swansea city",
    "hearts": "heart of midlothian",
    "paris sg": "paris saint germain",
    "psg": "paris saint germain",
    "marseille": "olympique de marseille",
    "om": "olympique de marseille",
    "lyon": "olympique lyonnais",
    "ol": "olympique lyonnais",
    "losc": "lille",
    "lille osc": "lille",
    "aj auxerre": "auxerre",
    "toulouse fc": "toulouse",
    "stade rennais fc": "rennes",
    "stade rennais": "rennes",
    "as monaco": "monaco",
    "hambourg": "hamburger sv",
    "hsv": "hamburger sv",
    "fribourg": "freiburg",
    "sc freiburg": "freiburg",
    "eintracht francfort": "eintracht frankfurt",
    "rb leipzig": "leipzig",
    "werder breme": "werder bremen",
    "monchengladbach": "borussia monchengladbach",
    "fc bayern munchen": "bayern munich",
    "bayern munchen": "bayern munich",
    "fc bayern monaco": "bayern munich",
    "bayern monaco": "bayern munich",
    "eintracht francoforte": "eintracht frankfurt",
    "atletico de madrid": "atletico madrid",
    "fc barcelona": "barcelona",
    "sevilla fc": "sevilla",
    "valencia cf": "valencia",
    "ca osasuna": "osasuna",
    "rcd espanyol": "espanyol",
    "rc celta": "celta vigo",
    "rc celta de vigo": "celta vigo",
    "real racing club": "racing santander",
    "r racing club": "racing santander",
    "malaga cf": "malaga",
    "levante ud": "levante",
    "deportivo alaves": "alaves",
    "villarreal cf": "villarreal",
    "getafe cf": "getafe",
    "rayo vallecan": "rayo vallecano",
    "betis": "real betis",
    "fc liverpool": "liverpool",
    "fc chelsea": "chelsea",
    "fc arsenal": "arsenal",
    "fc fulham": "fulham",
    "fc brentford": "brentford",
    "asm clermont": "clermont",
    "clermont auvergne": "clermont",
    "sevilha": "sevilla",
    "sporting club portugal": "sporting cp",
    "sporting portugal": "sporting cp",
    "benfica lisbonne": "benfica",
    "sl benfica": "benfica",
    "slb": "benfica",
    "sporting braga": "braga",
    "sc braga": "braga",
    "estugarda": "stuttgart",
    "b munique": "bayern munich",
    "bayern munique": "bayern munich",
    "bayern de munique": "bayern munich",
    "bayern de munich": "bayern munich",
    "napoles": "napoli",
    "at madrid": "atletico madrid",
    "b dortmund": "borussia dortmund",
    "e frankfurt": "eintracht frankfurt",
    "hamburgo sv": "hamburger sv",
    "hamburg sv": "hamburger sv",
    "celta de vigo ii": "celta fortuna",
    "rc celta fortuna": "celta fortuna",
    "m boro": "middlesbrough",
    "preston ne": "preston north end",
    "slavia praga": "slavia praha",
    "internazionale": "inter milan",
    "inter": "inter milan",
    "milan": "ac milan",
    "roma": "as roma",
    "coventry": "coventry city",
    "sheff wed": "sheffield wednesday",
    "sheff weds": "sheffield wednesday",
    "sheffield wed": "sheffield wednesday",
    "sheff utd": "sheffield united",
    "oxford utd": "oxford united",
    "west brom": "west bromwich albion",
    "wba": "west bromwich albion",
    "qpr": "queens park rangers",
}

_US_PRO_NICKNAME_ALIASES = {
    "falcons": "atlanta falcons",
    "vikings": "minnesota vikings",
    "seahawks": "seattle seahawks",
    "49ers": "san francisco 49ers",
    "magic": "orlando magic",
    "wizards": "washington wizards",
    "giants": "new york giants",
    "colts": "indianapolis colts",
    "patriots": "new england patriots",
    "chargers": "los angeles chargers",
}

SPORT_KEYWORDS = {
    "sport", "sports", "deportes", "football", "soccer", "american football", "hockey", "ice hockey",
    "basketball", "baseball", "tennis", "golf", "rugby", "cricket", "cycling", "boxing", "mma",
    "motorsport", "motorsports", "darts", "snooker", "handball", "winter sports", "horse racing", "watersports",
}

_STATIC_CANONICAL_NETWORK_RULES: tuple[tuple[str, str, str], ...] = (
    # US
    ("US", "espn_plus_us", r"espn\s*(?:\+|plus)"),
    ("US", "espn_deportes_us", r"espn\s*deportes"),
    ("US", "espnews_us", r"espnews|espn\s*news"),
    ("US", "espnu_us", r"espn\s*u\b"),
    ("US", "espn2_us", r"espn\s*2\b"),
    ("US", "espn_us", r"^espn(?:\s*1)?$"),
    ("US", "fs1_us", r"(?:fox\s*sports\s*1|fs\s*1)\b"),
    ("US", "fs2_us", r"(?:fox\s*sports\s*2|fs\s*2)\b"),
    ("US", "cbs_sports_us", r"cbs\s*sports(?:\s*network)?|cbssn"),
    ("US", "cbs_us", r"^cbs$"),
    ("US", "abc_us", r"^abc$"),
    ("US", "nbc_us", r"^nbc$"),
    ("US", "fox_us", r"^fox$"),
    ("US", "tnt_us", r"^tnt$"),
    ("US", "tbs_us", r"^tbs$"),
    ("US", "trutv_us", r"^trutv$"),
    ("US", "mls_season_pass_us", r"mls\s*season\s*pass|apple\s*tv\s*mls"),
    ("US", "nfl_redzone_us", r"nfl\s*redzone|redzone"),
    ("US", "nfl_network_us", r"nfl\s*network"),
    ("US", "nba_tv_us", r"nba\s*tv"),
    ("US", "nhl_network_us", r"nhl\s*network"),
    ("US", "mlb_network_us", r"mlb\s*network"),
    ("US", "golf_channel_us", r"golf\s*channel"),
    ("US", "tennis_channel_us", r"(?:the\s+)?tennis\s*channel"),
    ("US", "usa_network_us", r"usa\s*network"),
    ("US", "peacock_us", r"^peacock$"),
    # UK
    ("UK", "sky_sports_box_office_uk", r"sky\s*sports?\s*box\s*office"),
    ("UK", "tnt_sports_box_office_2_uk", r"(?:tnt|bt)\s*sports?\s*box\s*office\s*2\b"),
    ("UK", "tnt_sports_box_office_uk", r"(?:tnt|bt)\s*sports?\s*box\s*office"),
    ("UK", "sky_sports_main_event_uk", r"sky\s*(?:sports?|sp)\s*main\s*event"),
    ("UK", "sky_sports_premier_league_uk", r"sky\s*(?:sports?|sp)\s*(?:premier\s*league|pl)"),
    ("UK", "sky_sports_football_uk", r"sky\s*(?:sports?|sp)\s*football"),
    ("UK", "sky_sports_f1_uk", r"sky\s*(?:sports?|sp)\s*f\s*1"),
    ("UK", "sky_sports_arena_uk", r"sky\s*(?:sports?|sp)\s*arena"),
    ("UK", "sky_sports_action_uk", r"sky\s*(?:sports?|sp)\s*action"),
    ("UK", "sky_sports_cricket_uk", r"sky\s*(?:sports?|sp)\s*cricket"),
    ("UK", "sky_sports_golf_uk", r"sky\s*(?:sports?|sp)\s*golf"),
    ("UK", "sky_sports_nfl_uk", r"sky\s*(?:sports?|sp)\s*nfl"),
    ("UK", "sky_sports_tennis_uk", r"sky\s*(?:sports?|sp)\s*tennis"),
    ("UK", "sky_sports_mix_uk", r"sky\s*(?:sports?|sp)\s*mix\b"),
    ("UK", "sky_sports_racing_uk", r"sky\s*(?:sports?|sp)\s*racing\b"),
    ("UK", "sky_sports_news_uk", r"sky\s*(?:sports?|sp)\s*news"),
    ("UK", "sky_sports_plus_uk", r"sky\s*(?:sports?|sp)\s*(?:\+|plus)"),
    ("UK", "tnt_sports_ultimate_uk", r"(?:tnt|bt)\s*sports?\s*ultimate\b"),
    ("UK", "tnt_sports_1_uk", r"(?:tnt|bt)\s*sports?\s*1\b"),
    ("UK", "tnt_sports_2_uk", r"(?:tnt|bt)\s*sports?\s*2\b"),
    ("UK", "tnt_sports_3_uk", r"(?:tnt|bt)\s*sports?\s*3\b"),
    ("UK", "tnt_sports_4_uk", r"(?:tnt|bt)\s*sports?\s*4\b"),
    ("UK", "premier_sports_rugby_uk", r"premier\s*sports?\s*rugby\b"),
    ("UK", "premier_sports_2_uk", r"premier\s*sports?\s*2\b"),
    ("UK", "premier_sports_1_uk", r"premier\s*sports?(?:\s*1)?\b"),
    ("UK", "racing_tv_uk", r"\bracing\s*tv\b"),
    ("UK", "mutv_uk", r"\bmutv\b"),
    ("UK", "lfctv_uk", r"\blfctv\b|liverpool\s*fc\s*tv"),
    ("UK", "bbc_one_uk", r"^bbc\s*(?:1|one)$"),
    ("UK", "bbc_two_uk", r"^bbc\s*(?:2|two)$"),
    ("UK", "bbc_three_uk", r"^bbc\s*(?:3|three)$"),
    ("UK", "channel_4_uk", r"^channel\s*4$"),
    ("UK", "itv_4_uk", r"^itv\s*4$"),
    ("UK", "itv_1_uk", r"^itv(?:\s*1)?$"),
    # CA
    ("CA", "tsn_1_ca", r"\btsn\s*1\b"),
    ("CA", "tsn_2_ca", r"\btsn\s*2\b"),
    ("CA", "tsn_3_ca", r"\btsn\s*3\b"),
    ("CA", "tsn_4_ca", r"\btsn\s*4\b"),
    ("CA", "tsn_5_ca", r"\btsn\s*5\b"),
    ("CA", "sportsnet_east_ca", r"sports\s*net\s*east"),
    ("CA", "sportsnet_west_ca", r"sports\s*net\s*west"),
    ("CA", "sportsnet_pacific_ca", r"sports\s*net\s*pacific"),
    ("CA", "sportsnet_one_ca", r"sports\s*net\s*(?:one|1)\b"),
    ("CA", "sportsnet_360_ca", r"sports\s*net\s*360"),
    ("CA", "sportsnet_world_ca", r"sports\s*net\s*world"),
    ("CA", "sportsnet_ontario_ca", r"sports\s*net(?:\s*ontario)?$"),
    ("CA", "rds_2_ca", r"\brds\s*2\b"),
    ("CA", "rds_info_ca", r"\brds\s*info\b"),
    ("CA", "rds_ca", r"\brds(?:\s+reseau\s+des\s+sports)?$"),
    ("CA", "tva_sports_2_ca", r"tva\s*sports\s*2\b"),
    ("CA", "tva_sports_ca", r"tva\s*sports(?:\s*1)?\b"),
    ("CA", "fubo_ca", r"^fubo(?:\s*sports)?$"),
    ("CA", "cbc_ca", r"^cbc(?:\s*tv)?$"),
    # FR
    ("FR", "canal_plus_premier_league_fr", r"canal\s*(?:\+|plus)\s*premier\s*league"),
    ("FR", "canal_plus_sport_360_fr", r"canal\s*(?:\+|plus)?\s*sport\s*360"),
    ("FR", "canal_plus_sport_fr", r"canal\s*(?:\+|plus)?\s*sport\b"),
    ("FR", "canal_plus_foot_fr", r"canal\s*(?:\+|plus)?\s*foot\b"),
    ("FR", "canal_plus_live_19_fr", r"canal\s*(?:\+|plus)?\s*live\s*19\b"),
    ("FR", "canal_plus_live_18_fr", r"canal\s*(?:\+|plus)?\s*live\s*18\b"),
    ("FR", "canal_plus_live_17_fr", r"canal\s*(?:\+|plus)?\s*live\s*17\b"),
    ("FR", "canal_plus_live_16_fr", r"canal\s*(?:\+|plus)?\s*live\s*16\b"),
    ("FR", "canal_plus_live_15_fr", r"canal\s*(?:\+|plus)?\s*live\s*15\b"),
    ("FR", "canal_plus_live_14_fr", r"canal\s*(?:\+|plus)?\s*live\s*14\b"),
    ("FR", "canal_plus_live_13_fr", r"canal\s*(?:\+|plus)?\s*live\s*13\b"),
    ("FR", "canal_plus_live_12_fr", r"canal\s*(?:\+|plus)?\s*live\s*12\b"),
    ("FR", "canal_plus_live_11_fr", r"canal\s*(?:\+|plus)?\s*live\s*11\b"),
    ("FR", "canal_plus_live_10_fr", r"canal\s*(?:\+|plus)?\s*live\s*10\b"),
    ("FR", "canal_plus_live_9_fr", r"canal\s*(?:\+|plus)?\s*live\s*9\b"),
    ("FR", "canal_plus_live_8_fr", r"canal\s*(?:\+|plus)?\s*live\s*8\b"),
    ("FR", "canal_plus_live_7_fr", r"canal\s*(?:\+|plus)?\s*live\s*7\b"),
    ("FR", "canal_plus_live_6_fr", r"canal\s*(?:\+|plus)?\s*live\s*6\b"),
    ("FR", "canal_plus_live_5_fr", r"canal\s*(?:\+|plus)?\s*live\s*5\b"),
    ("FR", "canal_plus_live_4_fr", r"canal\s*(?:\+|plus)?\s*live\s*4\b"),
    ("FR", "canal_plus_live_3_fr", r"canal\s*(?:\+|plus)?\s*live\s*3\b"),
    ("FR", "canal_plus_live_2_fr", r"canal\s*(?:\+|plus)?\s*live\s*2\b"),
    ("FR", "canal_plus_live_1_fr", r"canal\s*(?:\+|plus)?\s*live\s*1\b"),
    ("FR", "canal_plus_fr", r"^canal\s*(?:\+|plus)?$"),
    ("FR", "ligue_1_plus_10_fr", r"ligue\s*1\s*(?:\+|plus)\s*10\b"),
    ("FR", "ligue_1_plus_9_fr", r"ligue\s*1\s*(?:\+|plus)\s*9\b"),
    ("FR", "ligue_1_plus_8_fr", r"ligue\s*1\s*(?:\+|plus)\s*8\b"),
    ("FR", "ligue_1_plus_7_fr", r"ligue\s*1\s*(?:\+|plus)\s*7\b"),
    ("FR", "ligue_1_plus_6_fr", r"ligue\s*1\s*(?:\+|plus)\s*6\b"),
    ("FR", "ligue_1_plus_5_fr", r"ligue\s*1\s*(?:\+|plus)\s*5\b"),
    ("FR", "ligue_1_plus_4_fr", r"ligue\s*1\s*(?:\+|plus)\s*4\b"),
    ("FR", "ligue_1_plus_3_fr", r"ligue\s*1\s*(?:\+|plus)\s*3\b"),
    ("FR", "ligue_1_plus_2_fr", r"ligue\s*1\s*(?:\+|plus)\s*2\b"),
    ("FR", "ligue_1_plus_1_fr", r"ligue\s*1\s*(?:\+|plus)(?:\s*1)?\b"),
    ("FR", "golf_plus_fr", r"golf\s*(?:\+|plus)\b"),
    ("FR", "infosport_plus_fr", r"infosport\s*(?:\+|plus)?\b"),
    ("FR", "sport_en_france_fr", r"sport\s*en\s*france\b"),
    ("FR", "equidia_fr", r"\bequidia\b"),
    ("FR", "bein_sports_max_10_fr", r"bein\s*sports?\s*max\s*10\b"),
    ("FR", "bein_sports_max_9_fr", r"bein\s*sports?\s*max\s*9\b"),
    ("FR", "bein_sports_max_8_fr", r"bein\s*sports?\s*max\s*8\b"),
    ("FR", "bein_sports_max_7_fr", r"bein\s*sports?\s*max\s*7\b"),
    ("FR", "bein_sports_max_6_fr", r"bein\s*sports?\s*max\s*6\b"),
    ("FR", "bein_sports_max_5_fr", r"bein\s*sports?\s*max\s*5\b"),
    ("FR", "bein_sports_max_4_fr", r"bein\s*sports?\s*max\s*4\b"),
    ("FR", "bein_sports_1_fr", r"bein\s*sports?\s*1\b"),
    ("FR", "bein_sports_2_fr", r"bein\s*sports?\s*2\b"),
    ("FR", "bein_sports_3_fr", r"bein\s*sports?\s*3\b"),
    ("FR", "rmc_sport_access_fr", r"rmc\s*sport\s*access"),
    ("FR", "rmc_sport_4_fr", r"rmc\s*sport\s*(?:live\s*)?4\b"),
    ("FR", "rmc_sport_3_fr", r"rmc\s*sport\s*(?:live\s*)?3\b"),
    ("FR", "rmc_sport_2_fr", r"rmc\s*sport\s*2\b"),
    ("FR", "rmc_sport_1_fr", r"rmc\s*sport\s*1\b"),
    ("FR", "lequipe_fr", r"l[' ]?equipe"),
    ("FR", "tf1_fr", r"^tf\s*1$"),
    ("FR", "france_2_fr", r"^france\s*2$"),
    ("FR", "france_3_fr", r"^france\s*3$"),
    ("FR", "france_4_fr", r"^france\s*4$"),
    ("FR", "m6_fr", r"^m\s*6$"),
    # ES
    ("ES", "movistar_laliga_3_es", r"(?:movistar|m(?:\+| plus)?)\s*laliga\s*3\b|laliga(?:\s*tv)?\s*3\s+por\s+movistar"),
    ("ES", "movistar_laliga_2_es", r"(?:movistar|m(?:\+| plus)?)\s*laliga\s*2\b|laliga(?:\s*tv)?\s*2\s+por\s+movistar"),
    ("ES", "movistar_laliga_es", r"(?:movistar|m(?:\+| plus)?)\s*laliga(?:\s*1)?\b|laliga(?:\s*tv)?(?:\s*1)?\s+por\s+movistar"),
    ("ES", "dazn_laliga_2_es", r"dazn\s*laliga\s*2\b"),
    ("ES", "dazn_laliga_es", r"dazn\s*laliga\b"),
    ("ES", "dazn_f1_es", r"dazn\s*(?:f\s*1|formula\s*1)"),
    ("ES", "movistar_campeones_3_es", r"(?:movistar|m(?:\+| plus)?)\s*liga\s*de\s*campeones\s*3\b|liga\s*de\s*campeones\s*3\s+por\s+movistar"),
    ("ES", "movistar_campeones_2_es", r"(?:movistar|m(?:\+| plus)?)\s*liga\s*de\s*campeones\s*2\b|liga\s*de\s*campeones\s*2\s+por\s+movistar"),
    ("ES", "movistar_campeones_es", r"(?:(?:movistar|m(?:\+| plus)?)\s*)?liga\s*de\s*campeones\b"),
    ("ES", "movistar_deportes_2_es", r"(?:movistar|m(?:\+| plus)?|canal\s*(?:\+|plus))\s*deportes\s*2\b|deportes\s*2\s+por\s+movistar"),
    ("ES", "movistar_deportes_es", r"(?:movistar|m(?:\+| plus)?|canal\s*(?:\+|plus))\s*deportes\b|deportes\s+por\s+movistar"),
    ("ES", "movistar_vamos_es", r"(?:movistar|canal)?\s*#?vamos\b"),
    ("ES", "laliga_hypermotion_es", r"laliga(?:\s*tv)?\s*hypermotion"),
    ("ES", "teledeporte_es", r"\bteledeporte\b|\btdp\b"),
    ("ES", "la_1_es", r"^(?:la\s*1|tve\s*1)$"),
    # PT
    ("PT", "sport_tv_plus_pt", r"sport\s*tv\s*(?:\+|plus)"),
    ("PT", "sport_tv_1_pt", r"(?:sport\s*tv|sptv)\s*1\b"),
    ("PT", "sport_tv_2_pt", r"(?:sport\s*tv|sptv)\s*2\b"),
    ("PT", "sport_tv_3_pt", r"(?:sport\s*tv|sptv)\s*3\b"),
    ("PT", "sport_tv_4_pt", r"(?:sport\s*tv|sptv)\s*4\b"),
    ("PT", "sport_tv_5_pt", r"(?:sport\s*tv|sptv)\s*5\b"),
    ("PT", "sport_tv_6_pt", r"(?:sport\s*tv|sptv)\s*6\b"),
    ("PT", "sport_tv_7_pt", r"(?:sport\s*tv|sptv)\s*7\b"),
    ("PT", "btv_pt", r"\bbtv\b|benfica\s*tv"),
    ("PT", "sporting_tv_pt", r"sporting\s*tv"),
    ("PT", "rtp_1_pt", r"^rtp\s*1$"),
    ("PT", "sic_pt", r"^sic$"),
    ("PT", "tvi_pt", r"^tvi$"),
    # DE
    ("DE", "sky_sport_bundesliga_2_de", r"sky(?:\s*sport)?\s*bundesliga\s*2\b"),
    ("DE", "sky_sport_bundesliga_1_de", r"sky(?:\s*sport)?\s*bundesliga(?:\s*1)?\b"),
    ("DE", "sky_sport_top_event_de", r"sky\s*sport\s*top\s*event"),
    ("DE", "sky_sport_premier_league_de", r"sky\s*sport\s*premier\s*league"),
    ("DE", "sky_sport_f1_de", r"sky\s*sport\s*f\s*1\b"),
    ("DE", "sky_sport_golf_de", r"sky\s*sport\s*golf\b"),
    ("DE", "sky_sport_news_de", r"sky\s*sport\s*news\b"),
    ("DE", "sky_sport_tennis_de", r"sky\s*sport\s*tennis\b"),
    ("DE", "sky_sport_1_de", r"sky\s*sport\s*1\b"),
    ("DE", "sky_sport_2_de", r"sky\s*sport\s*2\b"),
    ("DE", "sky_sport_3_de", r"sky\s*sport\s*3\b"),
    ("DE", "sky_sport_4_de", r"sky\s*sport\s*4\b"),
    ("DE", "sportdigital_fussball_de", r"sportdigital"),
    ("DE", "magentasport_de", r"magenta\s*sport"),
    ("DE", "rtl_de", r"^rtl$"),
    ("DE", "ard_de", r"^(?:ard|das\s*erste)$"),
    ("DE", "zdf_de", r"^zdf$"),
    ("DE", "sat1_de", r"^sat\s*1$"),
    ("DE", "prosieben_de", r"^prosieben$"),
    ("DE", "sport1_de", r"^sport\s*1$"),
)


class LocalGuide(NamedTuple):
    path: Path
    provider: str
    provider_key: str


class RemoteGuide(NamedTuple):
    url: str
    provider: str
    provider_key: str


GUIDES = {
    "FR": [LocalGuide(NORMALIZED_DIR / "guide-FR-tv.sfr.fr.xml", "Validated grabber", "validated")],
    "ES": [
        LocalGuide(NORMALIZED_DIR / "guide-ES-programacion-tv.elpais.com.xml", "Validated grabber", "validated"),
        LocalGuide(NORMALIZED_DIR / "guide-ES-orangetv.orange.es.xml", "Validated grabber", "validated"),
    ],
    "CA": [
        LocalGuide(NORMALIZED_DIR / "guide-CA-tvpassport.com.xml", "Validated grabber", "validated"),
        LocalGuide(NORMALIZED_DIR / "guide-CA-tvhebdo.com.xml", "Validated grabber", "validated"),
    ],
    "US": [
        LocalGuide(NORMALIZED_DIR / "guide-US-tvguide.com.xml", "TV Guide US guide", "tvguide-us"),
    ],
    "UK": [
        LocalGuide(NORMALIZED_DIR / "guide-UK-sky.com.xml", "Sky UK guide", "sky-uk"),
        LocalGuide(NORMALIZED_DIR / "guide-UK-virgintvgo.virginmedia.com.xml", "Virgin TV Go UK guide", "virgin-uk"),
    ],
    "IT": [
        LocalGuide(NORMALIZED_DIR / "guide-IT-guidatv.sky.it.xml", "Sky Italia guide", "sky-it"),
        LocalGuide(NORMALIZED_DIR / "guide-IT-superguidatv.it.xml", "Super Guida TV guide", "superguidatv-it"),
    ],
    "DE": [
        LocalGuide(NORMALIZED_DIR / "guide-DE-web.magentatv.de.xml", "MagentaTV Germany guide", "magenta-de"),
        LocalGuide(NORMALIZED_DIR / "guide-DE-sky.de.xml", "Sky Germany guide", "sky-de"),
    ],
    "TR": [
        LocalGuide(NORMALIZED_DIR / "guide-TR-tvplus.com.tr.xml", "TV+ Turkiye guide", "tvplus-tr"),
    ],
    "PT": [
        LocalGuide(NORMALIZED_DIR / "guide-PT-meo.pt.xml", "MEO Portugal guide", "meo-pt"),
        LocalGuide(NORMALIZED_DIR / "guide-PT-nostv.pt.xml", "NOS Portugal guide", "nos-pt"),
        LocalGuide(NORMALIZED_DIR / "guide-PT-vodafone.pt.xml", "Vodafone Portugal guide", "vodafone-pt"),
    ],
    "MX": [
        LocalGuide(NORMALIZED_DIR / "guide-MX-gatotv.com.xml", "GatoTV Mexico guide", "gatotv-mx"),
    ],
    "BR": [
        LocalGuide(NORMALIZED_DIR / "guide-BR-mi.tv_br.xml", "Mi.tv Brazil guide", "mitv-br"),
    ],
}

PREMIUM_SPORTS_GUIDES = {
    "FR": [
        LocalGuide(NORMALIZED_DIR / "guide-premium-FR-canalplus.com.xml", "Canal+ France sports guide", "premium-canalplus-fr"),
        LocalGuide(NORMALIZED_DIR / "guide-premium-FR-tv.sfr.fr.xml", "SFR guide", "premium-sfr"),
    ],
    "ES": [
        LocalGuide(NORMALIZED_DIR / "guide-premium-ES-orangetv.orange.es.xml", "Orange Spain guide", "premium-orange-es"),
        LocalGuide(NORMALIZED_DIR / "guide-premium-ES-programacion-tv.elpais.com.xml", "El País guide", "premium-elpais"),
        LocalGuide(NORMALIZED_DIR / "guide-premium-ES-gatotv.com.xml", "GatoTV Spain guide", "premium-gatotv-es"),
    ],
    "CA": [
        LocalGuide(NORMALIZED_DIR / "guide-premium-CA-tvpassport.com.xml", "TV Passport guide", "premium-tvpassport"),
        LocalGuide(NORMALIZED_DIR / "guide-premium-CA-tvhebdo.com.xml", "TV Hebdo guide", "premium-tvhebdo"),
    ],
    "US": [
        LocalGuide(NORMALIZED_DIR / "guide-premium-US-tvguide.com.xml", "TV Guide US sports guide", "premium-tvguide-us"),
        LocalGuide(NORMALIZED_DIR / "guide-premium-US-mls-apple.xml", "MLS Apple TV guide", "premium-mls-apple"),
    ],
    "UK": [
        LocalGuide(NORMALIZED_DIR / "guide-premium-UK-sky.com.xml", "Sky UK sports guide", "premium-sky-uk"),
        LocalGuide(NORMALIZED_DIR / "guide-premium-UK-virgintvgo.virginmedia.com.xml", "Virgin TV Go UK sports guide", "premium-virgin-uk"),
    ],
    "IT": [
        LocalGuide(NORMALIZED_DIR / "guide-premium-IT-guidatv.sky.it.xml", "Sky Italia sports guide", "premium-sky-it"),
        LocalGuide(NORMALIZED_DIR / "guide-premium-IT-superguidatv.it.xml", "Super Guida TV sports guide", "premium-superguidatv-it"),
    ],
    "DE": [
        LocalGuide(NORMALIZED_DIR / "guide-premium-DE-web.magentatv.de.xml", "MagentaTV Germany sports guide", "premium-magenta-de"),
    ],
    "TR": [
        LocalGuide(NORMALIZED_DIR / "guide-premium-TR-tvplus.com.tr.xml", "TV+ Turkiye sports guide", "premium-tvplus-tr"),
    ],
    "PT": [
        LocalGuide(NORMALIZED_DIR / "guide-premium-PT-meo.pt.xml", "MEO Portugal sports guide", "premium-meo-pt"),
        LocalGuide(NORMALIZED_DIR / "guide-premium-PT-nostv.pt.xml", "NOS Portugal sports guide", "premium-nos-pt"),
        LocalGuide(NORMALIZED_DIR / "guide-premium-PT-vodafone.pt.xml", "Vodafone Portugal sports guide", "premium-vodafone-pt"),
    ],
    "MX": [
        LocalGuide(NORMALIZED_DIR / "guide-premium-MX-gatotv.com.xml", "GatoTV Mexico sports guide", "premium-gatotv-mx"),
    ],
    "BR": [
        LocalGuide(NORMALIZED_DIR / "guide-premium-BR-mi.tv_br.xml", "Mi.tv Brazil sports guide", "premium-mitv-br"),
    ],
}


def fetch_bytes(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=60) as response:
        return response.read()


def fetch_json(url: str):
    with urllib.request.urlopen(url, timeout=60) as response:
        return json.load(response)


def premium_sports_channel_ids_by_country() -> dict[str, set[str]]:
    result = {country: set() for country in COUNTRY_NAMES}
    loaded_local = False

    for country in COUNTRY_NAMES:
        path = ROOT / "data" / "sources" / "iptv-org" / f"channels-{country}.json"
        if not path.exists():
            continue
        loaded_local = True
        for channel in json.loads(path.read_text(encoding="utf-8")):
            if "sports" in (channel.get("categories") or []) and is_premium_sports_channel(
                channel.get("id", ""), channel.get("name", ""), set()
            ):
                result[country].add(channel.get("id"))

    if loaded_local:
        return result

    try:
        channels = fetch_json(IPTV_CHANNELS_API)
    except Exception:
        return result

    for channel in channels:
        country = channel.get("country")
        if country not in result or channel.get("closed"):
            continue
        if "sports" in (channel.get("categories") or []):
            result[country].add(channel.get("id"))
    return result


def parse_xmltv_time(value: str) -> datetime:
    return datetime.strptime(value, "%Y%m%d%H%M%S %z").astimezone(timezone.utc)


def parse_iso_time(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)


def isoformat(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def text(element: ET.Element, selector: str):
    child = element.find(selector)
    if child is None or child.text is None:
        return None
    value = child.text.strip()
    return value or None


def texts(element: ET.Element, selector: str) -> list[str]:
    values = []
    for child in element.findall(selector):
        if child.text and child.text.strip():
            values.append(child.text.strip())
    return values


def first_image_url(programme: ET.Element) -> str | None:
    for selector in ("image", "icon"):
        child = programme.find(selector)
        if child is not None:
            src = child.attrib.get("src") or child.text
            if src and src.strip():
                return src.strip()
    return None


def infer_sport_type(
    title: str,
    description: str | None,
    categories: list[str],
    channel_id: str = "",
    channel_name: str = "",
) -> str | None:
    haystack = " ".join([title, description or "", *categories]).lower()
    sport_terms = [
        ("Winter sports", r"figure skating|alpine ski|ski alpin|ski de fond|saut [àa] ski|ski jumping|nordic combined|cross[- ]country ski|skiing|biathlon|snowboard|bobsled|bobsleigh|\bluge\b|skeleton"),
        ("Motorsport", r"motogp|moto2|moto3|moto gp|superbike|motocyclisme|motorsport|nascar|indycar|\bwrc\b|\bwec\b|supercars|british gt"),
        ("Combat sports", r"\bjudo\b|boxe|boxing|arts martiaux|sports de combat|\bmma\b|\bufc\b|\bppv\b|fight night|main card|\bwwe\b|kickboxing|muay thai|cage warriors|\bksw\b"),
        ("Watersports", r"\bvoile\b|\bsail\s*gp\b|sports nautiques|watersports"),
        ("Formula 1", r"formule 1|formula 1|\bf1\b|auto racing|automobilisme"),
        ("American Football", r"football am[eé]ricain|\bnfl\b|super bowl|ncaa.*football|\bredzone\b"),
        ("Hockey", r"hockey|h[oó]quei|\bnhl\b|wse champions league"),
        ("Football", r"\bfootball\b|f[uú]tbol|\bsoccer\b|\bmls\b|premier league|\blive\s+pl\b|^pl\s*:|super sunday|\bsnf\b|\bmnf\b|\bfnf\b|la\s*liga|spanish\s+primera\s+divisi[oó]n|liga de campeones|liga dos campe[oõ]es|ligue des champions|champions league|europa league|conference league|ligue 1|ligue 2|bundesliga|serie a|\befl\b|\bspfl\b|scottish premiership|arkema premi[eè]re ligue|s[uü]per lig|eredivisie|fa cup|carabao cup|coupe de france|\bchampionship\s*-\s*\d+e\s*journ[eé]e"),
        ("Tennis", r"tennis|open de madrid|madrid open|roland[- ]garros|wimbledon|coupe davis|davis cup|\batp\b|\bwta\b"),
        ("Baseball", r"baseball|\bmlb\b"),
        ("Basketball", r"basket-?ball|\bnba\b|betclic [eé]lite|euroleague"),
        ("Golf", r"\bgolf\b|pga tour|lpga|dp world tour|ryder cup"),
        ("Rugby", r"rugby|top\s*14|pro\s*d2|six nations|f[eé]d[eé]rale 1|united rugby|champions cup"),
        ("Cricket", r"\bcricket\b|\bt20\b|\bipl\b|\bashes\b|test cricket|big bash|wbbl"),
        ("Cycling", r"cycl(?:ing|isme|o-?cross)|tour de france|vuelta|\bgiro\b"),
        ("Darts", r"\bdarts?\b"),
        ("Snooker", r"\bsnooker\b"),
        ("Handball", r"\bhandball\b|starligue"),
        ("Horse Racing", r"horse racing|racing tv|equidia|australian racing|stateside live|japan cup"),
        ("Curling", r"curling"),
    ]
    for label, pattern in sport_terms:
        if re.search(pattern, haystack, re.I):
            return label

    channel_ctx = f"{channel_id} {channel_name}"
    channel_sports = [
        ("Football", r"skysportspremierleague|skysportsfootball|sky\s*sports\s*(?:premier\s*league|football)|canalplusfoot|canal\s*\+\s*foot|ligue1plus|ligue\s*1\s*\+|\bmutv\b|\blfctv\b"),
        ("Cricket", r"skysportscricket|sky\s*sports\s*cricket"),
        ("Golf", r"skysportsgolf|sky\s*sports\s*golf|golfplus|golf\+|journaldugolf|golf\s*channel"),
        ("Formula 1", r"skysportsf1|sky\s*sports\s*f1"),
        ("American Football", r"skysportsnfl|sky\s*sports\s*nfl"),
        ("Tennis", r"skysportstennis|sky\s*sports\s*tennis"),
        ("Horse Racing", r"skysportsracing|sky\s*sports\s*racing|racingtv|racing\s*tv|equidia"),
        ("Rugby", r"premiersportsrugby|premier\s*sports\s*rugby"),
        ("Motorsport", r"automoto"),
    ]
    for label, pattern in channel_sports:
        if re.search(pattern, channel_ctx, re.I):
            return label

    if any(category.lower() in {"sports", "deportes", "magazine sportif", "programme sportif"} for category in categories):
        return "Sports"
    return None


_NON_SOCCER_CHAMPIONS_LEAGUE_RE = re.compile(
    r"\b(?:wse|ehf|cev|len|fiba|basketball|volleyball|handball|hockey|h[oó]quei|water\s*polo|rugby)\b",
    re.I,
)

_WOMENS_CHAMPIONS_LEAGUE_RE = re.compile(
    r"\b(?:"
    r"women['’]?s\s+(?:uefa\s+)?champions\s+league|"
    r"uefa\s+women['’]?s\s+champions\s+league|"
    r"uwcl|"
    r"champions\s+league\s+(?:women|f[eé]minin[ae]?|femenin[ao]|frauen|der\s+frauen)|"
    r"frauen[- ]champions\s+league|"
    r"(?:liga\s+(?:dos\s+campe[oõ]es|de\s+campeones)|ligue\s+des\s+champions)[^.\n]{0,40}(?:f[eé]minin[aeo]?s?|femenin[ao]s?|femminil[ei])|"
    r"kad[ıi]nlar\s+[sş]ampiyonlar\s+ligi"
    r")\b",
    re.I,
)

_WOMENS_SOCCER_CONTEXT_RE = re.compile(
    r"\b(?:women['’]?s?|uwcl|fem(?:inin[aeo]s?)?|femenin[ao]s?|f[eé]minin[ae]?s?|femminil[ei]|frauen|liga\s*f)\b",
    re.I,
)


def infer_competition(
    title: str,
    description: str | None,
    categories: list[str],
    channel_id: str = "",
    channel_name: str = "",
) -> str | None:
    haystack = " ".join([title, description or "", *categories]).lower()
    competition_terms = [
        ("WSE Champions League", r"\bwse\s+champ(?:ions|\.)\s*league\b"),
        ("Women's Champions League", _WOMENS_CHAMPIONS_LEAGUE_RE.pattern),
        ("Champions League", r"champions league|liga de campeones|liga dos campe[oõ]es|ligue des champions"),
        ("LaLiga Hypermotion", r"la\s*liga\s*(?:hypermotion|2)\b"),
        ("LaLiga", r"la\s*liga\s+ea\s+sports|\bla\s*liga\b|spanish\s+primera\s+divisi[oó]n"),
        ("Premier League", r"(?<!caribbean )premier league|\blive\s+pl\b|^pl\s*:|\bsnf\b|\bmnf\b|\bfnf\b|super sunday"),
        ("MLS", r"\bmls\b|major league soccer|mls season pass"),
        ("Leagues Cup", r"leagues cup"),
        ("Formula 1", r"formule 1|formula 1|\bf1\b"),
        ("NHL", r"\bnhl\b"),
        ("MLB", r"\bmlb\b"),
        ("NCAA", r"\bncaa\b"),
        ("NBA", r"\bnba\b"),
        ("Madrid Open", r"mutua madrid open|madrid open"),
        ("Serie A", r"\bserie a\b"),
        ("Ligue 1", r"\bligue 1\b"),
        ("Ligue 2", r"\bligue 2\b"),
        ("Bundesliga", r"\bbundesliga\b"),
        ("EFL Championship", r"\befl\s+championship\b|\blive\s+efl\b|\bchampionship\s*-\s*\d+e\s*journ[eé]e"),
        ("Scottish Premiership", r"\bspfl\b|scottish premiership"),
        ("Top 14", r"\btop\s*14\b"),
        ("FA Cup", r"\bfa cup\b"),
        ("EFL Cup", r"\befl cup\b|carabao cup"),
        ("Coupe de France", r"coupe de france"),
        ("Europa League", r"europa league"),
        ("Conference League", r"conference league"),
        ("UFC", r"\bufc\b"),
        ("NFL", r"\bnfl\b"),
        ("Six Nations", r"six nations|tournoi des six nations"),
        ("MotoGP", r"\bmotogp\b|moto\s*gp"),
        ("NASCAR", r"\bnascar\b"),
        ("Supercars", r"\bsupercars\b"),
        ("SailGP", r"\bsail\s*gp\b"),
        ("Davis Cup", r"davis cup|coupe davis"),
        ("Wimbledon", r"\bwimbledon\b"),
        ("Roland-Garros", r"roland[- ]garros"),
        ("US Open", r"\bu\.?s\.? open\b"),
        ("Australian Open", r"\baustralian open\b"),
        ("UK Championship", r"\buk championship\b"),
    ]
    # Check title + categories before description so incidental mentions like
    # "futurs joueurs de la NBA" on NCAA broadcasts do not override NCAA.
    primary = " ".join([title, *categories]).lower()
    for scope in (primary, haystack):
        for label, pattern in competition_terms:
            if re.search(pattern, scope, re.I):
                if label in ("Champions League", "Women's Champions League") and _NON_SOCCER_CHAMPIONS_LEAGUE_RE.search(haystack):
                    continue
                if label == "Champions League" and (
                    _WOMENS_CHAMPIONS_LEAGUE_RE.search(haystack) or _WOMENS_SOCCER_CONTEXT_RE.search(haystack)
                ):
                    return "Women's Champions League"
                return label

    channel_ctx = f"{channel_id} {channel_name}"
    channel_comps = [
        ("Premier League", r"skysportspremierleague|sky\s*sports\s*premier\s*league"),
        ("Ligue 1", r"ligue1plus|ligue\s*1\s*\+"),
        ("NFL", r"skysportsnfl|sky\s*sports\s*nfl"),
        ("Formula 1", r"skysportsf1|sky\s*sports\s*f1"),
    ]
    for label, pattern in channel_comps:
        if re.search(pattern, channel_ctx, re.I):
            return label
    return None


def _fold_plain(value: str) -> str:
    stripped = "".join(c for c in unicodedata.normalize("NFKD", value) if not unicodedata.combining(c))
    return " ".join(
        "".join(ch.lower() if (ch.isalnum() or ch == "+" or ch == " ") else " " for ch in stripped).split()
    )


EXCLUDED_PICK_SPORT_TYPES = frozenset({"darts", "snooker", "watersports", "water sports"})
EXCLUDED_PICK_COMPETITIONS = frozenset({"ncaa", "sailgp", "uk championship"})
EXCLUDED_PICK_CATEGORIES = frozenset(
    {
        "darts",
        "snooker",
        "billiards",
        "watersports",
        "water sports",
        "sports nautiques",
        "swimming",
        "diving",
        "water polo",
        "waterpolo",
        "sailing",
        "sailgp",
        "voile",
        "vela",
        "surfing",
        "rowing",
        "aviron",
        "canoeing",
        "kayaking",
        "aquatics",
        "ncaa",
        "college sports",
        "college basketball",
        "college football",
        "college hockey",
        "college baseball",
        "college soccer",
    }
)
EXCLUDED_PICK_TITLE_RE = re.compile(
    r"\b(?:"
    r"darts?|pdc\s+world|premier\s+league\s+darts|"
    r"snooker|world\s+snooker|billiards?|ultimate\s+pool|"
    r"ncaa|college\s+(?:football|basketball|baseball|hockey|soccer|softball|lacrosse|volleyball|wrestling|hoops|sports?)|"
    r"(?:men'?s|men\s+s|mens|women'?s|women\s+s|womens)\s+college|"
    r"watersports?|water\s*sports?|sports?\s+nautiques?|water\s*polo|waterpolo|"
    r"swimming|natation|natacion|natacao|nuoto|schwimmen|"
    r"diving|plongeon|clavados|tuffi|wasserspringen|"
    r"sailing|sail\s*gp|voile|vela|yacht(?:ing)?|regatt?a|america(?:'?s|\s+s)\s+cup|"
    r"surfing|surf\s+league|"
    r"rowing|aviron|canottaggio|rudern|"
    r"canoeing|kayaking|canoe[- ]?kayak|piraguismo|canoagem|"
    r"wakeboard(?:ing)?|windsurf(?:ing)?|kitesurf(?:ing)?|jetski|aquatics?"
    r")\b",
    re.I,
)
EXCLUDED_PICK_DESC_RE = re.compile(
    r"\b(?:"
    r"ncaa|snooker|world\s+snooker|billiards?|ultimate\s+pool|"
    r"pdc\s+world|world\s+darts|premier\s+league\s+darts|"
    r"watersports?|water\s*sports?|sports?\s+nautiques?|water\s*polo|waterpolo|sail\s*gp"
    r")\b",
    re.I,
)


def is_excluded_pick_sport(
    program: dict,
    *,
    sport_type: str | None = None,
    competition: str | None = None,
) -> bool:
    """Return True when a broadcast belongs to a sport excluded from highlights/picks."""
    resolved_sport = _fold_plain(str(sport_type if sport_type is not None else program.get("sportType") or ""))
    if resolved_sport in EXCLUDED_PICK_SPORT_TYPES:
        return True

    competition_raw = competition if competition is not None else program.get("competition")
    resolved_comp = _fold_plain(str(competition_raw or ""))
    if resolved_comp in EXCLUDED_PICK_COMPETITIONS:
        return True

    categories = [str(value or "") for value in program.get("categories") or []]
    if any(_fold_plain(cat) in EXCLUDED_PICK_CATEGORIES for cat in categories):
        return True

    primary_folded = _fold_plain(
        " ".join(
            [
                str(program.get("title") or ""),
                str(program.get("subtitle") or ""),
                str(competition_raw or ""),
                *categories,
            ]
        )
    )
    if primary_folded and EXCLUDED_PICK_TITLE_RE.search(primary_folded):
        return True

    description_folded = _fold_plain(str(program.get("description") or ""))
    if description_folded and EXCLUDED_PICK_DESC_RE.search(description_folded):
        return True

    return False


def canonical_network_id(raw_channel_id: str, channel_name: str, country_code: str = "") -> str | None:
    """Resolve a curated EPG channel to its app-compatible canonical network ID."""
    country = country_code.strip().upper()
    if not country and ":" in raw_channel_id:
        prefix = raw_channel_id.split(":", 1)[0].strip().upper()
        if len(prefix) == 2:
            country = prefix
    if not country and "." in raw_channel_id:
        suffix = raw_channel_id.rsplit(".", 1)[-1].split("@", 1)[0].strip().upper()
        if len(suffix) == 2:
            country = "UK" if suffix == "GB" else suffix

    stripped_id = raw_channel_id.split(":", 1)[-1].split(".", 1)[0].split("@", 1)[0]
    spaced_id = re.sub(r"([a-z])([A-Z0-9])", r"\1 \2", stripped_id)
    cleaned_name = re.sub(
        r"\b(?:uhd|4k|fhd|1080p|hd|720p|sd|vip|raw|backup|uk|us|usa|ca|fr|es|pt|de)\b",
        " ",
        channel_name,
        flags=re.I,
    )
    candidates = [_fold_plain(cleaned_name), _fold_plain(channel_name), _fold_plain(spaced_id)]

    country_suffix = country.lower() if country else ""
    for text_candidate in candidates:
        if not text_candidate:
            continue
        m = re.fullmatch(r"(?:dazn|eleven\s*sports?|dazn\s*eleven)\s*([1-6])", text_candidate)
        if m:
            num = m.group(1)
            return f"dazn_{num}_{country_suffix}" if country_suffix else f"dazn_{num}"
        m = re.fullmatch(r"eurosport\s*([12])", text_candidate)
        if m:
            num = m.group(1)
            return f"eurosport_{num}_{country_suffix}" if country_suffix else f"eurosport_{num}"
        if text_candidate == "dazn" and country_suffix in {"ca", "de", "es", "it"}:
            return f"dazn_{country_suffix}"
        if re.fullmatch(r"bein\s*sports?", text_candidate) and country_suffix in {"us", "ca", "es"}:
            return f"bein_sports_{country_suffix}"
        for expected_country, canonical_id, pattern in _STATIC_CANONICAL_NETWORK_RULES:
            if country and expected_country and country != expected_country:
                continue
            if re.search(pattern, text_candidate, re.I):
                return canonical_id
    return None


def _normalize_team_side(value: str, *, include_us_nicknames: bool = False) -> str:
    cleaned = TRAILING_DATE_OR_YEAR_RE.sub("", value).strip()
    norm = re.sub(r"\s+", " ", _fold_plain(cleaned)).replace("+", "").strip()
    norm = re.sub(r"^les\s+", "", norm).strip()
    if include_us_nicknames and norm in _US_PRO_NICKNAME_ALIASES:
        return _US_PRO_NICKNAME_ALIASES[norm]
    return _TEAM_ALIASES.get(norm, norm)


def _valid_hyphen_side(side: str) -> bool:
    if not side or ":" in side or "(" in side or ")" in side:
        return False
    if not (1 <= len(side.split()) <= 5):
        return False
    if _SEASON_RANGE_RE.search(side):
        return False
    return not _HYPHEN_NON_TEAM_RE.search(_fold_plain(side))


def extract_matchup_key(title: str, subtitle: str | None = None, *, allow_hyphen: bool = False) -> str | None:
    """Extract a canonical sorted 'team_a|team_b' matchup key if title/subtitle names a fixture."""
    include_us_nicknames = bool(re.search(r"\b(?:nfl|nba)\b", f"{title} {subtitle or ''}", re.I))
    for raw in (title, subtitle or ""):
        candidate = raw.strip()
        if not candidate:
            continue
        had_episode_prefix = bool(_EPISODE_PREFIX_RE.search(candidate))
        while True:
            updated = WRAPPER_PREFIX_RE.sub("", candidate).strip()
            if updated == candidate:
                break
            candidate = updated
        while True:
            updated = WRAPPER_SUFFIX_RE.sub("", candidate).strip()
            if updated == candidate:
                break
            candidate = updated

        left = right = sep_text = None
        match = MATCHUP_SEP_RE.search(candidate)
        if match:
            sep_text = match.group(0).strip().lower()
            left = candidate[:match.start()].strip(" :-–—|")
            right = candidate[match.end():].strip(" :-–—|")
        elif allow_hyphen or had_episode_prefix:
            spaced_parts = re.split(r"\s+[-–—]\s+", candidate)
            if len(spaced_parts) == 2:
                l_cand, r_cand = spaced_parts[0].strip(), spaced_parts[1].strip()
                if _valid_hyphen_side(l_cand) and _valid_hyphen_side(r_cand):
                    left, right = l_cand, r_cand
            if left is None and candidate.count("-") == 1:
                l_cand, r_cand = (part.strip() for part in candidate.split("-", 1))
                if (
                    _valid_hyphen_side(l_cand)
                    and _valid_hyphen_side(r_cand)
                    and l_cand[0].isupper()
                    and r_cand[0].isupper()
                    and (had_episode_prefix or (" " in l_cand and " " in r_cand))
                ):
                    left, right = l_cand, r_cand
        if left is None or right is None:
            continue
        if not (2 <= len(left) <= 60 and 2 <= len(right) <= 60):
            continue
        if sum(c.isalpha() for c in left) < 2 or sum(c.isalpha() for c in right) < 2:
            continue
        if sep_text == "at" and left.lower() in {"live", "back", "best", "inside", "music", "concert", "day"}:
            continue
        left_norm = _normalize_team_side(left, include_us_nicknames=include_us_nicknames)
        right_norm = _normalize_team_side(right, include_us_nicknames=include_us_nicknames)
        if not left_norm or not right_norm or left_norm == right_norm:
            continue
        if left_norm in {"part 1", "part 2"} or right_norm in {"part 1", "part 2"}:
            continue
        return "|".join(sorted((left_norm, right_norm)))
    return None


def infer_is_ppv(
    channel_id: str,
    channel_name: str,
    title: str,
    subtitle: str | None,
    description: str | None,
    categories: list[str],
) -> bool:
    if _NON_SPORTS_CHANNEL_RE.search(channel_id) or _NON_SPORTS_CHANNEL_RE.search(channel_name):
        return False
    haystack = " ".join([channel_id, channel_name, title, subtitle or "", description or "", *categories])
    return bool(PPV_SIGNAL_RE.search(haystack))


def infer_is_replay(
    title: str,
    subtitle: str | None,
    description: str | None,
    categories: list[str],
    previously_shown: bool,
) -> bool:
    if previously_shown:
        return True
    title_and_sub = " ".join([title, subtitle or ""])
    if (
        _TITLE_REPLAY_OR_SHOULDER_RE.search(title)
        or (subtitle and _TITLE_REPLAY_OR_SHOULDER_RE.search(subtitle))
        or _TITLE_REPLAY_OR_SHOULDER_RE.search(title_and_sub)
    ):
        return True
    if HISTORICAL_YEAR_RE.search(title_and_sub):
        return True
    combined = " ".join([title, subtitle or "", description or ""])
    if REPLAY_OR_SHOULDER_RE.search(combined):
        return True
    category_text = " ".join(categories)
    if DOCUMENTARY_OR_SERIES_CATEGORY_RE.search(category_text) and not LIVE_SIGNAL_RE.search(combined):
        return True
    return False


def infer_is_live(
    title: str,
    subtitle: str | None,
    description: str | None,
    categories: list[str],
    sport_type: str | None,
    competition: str | None,
    is_replay: bool,
    is_ppv: bool,
    matchup_key: str | None,
    xml_has_live_tag: bool,
    premium_sports_only: bool,
) -> bool:
    if is_replay:
        return False
    lowered_cats = {c.lower() for c in categories}
    has_sport_context = bool(
        sport_type
        or competition
        or (lowered_cats & SPORT_KEYWORDS)
        or is_ppv
        or premium_sports_only
    )
    if not has_sport_context:
        return False
    combined = " ".join([title, subtitle or "", description or ""])
    return bool(
        xml_has_live_tag
        or is_ppv
        or matchup_key is not None
        or LIVE_SIGNAL_RE.search(combined)
        or {"mls", "apple tv"} <= lowered_cats
    )


def channel_display_name(channel: ET.Element) -> str:
    names = [child.text.strip() for child in channel.findall("display-name") if child.text and child.text.strip()]
    return names[0] if names else channel.attrib["id"]


def is_premium_sports_channel(channel_id: str, name: str, premium_sports_ids: set[str]) -> bool:
    if _NON_SPORTS_CHANNEL_RE.search(channel_id) or _NON_SPORTS_CHANNEL_RE.search(name):
        return False
    return channel_id in premium_sports_ids or bool(PREMIUM_SPORTS_TERMS.search(name)) or bool(PREMIUM_SPORTS_ID_TERMS.search(channel_id))


def program_window(
    programs: list[dict],
    now: datetime,
    hours: int = PROGRAM_WINDOW_HOURS,
    start_offset_hours: int = PROGRAM_WINDOW_START_OFFSET_HOURS,
) -> list[dict]:
    window_start = now - timedelta(hours=start_offset_hours)
    window_end = window_start + timedelta(hours=hours)
    window = []
    for program in programs:
        start_at = parse_iso_time(program["startAt"])
        end_at = parse_iso_time(program["endAt"])
        if end_at <= window_start:
            continue
        if start_at >= window_end:
            continue
        window.append(program)
    return sorted(window, key=lambda program: program["startAt"])


def metadata_score(program: dict) -> int:
    return sum(
        1
        for key in (
            "subtitle",
            "description",
            "imageUrl",
            "sportType",
            "competition",
            "originalDate",
            "episode",
            "isNew",
            "isPremiere",
            "matchupKey",
        )
        if program.get(key)
    ) + len(program.get("categories") or [])


def is_mls_apple_program(channel_id: str, program: dict) -> bool:
    categories = {str(category).lower() for category in program.get("categories") or []}
    return channel_id == "MLSSeasonPass.us" or ({"mls", "apple tv"} <= categories)


def _title_specificity_rank(program: dict) -> tuple[int, int, int]:
    title = str(program.get("title") or "").strip()
    is_generic = bool(GENERIC_SPORTS_TITLE_RE.match(title))
    has_matchup = bool(program.get("matchupKey"))
    return (1 if (has_matchup and not is_generic) else (0 if not is_generic else -1), 1 if has_matchup else 0, metadata_score(program))


def add_program(programs_by_channel: dict, channel_id: str, program: dict, channel_name: str = "") -> None:
    programs = programs_by_channel.setdefault(channel_id, [])
    if is_mls_apple_program(channel_id, program):
        programs.append(program)
        return
    for index, existing in enumerate(programs):
        same_slot = existing["startAt"] == program["startAt"] and existing["endAt"] == program["endAt"]
        overlapping_duplicate = program_overlap_ratio(existing, program) >= 0.5
        if same_slot or overlapping_duplicate:
            winner, loser = (program, existing) if _title_specificity_rank(program) > _title_specificity_rank(existing) else (existing, program)
            merged = dict(winner)
            for field in ("subtitle", "description", "imageUrl", "originalDate", "episode", "competition", "matchupKey"):
                if not merged.get(field) and loser.get(field):
                    merged[field] = loser[field]
            merged["categories"] = list(dict.fromkeys([*(winner.get("categories") or []), *(loser.get("categories") or [])]))
            best_sport = next((s for s in (winner.get("sportType"), loser.get("sportType")) if s and s != "Sports"), None)
            sport_context = " ".join(part for part in (merged.get("subtitle"), merged.get("description")) if part) or None
            merged["sportType"] = (
                best_sport
                or infer_sport_type(merged["title"], sport_context, merged["categories"], channel_id, channel_name)
                or winner.get("sportType")
                or loser.get("sportType")
            )
            if not merged.get("competition"):
                merged["competition"] = infer_competition(
                    merged["title"], sport_context, merged["categories"], channel_id, channel_name
                )
            if not merged.get("matchupKey"):
                merged["matchupKey"] = extract_matchup_key(
                    merged["title"],
                    merged.get("subtitle"),
                    allow_hyphen=merged.get("sportType") in _HYPHEN_MATCHUP_SPORTS,
                )
            for key in ("previouslyShown", "isNew", "isPremiere", "isPPV", "_xmlLive"):
                if existing.get(key) or program.get(key):
                    merged[key] = True

            was_replay = bool(existing.get("isReplay") or program.get("isReplay"))
            was_live = bool(existing.get("isLive") or program.get("isLive"))
            merged_text_replay = infer_is_replay(
                merged["title"], merged.get("subtitle"), merged.get("description"), merged["categories"], False
            )
            if merged_text_replay:
                merged["isReplay"] = True
                merged["isLive"] = False
            elif merged.get("_xmlLive"):
                merged["isLive"] = True
                merged["isReplay"] = False
            elif merged.get("previouslyShown") or was_replay:
                merged["isReplay"] = True
                merged["isLive"] = False
            elif was_live:
                merged["isLive"] = True
                merged["isReplay"] = False

            programs[index] = merged
            return
    programs.append(program)


def program_overlap_ratio(a: dict, b: dict) -> float:
    start_a = parse_iso_time(a["startAt"])
    end_a = parse_iso_time(a["endAt"])
    start_b = parse_iso_time(b["startAt"])
    end_b = parse_iso_time(b["endAt"])
    overlap = min(end_a, end_b) - max(start_a, start_b)
    if overlap.total_seconds() <= 0:
        return 0
    shorter_duration = min(end_a - start_a, end_b - start_b).total_seconds()
    if shorter_duration <= 0:
        return 0
    return overlap.total_seconds() / shorter_duration


def ingest_xmltv_root(
    root: ET.Element,
    source: str,
    provider: str,
    provider_key: str,
    channels: dict,
    programs_by_channel: dict,
    premium_sports_ids: set[str],
    premium_sports_only: bool,
    country_code: str = "",
) -> None:
    included_ids = set()
    channel_names: dict[str, str] = {}

    for channel in root.findall("channel"):
        raw_id = channel.attrib["id"]
        channel_id = raw_id if premium_sports_only else f"{provider_key}:{raw_id}"
        name = channel_display_name(channel)
        if premium_sports_only and not is_premium_sports_channel(raw_id, name, premium_sports_ids):
            continue

        icon = channel.find("icon")
        canon = canonical_network_id(raw_id, name, country_code)
        entry = {
            "id": channel_id,
            "name": name,
            "logoUrl": icon.attrib.get("src") if icon is not None else None,
            "provider": provider,
            "providerKey": provider_key,
            "sources": [],
        }
        if canon:
            entry["canonicalNetworkId"] = canon
        channels.setdefault(channel_id, entry)
        if canon and not channels[channel_id].get("canonicalNetworkId"):
            channels[channel_id]["canonicalNetworkId"] = canon
        if source not in channels[channel_id]["sources"]:
            channels[channel_id]["sources"].append(source)
        included_ids.add(raw_id)
        channel_names[raw_id] = name

    for programme in root.findall("programme"):
        if is_short_programme(programme):
            continue
        raw_channel_id = programme.attrib["channel"]
        if raw_channel_id not in included_ids:
            continue
        channel_id = raw_channel_id if premium_sports_only else f"{provider_key}:{raw_channel_id}"
        channel_name = channel_names.get(raw_channel_id, "")
        title = text(programme, "title") or "Untitled"
        subtitle = text(programme, "sub-title")
        description = text(programme, "desc")
        categories = texts(programme, "category")
        sport_context = " ".join(part for part in (subtitle, description) if part) or None
        sport_type = infer_sport_type(title, sport_context, categories, raw_channel_id, channel_name)
        competition = infer_competition(title, sport_context, categories, raw_channel_id, channel_name)
        previously_shown = programme.find("previously-shown") is not None
        xml_has_live_tag = programme.find("live") is not None
        matchup_key = extract_matchup_key(
            title,
            subtitle,
            allow_hyphen=sport_type in _HYPHEN_MATCHUP_SPORTS,
        )
        is_ppv = infer_is_ppv(raw_channel_id, channel_name, title, subtitle, description, categories)
        is_replay = infer_is_replay(title, subtitle, description, categories, previously_shown)
        is_live = infer_is_live(
            title,
            subtitle,
            description,
            categories,
            sport_type,
            competition,
            is_replay,
            is_ppv,
            matchup_key,
            xml_has_live_tag,
            premium_sports_only,
        )
        program = {
            "title": title,
            "subtitle": subtitle,
            "description": description,
            "categories": categories,
            "sportType": sport_type,
            "competition": competition,
            "imageUrl": first_image_url(programme),
            "isLive": is_live,
            "isReplay": is_replay,
            "isPPV": is_ppv,
            "startAt": isoformat(parse_xmltv_time(programme.attrib["start"])),
            "endAt": isoformat(parse_xmltv_time(programme.attrib["stop"])),
        }
        if xml_has_live_tag:
            program["_xmlLive"] = True
        if matchup_key:
            program["matchupKey"] = matchup_key
        for key, value in (
            ("originalDate", text(programme, "date")),
            ("episode", text(programme, "episode-num[@system='onscreen']") or text(programme, "episode-num")),
            ("previouslyShown", previously_shown),
            ("isPremiere", programme.find("premiere") is not None),
            ("isNew", programme.find("new") is not None),
        ):
            if value:
                program[key] = value
        add_program(programs_by_channel, channel_id, program, channel_name)


def ingest_local_guide(
    guide: LocalGuide,
    channels: dict,
    programs_by_channel: dict,
    root_dir: Path,
    premium_sports_ids: set[str],
    premium_sports_only: bool,
    country_code: str = "",
) -> str | None:
    if not guide.path.exists():
        return None
    try:
        source = str(guide.path.relative_to(root_dir))
    except ValueError:
        source = str(guide.path)
    ingest_xmltv_root(
        ET.parse(guide.path).getroot(),
        source,
        guide.provider,
        guide.provider_key,
        channels,
        programs_by_channel,
        premium_sports_ids,
        premium_sports_only,
        country_code=country_code,
    )
    return source


def ingest_remote_guide(
    guide: RemoteGuide,
    channels: dict,
    programs_by_channel: dict,
    premium_sports_ids: set[str],
    premium_sports_only: bool,
    country_code: str = "",
) -> str | None:
    try:
        root = ET.fromstring(fetch_bytes(guide.url))
    except Exception as error:
        print(f"warning: failed to load {guide.url}: {error}", file=sys.stderr)
        return None
    ingest_xmltv_root(
        root,
        guide.url,
        guide.provider,
        guide.provider_key,
        channels,
        programs_by_channel,
        premium_sports_ids,
        premium_sports_only,
        country_code=country_code,
    )
    return guide.url


_SOCCER_CLUB_STOP_WORDS = {
    "fc", "cf", "sc", "ac", "as", "rc", "sv", "vfb", "vfl", "rb", "tsg", "fsv",
    "fk", "sk", "bk", "ik", "if", "nk", "hc", "cd", "ud", "sd", "ca", "ec", "se",
    "sl", "slb", "ss", "us", "ogc", "osc", "aj", "sm", "stade", "olympique",
    "club", "clube", "sporting", "athletic", "atletico", "real", "deportivo",
    "united", "utd", "city", "town", "rovers", "wanderers", "albion", "hotspur",
    "de", "la", "le", "les", "du", "del", "el", "los", "las", "da", "do", "dos",
    "04", "05", "96", "98", "1899", "1909", "1", "ii", "b", "cp", "lp",
    "esporte", "futebol", "football", "calcio", "lisbonne", "amsterdam", "rotterdam", "eindhoven",
}


def _soccer_core_tokens(norm: str) -> list[str]:
    tokens = [tok for tok in norm.split() if tok and tok not in _SOCCER_CLUB_STOP_WORDS and len(tok) > 1]
    return tokens or norm.split()


def _soccer_teams_match(epg_side: str, fixture_variants: list[str]) -> bool:
    epg_norm = _normalize_team_side(epg_side)
    if not epg_norm:
        return False
    epg_tokens = _soccer_core_tokens(epg_norm)
    epg_core = " ".join(epg_tokens)
    epg_set = set(epg_tokens)

    for variant in fixture_variants:
        v_norm = _normalize_team_side(variant)
        if not v_norm:
            continue
        if epg_norm == v_norm:
            return True
        v_tokens = _soccer_core_tokens(v_norm)
        v_core = " ".join(v_tokens)
        if not epg_core or not v_core:
            continue
        if epg_core == v_core:
            return True
        if len(epg_core) >= 4 and len(v_core) >= 4 and (epg_core in v_core or v_core in epg_core):
            return True
        v_set = set(v_tokens)
        if epg_set and v_set and (epg_set <= v_set or v_set <= epg_set):
            if any(len(token) >= 4 for token in (epg_set & v_set)):
                return True
        if len(epg_core) >= 5 and len(v_core) >= 5 and difflib.SequenceMatcher(None, epg_core, v_core).ratio() >= 0.84:
            return True
    return False


def _fixture_variants(fixture: dict, prefix: str) -> list[str]:
    raw = [fixture.get(prefix), fixture.get(f"{prefix}Short"), fixture.get(f"{prefix}Name")]
    seen: set[str] = set()
    variants: list[str] = []
    for item in raw:
        value = str(item or "").strip()
        if value and value not in seen:
            seen.add(value)
            variants.append(value)
    return variants


def load_soccer_schedule(path: Path = SOCCER_SCHEDULE_PATH) -> dict | None:
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    window = data.get("window") or {}
    try:
        start_date = date.fromisoformat(str(window.get("startDate") or ""))
        end_date = date.fromisoformat(str(window.get("endDate") or ""))
    except ValueError:
        return None

    parsed_fixtures = []
    for fixture in data.get("fixtures") or []:
        if not isinstance(fixture, dict) or not fixture.get("kickoffAt"):
            continue
        home_variants = _fixture_variants(fixture, "home")
        away_variants = _fixture_variants(fixture, "away")
        if not home_variants or not away_variants:
            continue
        parsed_fixtures.append(
            {
                "kickoff": parse_iso_time(fixture["kickoffAt"]),
                "homeVariants": home_variants,
                "awayVariants": away_variants,
                "leagueId": str(fixture.get("leagueId") or "").strip(),
                "seasonSlug": str(fixture.get("seasonSlug") or "").strip(),
            }
        )
    if not parsed_fixtures:
        return None
    return {"startDate": start_date, "endDate": end_date, "fixtures": parsed_fixtures}


_ESPN_LEAGUE_ID_COMPETITIONS = {
    "775": "Champions League",
    "776": "Europa League",
    "20296": "Conference League",
    "19483": "Women's Champions League",
    "8097": "FA Women's Super League",
    "20956": "Liga F",
    "20955": "Première Ligue",
}
_ESPN_WOMENS_LEAGUE_IDS = frozenset({"19483", "8097", "20956", "20955"})


def _competition_from_espn_season_slug(slug: str, league_id: str = "") -> str | None:
    resolved_league_id = str(league_id or "").strip()
    if resolved_league_id in _ESPN_LEAGUE_ID_COMPETITIONS:
        return _ESPN_LEAGUE_ID_COMPETITIONS[resolved_league_id]
    lowered = slug.strip().lower()
    if not lowered:
        return None
    if "english-premier-league" in lowered:
        return "Premier League"
    if "laliga-2" in lowered or "hypermotion" in lowered or "segunda-division" in lowered:
        return "LaLiga Hypermotion"
    if "spanish-liga-f" in lowered:
        return "Liga F"
    if "laliga" in lowered:
        return "LaLiga"
    if "italian-serie-a" in lowered:
        return "Serie A"
    if "italian-serie-b" in lowered:
        return "Serie B"
    if "ligue-1" in lowered:
        return "Ligue 1"
    if "ligue-2" in lowered:
        return "Ligue 2"
    if "german-2-bundesliga" in lowered:
        return "2. Bundesliga"
    if "german-bundesliga" in lowered:
        return "Bundesliga"
    if "womens-champions-league" in lowered or "women-s-champions-league" in lowered or "wchampions" in lowered:
        return "Women's Champions League"
    if "uefa-champions-league" in lowered:
        return "Champions League"
    if "uefa-europa-league" in lowered:
        return "Europa League"
    if "uefa-europa-conference-league" in lowered:
        return "Conference League"
    if "uefa-nations-league" in lowered:
        return "UEFA Nations League"
    if "copa-del-rey" in lowered:
        return "Copa del Rey"
    if "coppa-italia" in lowered:
        return "Coppa Italia"
    if "coupe-de-france" in lowered:
        return "Coupe de France"
    if "taca-de-portugal" in lowered:
        return "Taça de Portugal"
    if "fa-cup" in lowered:
        return "FA Cup"
    if "league-cup" in lowered or "efl-cup" in lowered or "carabao-cup" in lowered:
        return "EFL Cup"
    if "english-league-championship" in lowered:
        return "EFL Championship"
    if "scottish-premiership" in lowered:
        return "Scottish Premiership"
    if "scottish-championship" in lowered:
        return "Scottish Championship"
    if "portuguese-primeira-liga" in lowered:
        return "Primeira Liga"
    if "brazilian-serie-a" in lowered or "brasileirao" in lowered:
        return "Brasileirão"
    if "copa-do-brasil" in lowered:
        return "Copa do Brasil"
    if "copa-libertadores" in lowered:
        return "Copa Libertadores"
    if "liga-mx" in lowered:
        return "Liga MX"
    if "fifa-world-cup" in lowered:
        return "FIFA World Cup"
    if "turkish-super-lig" in lowered:
        return "Süper Lig"
    if "english-womens-super-league" in lowered:
        return "FA Women's Super League"
    if "eredivisie" in lowered:
        return "Eredivisie"
    if re.search(r"(?:^|-)mls(?:$|-)", lowered):
        return "MLS"
    return None


def _is_womens_slug(slug: str) -> bool:
    lowered = slug.lower()
    return "women" in lowered or "liga-f" in lowered


def _is_womens_fixture(fixture: dict) -> bool:
    return str(fixture.get("leagueId") or "").strip() in _ESPN_WOMENS_LEAGUE_IDS or _is_womens_slug(
        str(fixture.get("seasonSlug") or "")
    )


def _match_soccer_schedule_fixture(program: dict, soccer_schedule: dict) -> tuple[bool | None, dict | None]:
    """Return (True, fixture) for a live kickoff match, (False, fixture|None) for non-live soccer, or (None, None) if out of scope."""
    if program.get("sportType") not in ("Football", None, "Sports"):
        return None, None
    title = str(program.get("title") or "")
    subtitle = program.get("subtitle")
    description = program.get("description")
    categories = list(program.get("categories") or [])
    if infer_is_replay(title, subtitle, description, categories, False):
        return None, None
    matchup_key = program.get("matchupKey")
    if not matchup_key:
        return None, None
    lowered_cats = {str(category).lower() for category in categories}
    if {"mls", "apple tv"} <= lowered_cats:
        return None, None
    parts = matchup_key.split("|")
    if len(parts) != 2:
        return None, None
    start_date = soccer_schedule.get("startDate")
    end_date = soccer_schedule.get("endDate")
    if not (isinstance(start_date, date) and isinstance(end_date, date)):
        return None, None

    start_dt = parse_iso_time(program["startAt"])
    end_dt = parse_iso_time(program["endAt"])
    if start_dt.date() < start_date or start_dt.date() > end_date:
        return None, None

    program_is_womens = bool(
        _WOMENS_SOCCER_CONTEXT_RE.search(" ".join([title, subtitle or "", description or "", *(str(c) for c in categories)]))
    )
    left, right = parts[0], parts[1]
    live_matches: list[dict] = []
    any_time_matches: list[dict] = []
    for fixture in soccer_schedule.get("fixtures") or []:
        home_variants = fixture["homeVariants"]
        away_variants = fixture["awayVariants"]
        teams_match = (
            (_soccer_teams_match(left, home_variants) and _soccer_teams_match(right, away_variants))
            or (_soccer_teams_match(left, away_variants) and _soccer_teams_match(right, home_variants))
        )
        if not teams_match:
            continue
        any_time_matches.append(fixture)
        kickoff = fixture["kickoff"]
        delta_minutes = (start_dt - kickoff).total_seconds() / 60.0
        if not (-95 <= delta_minutes <= 25):
            continue
        if (end_dt - kickoff).total_seconds() < 45 * 60:
            continue
        live_matches.append(fixture)

    if live_matches:
        preferred = next((f for f in live_matches if _is_womens_fixture(f) == program_is_womens), live_matches[0])
        return True, preferred
    if any_time_matches:
        preferred = next((f for f in any_time_matches if _is_womens_fixture(f) == program_is_womens), any_time_matches[0])
        return False, preferred
    if program.get("sportType") == "Football":
        return False, None
    return None, None


def matches_soccer_schedule(program: dict, soccer_schedule: dict) -> bool | None:
    """Return True if a Football matchup fits a real scheduled kickoff window, False if not, or None if out of scope."""
    verdict, _ = _match_soccer_schedule_fixture(program, soccer_schedule)
    return verdict


def apply_soccer_schedule_filter(program: dict, soccer_schedule: dict | None) -> None:
    if not soccer_schedule:
        return
    verdict, fixture = _match_soccer_schedule_fixture(program, soccer_schedule)
    if verdict is True:
        program["isLive"] = True
        program["isReplay"] = False
        program.pop("previouslyShown", None)
        if program.get("sportType") in (None, "Sports"):
            program["sportType"] = "Football"
        if fixture:
            comp = _competition_from_espn_season_slug(fixture["seasonSlug"], fixture.get("leagueId", ""))
            if comp and (
                not program.get("competition")
                or (comp == "Women's Champions League" and program.get("competition") == "Champions League")
            ):
                program["competition"] = comp
    elif verdict is False:
        program["isReplay"] = True
        program["isLive"] = False
        if fixture and program.get("sportType") in (None, "Sports"):
            program["sportType"] = "Football"


def enrich_program_with_soccer_schedule(
    program: dict,
    soccer_schedule: dict | None,
    *,
    channel_id: str = "",
    channel_name: str = "",
) -> dict:
    updated = dict(program)
    title = str(updated.get("title") or "")
    subtitle = updated.get("subtitle")
    description = updated.get("description")
    categories = list(updated.get("categories") or [])
    sport_context = " ".join(part for part in (subtitle, description) if part) or None
    if not updated.get("sportType"):
        updated["sportType"] = infer_sport_type(title, sport_context, categories, channel_id, channel_name)
    if not updated.get("competition") or updated.get("competition") == "Champions League":
        inferred_comp = infer_competition(title, sport_context, categories, channel_id, channel_name)
        if not updated.get("competition"):
            updated["competition"] = inferred_comp
        elif inferred_comp == "Women's Champions League":
            updated["competition"] = "Women's Champions League"
    if not updated.get("matchupKey"):
        updated["matchupKey"] = extract_matchup_key(
            title,
            subtitle,
            allow_hyphen=updated.get("sportType") in _HYPHEN_MATCHUP_SPORTS,
        )
    if soccer_schedule:
        apply_soccer_schedule_filter(updated, soccer_schedule)
    return updated


def build_country_payload(
    country_code: str,
    guides: list[LocalGuide | RemoteGuide],
    root_dir: Path,
    now: datetime,
    premium_sports_only: bool = False,
    premium_sports_ids: set[str] | None = None,
    soccer_schedule: dict | None = None,
) -> dict:
    channels = {}
    programs_by_channel = {}
    source_guides = []
    premium_sports_ids = premium_sports_ids or set()

    for guide in guides:
        source = None
        if isinstance(guide, LocalGuide):
            source = ingest_local_guide(
                guide, channels, programs_by_channel, root_dir, premium_sports_ids, premium_sports_only, country_code
            )
        else:
            source = ingest_remote_guide(
                guide, channels, programs_by_channel, premium_sports_ids, premium_sports_only, country_code
            )
        if source:
            source_guides.append(source)

    if soccer_schedule:
        for channel_programs in programs_by_channel.values():
            for program in channel_programs:
                apply_soccer_schedule_filter(program, soccer_schedule)

    rows = []
    for channel_id, channel in channels.items():
        programs = [
            {key: value for key, value in program.items() if key != "_xmlLive"}
            for program in program_window(programs_by_channel.get(channel_id, []), now)
        ]
        if not programs:
            continue
        rows.append(
            {
                **channel,
                "currentProgram": next(
                    (
                        program
                        for program in programs
                        if parse_iso_time(program["startAt"]) <= now < parse_iso_time(program["endAt"])
                    ),
                    None,
                ),
                "programs": programs,
            }
        )

    rows.sort(key=lambda channel: (channel["currentProgram"] is None, channel["provider"], channel["name"].lower()))

    return {
        "country": country_code,
        "countryName": COUNTRY_NAMES.get(country_code, country_code),
        "generatedAt": isoformat(now),
        "windowHours": PROGRAM_WINDOW_HOURS,
        "windowStartOffsetHours": PROGRAM_WINDOW_START_OFFSET_HOURS,
        "premiumSportsOnly": premium_sports_only,
        "sourceGuides": source_guides,
        "channelCount": len(rows),
        "channels": rows,
    }


def write_json(path: Path, data) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main() -> int:
    now = datetime.now(timezone.utc)
    WEB_DATA_DIR.mkdir(parents=True, exist_ok=True)
    premium_sports_ids = premium_sports_channel_ids_by_country()
    soccer_schedule = load_soccer_schedule(SOCCER_SCHEDULE_PATH)

    index = []
    for country_code, guides in GUIDES.items():
        payload = build_country_payload(
            country_code,
            guides,
            ROOT,
            now,
            premium_sports_ids=premium_sports_ids[country_code],
            soccer_schedule=soccer_schedule,
        )
        out = WEB_DATA_DIR / f"{country_code}.json"
        write_json(out, payload)

        premium_payload = build_country_payload(
            country_code,
            PREMIUM_SPORTS_GUIDES[country_code],
            ROOT,
            now,
            premium_sports_only=True,
            premium_sports_ids=premium_sports_ids[country_code],
            soccer_schedule=soccer_schedule,
        )
        premium_out = WEB_DATA_DIR / f"premium-{country_code}.json"
        write_json(premium_out, premium_payload)

        index.append(
            {
                "code": country_code,
                "name": COUNTRY_NAMES.get(country_code, country_code),
                "channelCount": payload["channelCount"],
                "premiumChannelCount": premium_payload["channelCount"],
                "dataUrl": f"data/{country_code}.json",
                "premiumDataUrl": f"data/premium-{country_code}.json",
            }
        )

    countries = {"generatedAt": isoformat(now), "countries": index}
    write_json(WEB_DATA_DIR / "countries.json", countries)
    print(json.dumps(countries, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
