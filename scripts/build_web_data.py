#!/usr/bin/env python3
"""Build browser-friendly JSON from XMLTV guide snapshots and premium sports feeds."""

from __future__ import annotations

import json
import re
import sys
import unicodedata
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import NamedTuple
from xml.etree import ElementTree as ET

try:
    from xmltv_utils import is_short_programme
except ModuleNotFoundError:
    from scripts.xmltv_utils import is_short_programme

ROOT = Path(__file__).resolve().parents[1]
NORMALIZED_DIR = ROOT / "data" / "normalized"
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
PROGRAM_LOOKAHEAD_HOURS = 48
PROGRAM_WINDOW_HOURS = PROGRAM_WINDOW_START_OFFSET_HOURS + PROGRAM_LOOKAHEAD_HOURS

PREMIUM_SPORTS_TERMS = re.compile(
    r"(canal\+|canal plus|canal\+ live|canal plus live|bein|bein (?:sports )?max|"
    r"dazn|dazn ppv|rmc sport|eurosport|multisports|infosport|"
    r"movistar|laliga|liga de campeones|champions|vamos|deportes|golf|"
    r"tsn|sportsnet|rds|tva sports|cbs sports|espn|espn\+|espn plus|fox sports|fs1|fs2|"
    r"nbc sports|nfl network|mlb network|nba tv|tennis channel|mls season pass|apple tv mls|"
    r"sky sports|sky sports\+|sky sports plus|sky sports box office|tnt sports|tnt sports box office|"
    r"premier sports|eleven sports|viaplay|fubo|supersport|super sport|fanatiz|"
    r"paramount\+|peacock|stan sport|optus sport|"
    r"box office|\bppv\b|\bufc\b|fight pass|\bwwe\b|"
    r"sky sport|rai sport|sportitalia|sport tv|"
    r"sporttv|s sport|trt spor|sportdigital|benfica tv|sporting tv|tudn|"
    r"claro sports|sporTV|premiere clubes|combate|band sports)",
    re.I,
)

PREMIUM_SPORTS_ID_TERMS = re.compile(
    r"(CanalPlus|CanalPlusLive|beIN|beINMax|beINSportsMax|DAZN|RMCSport|Eurosport|MultiSports|InfosportPlus|"
    r"Movistar|LaLiga|LigadeCampeones|Vamos|Deportes|Golf|TSN|Sportsnet|RDS|TVASports|CBSSports|"
    r"ESPN|ESPNPlus|FoxSports|NBCSports|NFLNetwork|MLBNetwork|NBATV|TennisChannel|MLSSeasonPass|AppleTVMLS|"
    r"SkySports|SkySportsPlus|TNTSports|BoxOffice|PPV|UFC|FightPass|ElevenSports|Viaplay|Fubo|SuperSport|"
    r"PremierSports|SkySport|RaiSport|Sportitalia|SportTV|SSport|TRTSpor|Sportdigital|BenficaTV|SportingTV|"
    r"TUDN|ClaroSports|SporTV|PremiereClubes|Combate|BandSports)",
    re.I,
)

REPLAY_OR_SHOULDER_RE = re.compile(
    r"\b(replay|reprise|replica|repetici[oó]n|highlights?|resumen|magazine|news|noticias|"
    r"classic|archive|studio|preview|postgame|pregame|interview|tekrar|compact|rewind|"
    r"pel[ií]cula|documentary|documentaire|documental|onboards|the big interview|films presents|voyages)\b",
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
    r"^(?:live|en direct|en directo|en vivo|ao vivo|em direto|directo|direto|diretta|canl[ıi]|"
    r"premier league|la\s*liga(?:\s*ea sports)?|serie a|ligue 1|bundesliga|champions league|"
    r"europa league|conference league|mls|nba|nhl|nfl|mlb|ufc|tennis|golf|rugby|boxing|f1|formula 1)"
    r"(?:\s+\d{2,4}(?:\s*[/-]\s*\d{2,4})?)?"
    r"\s*[:\-–—|]+\s*",
    re.I,
)

WRAPPER_SUFFIX_RE = re.compile(
    r"\s*(?:\((?:live|direto|en direct|en directo|ao vivo|diretta|replay)\)|"
    r"[—–\-|]\s*(?:premier league|la\s*liga|serie a|ligue 1|bundesliga|champions league|"
    r"europa league|mls|nba|nhl|nfl|mlb|live|direto)(?:\s+\d{2,4}(?:\s*[/-]\s*\d{2,4})?)?)$",
    re.I,
)

MATCHUP_SEP_RE = re.compile(r"\s+(?:vs\.?|v\.?|x|@|/|\bat\b)\s+", re.I)

SPORT_KEYWORDS = {
    "sport", "sports", "deportes", "football", "soccer", "hockey", "basketball",
    "baseball", "tennis", "golf", "rugby", "cricket", "cycling", "boxing", "mma", "motorsports",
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
    ("UK", "sky_sports_news_uk", r"sky\s*(?:sports?|sp)\s*news"),
    ("UK", "sky_sports_plus_uk", r"sky\s*(?:sports?|sp)\s*(?:\+|plus)"),
    ("UK", "tnt_sports_1_uk", r"(?:tnt|bt)\s*sports?\s*1\b"),
    ("UK", "tnt_sports_2_uk", r"(?:tnt|bt)\s*sports?\s*2\b"),
    ("UK", "tnt_sports_3_uk", r"(?:tnt|bt)\s*sports?\s*3\b"),
    ("UK", "tnt_sports_4_uk", r"(?:tnt|bt)\s*sports?\s*4\b"),
    ("UK", "premier_sports_2_uk", r"premier\s*sports?\s*2\b"),
    ("UK", "premier_sports_1_uk", r"premier\s*sports?(?:\s*1)?\b"),
    ("UK", "bbc_one_uk", r"^bbc\s*(?:1|one)$"),
    ("UK", "bbc_two_uk", r"^bbc\s*(?:2|two)$"),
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
        LocalGuide(NORMALIZED_DIR / "guide-UK-mytelly.co.uk.xml", "MyTelly UK guide", "mytelly-uk"),
        LocalGuide(NORMALIZED_DIR / "guide-UK-sky.com.xml", "Sky UK guide", "sky-uk"),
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
        LocalGuide(NORMALIZED_DIR / "guide-premium-UK-virgintvgo.virginmedia.com.xml", "Virgin TV Go UK sports guide", "premium-virgin-uk"),
        LocalGuide(NORMALIZED_DIR / "guide-premium-UK-sky.com.xml", "Sky UK sports guide", "premium-sky-uk"),
        LocalGuide(NORMALIZED_DIR / "guide-premium-UK-mytelly.co.uk.xml", "MyTelly UK sports guide", "premium-mytelly-uk"),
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


def infer_sport_type(title: str, description: str | None, categories: list[str]) -> str | None:
    haystack = " ".join([title, description or "", *categories]).lower()
    sport_terms = [
        ("Winter sports", r"figure skating|alpine ski|skiing|biathlon|snowboard|bobsled"),
        ("Football", r"football|fútbol|soccer|\bmls\b|premier league|laliga|liga de campeones|champions league|ligue 1"),
        ("Formula 1", r"formule 1|formula 1|\bf1\b|grand prix(?! of figure skating)|auto racing|automobilisme"),
        ("Hockey", r"hockey|\bnhl\b"),
        ("Tennis", r"tennis|open de madrid|madrid open|roland-garros|wimbledon|atp|wta"),
        ("Baseball", r"baseball|\bmlb\b"),
        ("Basketball", r"basket-ball|basketball|\bnba\b"),
        ("Golf", r"\bgolf\b"),
        ("Rugby", r"rugby"),
        ("Cricket", r"\bcricket\b|\bt20\b|\bipl\b|\bashes\b"),
        ("Combat sports", r"boxe|boxing|arts martiaux|sports de combat|mma|ufc|\bppv\b|fight night|main card|\bwwe\b|kickboxing|muay thai"),
        ("Motorsport", r"motocyclisme|motorsport|nascar|indycar|motogp|superbike|\bwrc\b|\bwec\b"),
        ("Curling", r"curling"),
        ("Watersports", r"sports nautiques|watersports"),
    ]
    for label, pattern in sport_terms:
        if re.search(pattern, haystack, re.I):
            return label
    if any(category.lower() in {"sports", "deportes", "magazine sportif", "programme sportif"} for category in categories):
        return "Sports"
    return None


def infer_competition(title: str, description: str | None, categories: list[str]) -> str | None:
    haystack = " ".join([title, description or "", *categories]).lower()
    competition_terms = [
        ("Champions League", r"champions league|liga de campeones"),
        ("LaLiga Hypermotion", r"laliga hypermotion"),
        ("LaLiga", r"laliga ea sports|\blaliga\b"),
        ("Premier League", r"premier league"),
        ("MLS", r"\bmls\b|major league soccer|mls season pass"),
        ("Leagues Cup", r"leagues cup"),
        ("Formula 1", r"formule 1|formula 1|\bf1\b"),
        ("NHL", r"\bnhl\b"),
        ("MLB", r"\bmlb\b"),
        ("NBA", r"\bnba\b"),
        ("Madrid Open", r"mutua madrid open|madrid open"),
        ("Serie A", r"\bserie a\b"),
        ("Ligue 1", r"\bligue 1\b"),
        ("Bundesliga", r"\bbundesliga\b"),
        ("Europa League", r"europa league"),
        ("Conference League", r"conference league"),
        ("UFC", r"\bufc\b"),
        ("NFL", r"\bnfl\b"),
        ("Six Nations", r"six nations|tournoi des six nations"),
        ("MotoGP", r"\bmotogp\b"),
        ("NASCAR", r"\bnascar\b"),
        ("Wimbledon", r"\bwimbledon\b"),
        ("Roland-Garros", r"roland[- ]garros"),
        ("US Open", r"\bu\.?s\.? open\b"),
        ("Australian Open", r"\baustralian open\b"),
    ]
    for label, pattern in competition_terms:
        if re.search(pattern, haystack, re.I):
            return label
    return None


def _fold_plain(value: str) -> str:
    stripped = "".join(c for c in unicodedata.normalize("NFKD", value) if not unicodedata.combining(c))
    return " ".join(
        "".join(ch.lower() if (ch.isalnum() or ch == "+" or ch == " ") else " " for ch in stripped).split()
    )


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


def extract_matchup_key(title: str, subtitle: str | None = None) -> str | None:
    """Extract a canonical sorted 'team_a|team_b' matchup key if title/subtitle names a fixture."""
    for raw in (title, subtitle or ""):
        candidate = raw.strip()
        if not candidate:
            continue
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
        match = MATCHUP_SEP_RE.search(candidate)
        if not match:
            continue
        sep_text = match.group(0).strip().lower()
        left = candidate[:match.start()].strip(" :-–—|")
        right = candidate[match.end():].strip(" :-–—|")
        if not (2 <= len(left) <= 60 and 2 <= len(right) <= 60):
            continue
        if sum(c.isalpha() for c in left) < 2 or sum(c.isalpha() for c in right) < 2:
            continue
        if sep_text == "at" and left.lower() in {"live", "back", "best", "inside", "music", "concert", "day"}:
            continue
        left_norm = re.sub(r"\s+", " ", _fold_plain(left)).replace("+", "").strip()
        right_norm = re.sub(r"\s+", " ", _fold_plain(right)).replace("+", "").strip()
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


def add_program(programs_by_channel: dict, channel_id: str, program: dict) -> None:
    programs = programs_by_channel.setdefault(channel_id, [])
    if is_mls_apple_program(channel_id, program):
        programs.append(program)
        return
    for index, existing in enumerate(programs):
        same_slot = existing["startAt"] == program["startAt"] and existing["endAt"] == program["endAt"]
        overlapping_duplicate = program_overlap_ratio(existing, program) >= 0.5
        if same_slot or overlapping_duplicate:
            merged_matchup = existing.get("matchupKey") or program.get("matchupKey")
            was_replay = bool(existing.get("isReplay") or program.get("isReplay"))
            was_live = bool(existing.get("isLive") or program.get("isLive"))
            if metadata_score(program) > metadata_score(existing):
                programs[index] = program
            for key in ("previouslyShown", "isNew", "isPremiere", "isPPV"):
                if existing.get(key) or program.get(key):
                    programs[index][key] = True
            if programs[index].get("previouslyShown") or was_replay:
                programs[index]["isReplay"] = True
                programs[index]["isLive"] = False
            elif was_live:
                programs[index]["isLive"] = True
                programs[index]["isReplay"] = False
            if merged_matchup and not programs[index].get("matchupKey"):
                programs[index]["matchupKey"] = merged_matchup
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
        title = text(programme, "title") or "Untitled"
        subtitle = text(programme, "sub-title")
        description = text(programme, "desc")
        categories = texts(programme, "category")
        sport_type = infer_sport_type(title, description, categories)
        competition = infer_competition(title, description, categories)
        previously_shown = programme.find("previously-shown") is not None
        xml_has_live_tag = programme.find("live") is not None
        matchup_key = extract_matchup_key(title, subtitle)
        is_ppv = infer_is_ppv(raw_channel_id, channel_names.get(raw_channel_id, ""), title, subtitle, description, categories)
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
        add_program(programs_by_channel, channel_id, program)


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


def build_country_payload(
    country_code: str,
    guides: list[LocalGuide | RemoteGuide],
    root_dir: Path,
    now: datetime,
    premium_sports_only: bool = False,
    premium_sports_ids: set[str] | None = None,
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

    rows = []
    for channel_id, channel in channels.items():
        programs = program_window(programs_by_channel.get(channel_id, []), now)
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

    index = []
    for country_code, guides in GUIDES.items():
        payload = build_country_payload(country_code, guides, ROOT, now, premium_sports_ids=premium_sports_ids[country_code])
        out = WEB_DATA_DIR / f"{country_code}.json"
        write_json(out, payload)

        premium_payload = build_country_payload(
            country_code,
            PREMIUM_SPORTS_GUIDES[country_code],
            ROOT,
            now,
            premium_sports_only=True,
            premium_sports_ids=premium_sports_ids[country_code],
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
