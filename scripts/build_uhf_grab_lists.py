#!/usr/bin/env python3
"""Build iptv-org grabber channel lists for OK UHF mappings.

The output files are named custom-uhf-<country>-<site>.channels.xml so the
existing scripts/refresh_epg.py job automatically picks them up and refreshes
fresh XMLTV snapshots into data/normalized/guide-uhf-*.xml.
"""

from __future__ import annotations

import csv
import json
import re
from collections import Counter, defaultdict
from pathlib import Path
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
MAPPING_CSV = ROOT / "data" / "uhf-channel-mapping.csv"
IPTV_ORG_DIR = ROOT / "data" / "sources" / "iptv-org"
OUT_PLAN = ROOT / "data" / "uhf" / "grab-plan.json"

PREFERRED_SITES = {
    "FR": ["tv.sfr.fr", "canalplus.com"],
    "ES": ["movistarplus.es", "orangetv.orange.es", "programacion-tv.elpais.com", "gatotv.com"],
    "UK": ["sky.com", "virgintvgo.virginmedia.com"],
    "CA": ["tvpassport.com", "tvhebdo.com", "tvtv.us", "ontvtonight.com"],
    "US": ["tvpassport.com", "tvtv.us", "tvguide.com"],
}

FR_CANALPLUS_PREFERRED_CHANNELS = {
    "CanalPlus.fr",
    "CanalPlusFoot.fr",
    "CanalPlusSport.fr",
    "CanalPlusSport360.fr",
    "CanalPlusPremierLeague.fr",
    *[f"CanalPlusLive{n}.fr" for n in range(1, 20)],
    "beINSports1.fr",
    "beINSports2.fr",
    "beINSports3.fr",
    *[f"beINSportsMax{n}.fr" for n in range(4, 11)],
    "Eurosport1.fr",
    "Eurosport2.fr",
    "GolfPlus.fr",
    "InfosportPlus.fr",
    "LEquipe.fr",
    "RMCSport1.fr",
    "RMCSport2.fr",
    "RMCSport3.fr",
    "RMCSport4.fr",
}


def _sup(site: str, channel: str, site_id: str, site_name: str, lang: str, feed: str = "") -> dict:
    entry = {
        "site": site,
        "channel": channel,
        "site_id": site_id,
        "site_name": site_name,
        "lang": lang,
        "_supplemental": True,
    }
    if feed:
        entry["feed"] = feed
    return entry


SUPPLEMENTAL_GUIDE_MAPPINGS: dict[str, list[dict]] = {
    "FR": [
        _sup("canalplus.com", "beINSports1.fr", "381", "beIN SPORTS 1", "fr"),
        _sup("canalplus.com", "beINSports2.fr", "384", "beIN SPORTS 2", "fr"),
        _sup("canalplus.com", "beINSports3.fr", "516", "beIN SPORTS 3", "fr"),
        _sup("canalplus.com", "beINSportsMax4.fr", "596", "beIN SPORTS MAX 4", "fr"),
        _sup("canalplus.com", "beINSportsMax5.fr", "597", "beIN SPORTS MAX 5", "fr"),
        _sup("canalplus.com", "beINSportsMax6.fr", "598", "beIN SPORTS MAX 6", "fr"),
        _sup("canalplus.com", "beINSportsMax7.fr", "599", "beIN SPORTS MAX 7", "fr"),
        _sup("canalplus.com", "beINSportsMax8.fr", "603", "beIN SPORTS MAX 8", "fr"),
        _sup("canalplus.com", "beINSportsMax9.fr", "604", "beIN SPORTS MAX 9", "fr"),
        _sup("canalplus.com", "beINSportsMax10.fr", "605", "beIN SPORTS MAX 10", "fr"),
        *[_sup("canalplus.com", f"CanalPlusLive{n}.fr", str(1134 + n), f"CANAL+LIVE {n}", "fr") for n in range(1, 20)],
        _sup("canalplus.com", "CanalPlusCinemas.fr", "198", "CANAL+ CINEMA(S)", "fr"),
        _sup("canalplus.com", "CanalPlus.fr", "301", "CANAL+", "fr"),
        _sup("canalplus.com", "CanalPlusFoot.fr", "19", "CANAL+ FOOT", "fr"),
        _sup("canalplus.com", "CanalPlusSport.fr", "574", "CANAL+ SPORT", "fr"),
        _sup("canalplus.com", "CanalPlusSport360.fr", "83", "CANAL+ SPORT 360", "fr"),
        _sup("canalplus.com", "CanalPlusPremierLeague.fr", "815", "CANAL+ PREMIER LEAGUE", "fr"),
        _sup("canalplus.com", "Eurosport1.fr", "101", "Eurosport 1", "fr"),
        _sup("canalplus.com", "Eurosport2.fr", "436", "Eurosport 2", "fr"),
        _sup("canalplus.com", "GolfPlus.fr", "378", "Golf+", "fr"),
        _sup("canalplus.com", "InfosportPlus.fr", "551", "Infosport+", "fr"),
        _sup("canalplus.com", "LEquipe.fr", "451", "L'Équipe", "fr"),
        _sup("canalplus.com", "RMCSport1.fr", "732", "RMC Sport 1", "fr"),
        _sup("canalplus.com", "RMCSport2.fr", "733", "RMC Sport Live 2", "fr"),
        _sup("canalplus.com", "RMCSport3.fr", "734", "RMC Sport Live 3", "fr"),
        _sup("canalplus.com", "RMCSport4.fr", "735", "RMC Sport Live 4", "fr"),
        _sup("tv.sfr.fr", "TV5Monde.fr", "205", "TV5 Monde", "fr"),
        _sup("tv.sfr.fr", "Ligue1Plus1.fr", "4210", "LIGUE 1+", "fr"),
        _sup("tv.sfr.fr", "Ligue1Plus2.fr", "4211", "LIGUE 1+ 2", "fr"),
        _sup("tv.sfr.fr", "Ligue1Plus3.fr", "4212", "LIGUE 1+ 3", "fr"),
        _sup("tv.sfr.fr", "Ligue1Plus4.fr", "4213", "LIGUE 1+ 4", "fr"),
        _sup("tv.sfr.fr", "Ligue1Plus5.fr", "4214", "LIGUE 1+ 5", "fr"),
        _sup("tv.sfr.fr", "Ligue1Plus6.fr", "4219", "LIGUE 1+ 6", "fr"),
        _sup("tv.sfr.fr", "Ligue1Plus7.fr", "4220", "LIGUE 1+ 7", "fr"),
        _sup("tv.sfr.fr", "Ligue1Plus8.fr", "4221", "LIGUE 1+ 8", "fr"),
        _sup("tv.sfr.fr", "Ligue1Plus9.fr", "4222", "LIGUE 1+ 9", "fr"),
        _sup("tv.sfr.fr", "Ligue1Plus10.fr", "4223", "LIGUE 1+ 10", "fr"),
    ],
    "UK": [
        _sup("sky.com", "SkySportsPlus.uk", "3940", "Sky Sports+", "en", "HD"),
        _sup("sky.com", "PremierSports1.uk", "1289", "Premier Sports 1", "en", "HD"),
        _sup("sky.com", "PremierSports2.uk", "1290", "Premier Sports 2", "en", "HD"),
        _sup("sky.com", "TNTSports1.uk", "3625", "TNT Sports 1", "en", "HD"),
        _sup("sky.com", "TNTSports2.uk", "3627", "TNT Sports 2", "en", "HD"),
        _sup("sky.com", "TNTSports3.uk", "3629", "TNT Sports 3", "en", "HD"),
        _sup("sky.com", "TNTSports4.uk", "4040", "TNT Sports 4", "en", "HD"),
        _sup("sky.com", "SkySportsMainEvent.uk", "4002", "Sky Sports Main Event", "en", "HD"),
        _sup("sky.com", "SkySportsPremierLeague.uk", "4010", "Sky Sports Premier League", "en", "HD"),
        _sup("sky.com", "SkySportsFootball.uk", "3939", "Sky Sports Football", "en", "HD"),
        _sup("sky.com", "SkySportsCricket.uk", "4081", "Sky Sports Cricket", "en", "HD"),
        _sup("sky.com", "SkySportsGolf.uk", "4026", "Sky Sports Golf", "en", "HD"),
        _sup("sky.com", "SkySportsF1.uk", "3835", "Sky Sports F1", "en", "HD"),
        _sup("sky.com", "SkySportsTennis.uk", "1284", "Sky Sports Tennis", "en", "HD"),
        _sup("sky.com", "SkySportsNews.uk", "4049", "Sky Sports News", "en", "HD"),
        _sup("sky.com", "SkySportsNFL.uk", "4022", "Sky Sports NFL", "en", "HD"),
        _sup("sky.com", "SkySportsRacing.uk", "4032", "Sky Sports Racing", "en", "UKHD"),
        _sup("sky.com", "SkySportsMix.uk", "4090", "Sky Sports Mix", "en", "HD"),
        _sup("sky.com", "SkySportsBoxOffice.uk", "1035", "Sky Sports Box Office", "en", "HD"),
        _sup("sky.com", "TNTSportsBoxOffice.uk", "1210", "TNT Sports Box Office", "en", "HD"),
        _sup("sky.com", "TNTSportsBoxOffice2.uk", "1099", "TNT Sports Box Office 2", "en", "HD"),
        _sup("sky.com", "BBCOne.uk", "3000", "BBC One Lon HD", "en", "LondonHD"),
        _sup("sky.com", "BBCTwo.uk", "2075", "BBC Two HD", "en", "HD"),
        _sup("sky.com", "BBCFour.uk", "2086", "BBC Four HD", "en", "UKHD"),
        _sup("sky.com", "ITV1.uk", "6504", "ITV1 HD", "en", "LondonHD"),
        _sup("sky.com", "ITV2.uk", "6532", "ITV2 HD", "en", "HD"),
        _sup("sky.com", "ITV3.uk", "6533", "ITV3 HD", "en", "HD"),
        _sup("sky.com", "ITV4.uk", "6534", "ITV4 HD", "en", "HD"),
        _sup("sky.com", "Channel4.uk", "4075", "Channel 4 HD", "en", "UKHD"),
        _sup("sky.com", "Channel5.uk", "4058", "Channel 5 HD", "en", "HD"),
        _sup("sky.com", "SkyNews.uk", "4050", "Sky News HD", "en", "HD"),
        _sup("sky.com", "Dave.uk", "3809", "U&Dave HD", "en", "HD"),
        _sup("sky.com", "E4.uk", "4076", "E4 HD", "en", "UKHD"),
        _sup("sky.com", "RacingTV.uk", "5272", "Racing TV HD", "en", "HD"),
        _sup("sky.com", "MUTV.uk", "1003", "MUTV HD", "en", "HD"),
        _sup("sky.com", "LFCTV.uk", "3845", "LFCTV HD", "en", "HD"),
        _sup("virgintvgo.virginmedia.com", "SkySportsPlus.uk", "1922", "Sky Sports+", "en", "HD"),
        _sup("virgintvgo.virginmedia.com", "PremierSports1.uk", "1761", "Premier Sports 1", "en", "HD"),
        _sup("virgintvgo.virginmedia.com", "PremierSports2.uk", "1961", "Premier Sports 2", "en", "HD"),
        _sup("virgintvgo.virginmedia.com", "PremierSportsRugby.uk", "2365", "Premier Sports Rugby", "en", "HD"),
        _sup("virgintvgo.virginmedia.com", "SkySportsMainEvent.uk", "1520", "Sky Sports Main Event HD", "en", "HD"),
        _sup("virgintvgo.virginmedia.com", "SkySportsPremierLeague.uk", "1787", "Sky Sports PL HD", "en", "HD"),
        _sup("virgintvgo.virginmedia.com", "SkySportsFootball.uk", "1924", "Sky Sports Football HD", "en", "HD"),
        _sup("virgintvgo.virginmedia.com", "SkySportsCricket.uk", "1521", "Sky Sports Cricket HD", "en", "HD"),
        _sup("virgintvgo.virginmedia.com", "SkySportsGolf.uk", "1770", "Sky Sports Golf HD", "en", "HD"),
        _sup("virgintvgo.virginmedia.com", "SkySportsF1.uk", "1771", "Sky Sports F1 HD", "en", "HD"),
        _sup("virgintvgo.virginmedia.com", "SkySportsTennis.uk", "2327", "Sky Sports Tennis HD", "en", "HD"),
        _sup("virgintvgo.virginmedia.com", "SkySportsNews.uk", "1802", "Sky Sports News HD", "en", "HD"),
        _sup("virgintvgo.virginmedia.com", "SkySportsNFL.uk", "1769", "Sky Sports NFL HD", "en", "HD"),
        _sup("virgintvgo.virginmedia.com", "SkySportsMix.uk", "1890", "Sky Sports Mix HD", "en", "HD"),
        _sup("virgintvgo.virginmedia.com", "SkySportsRacing.uk", "329", "Sky Sports Racing HD", "en", "HD"),
        _sup("virgintvgo.virginmedia.com", "TNTSports1.uk", "1744", "TNT Sports 1 HD", "en", "HD"),
        _sup("virgintvgo.virginmedia.com", "TNTSports2.uk", "1745", "TNT Sports 2 HD", "en", "HD"),
        _sup("virgintvgo.virginmedia.com", "TNTSports3.uk", "1837", "TNT Sports 3 HD", "en", "HD"),
        _sup("virgintvgo.virginmedia.com", "TNTSports4.uk", "1405", "TNT Sports 4 HD", "en", "HD"),
        _sup("virgintvgo.virginmedia.com", "TNTSportsUltimate.uk", "1954", "TNT Sports Ultimate", "en", "HD"),
    ],
}

_UK_REGIONAL_TOKENS = (
    "ireland", "wales", "scotland", "northernireland", "channelislands",
    "anglia", "granada", "meridian", "border", "yorkshire", "eastmidlands",
    "westmidlands", "northwest", "northeast", "southwest", "southeast", "west",
)


def safe_site_name(site: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "-", site)


def load_ok_target_ids() -> dict[str, set[str]]:
    targets: dict[str, set[str]] = defaultdict(set)
    with MAPPING_CSV.open(newline="", encoding="utf-8") as infile:
        for row in csv.DictReader(infile):
            if row.get("review") != "ok" or not row.get("target_xmltv_id"):
                continue
            country, raw_id = row["target_xmltv_id"].split(":", 1)
            targets[country].add(raw_id)
    return targets


def load_guide_mappings(country: str) -> dict[str, list[dict]]:
    path = IPTV_ORG_DIR / f"guide-mappings-{country}.json"
    mappings = json.loads(path.read_text(encoding="utf-8"))
    by_channel: dict[str, list[dict]] = defaultdict(list)
    for mapping in mappings:
        if mapping.get("channel"):
            by_channel[mapping["channel"]].append(mapping)
    for mapping in SUPPLEMENTAL_GUIDE_MAPPINGS.get(country, []):
        by_channel[mapping["channel"]].append(mapping)
    return by_channel


def _candidate_rank(country: str, candidate: dict) -> tuple[int, int, int, int, int]:
    feed = str(candidate.get("feed") or "")
    feed_lower = feed.lower()
    site_name = str(candidate.get("site_name") or "")
    channel = str(candidate.get("channel") or "")

    is_supplemental = 1 if candidate.get("_supplemental") else 0
    if country == "UK":
        wanted = {
            "BBCOne.uk": "LondonHD",
            "BBCTwo.uk": "HD",
            "BBCFour.uk": "UKHD",
            "Channel4.uk": "UKHD",
            "ITV1.uk": "LondonHD",
            "SkySportsRacing.uk": "UKHD",
        }.get(channel)
        exact_wanted = 1 if (wanted and feed == wanted) else 0
    elif country == "US":
        exact_wanted = 1 if feed == "East" else 0
    else:
        exact_wanted = 0

    not_plus1 = 1 if ("plus1" not in feed_lower and "+1" not in site_name) else 0
    not_regional = 1 if not any(token in feed_lower for token in _UK_REGIONAL_TOKENS) else 0
    is_hd = 1 if ("hd" in feed_lower or "hd" in site_name.lower()) else 0
    return (is_supplemental, exact_wanted, not_plus1, not_regional, is_hd)


def choose_mapping(country: str, candidates: list[dict]) -> dict | None:
    if not candidates:
        return None
    channel = candidates[0].get("channel") or ""
    if country == "FR" and channel in FR_CANALPLUS_PREFERRED_CHANNELS:
        preferred = ["canalplus.com", "tv.sfr.fr"]
    else:
        preferred = PREFERRED_SITES.get(country, [])

    by_site: dict[str, dict] = {}
    for candidate in candidates:
        site = candidate.get("site")
        if not site:
            continue
        previous = by_site.get(site)
        if previous is None or _candidate_rank(country, candidate) > _candidate_rank(country, previous):
            by_site[site] = candidate

    for site in preferred:
        if site in by_site:
            return by_site[site]
    if country in {"US", "UK", "FR"}:
        return None  # A foreign or non-JSON schedule is not a fallback for these domestic feeds.
    return sorted(candidates, key=lambda item: (item.get("site") or "", item.get("site_name") or ""))[0]


def write_channels_file(country: str, site: str, mappings: list[dict]) -> Path:
    output = IPTV_ORG_DIR / f"custom-uhf-{country}-{safe_site_name(site)}.channels.xml"
    root = ET.Element("channels")
    for mapping in sorted(mappings, key=lambda item: (item.get("site_name") or "", item["channel"])):
        attrs = {
            "site": mapping["site"],
            "site_id": str(mapping["site_id"]),
            "lang": mapping.get("lang") or "en",
            "xmltv_id": mapping["channel"],
        }
        if mapping.get("feed"):
            attrs["feed"] = str(mapping["feed"])
        element = ET.SubElement(root, "channel", attrs)
        element.text = mapping.get("site_name") or mapping["channel"]
    ET.indent(root, space="  ")
    tree = ET.ElementTree(root)
    output.parent.mkdir(parents=True, exist_ok=True)
    tree.write(output, encoding="utf-8", xml_declaration=True)
    return output


def main() -> int:
    target_ids_by_country = load_ok_target_ids()
    selected_by_site: dict[tuple[str, str], list[dict]] = defaultdict(list)
    missing = []
    for country, raw_ids in sorted(target_ids_by_country.items()):
        guide_mappings = load_guide_mappings(country)
        for raw_id in sorted(raw_ids):
            selected = choose_mapping(country, guide_mappings.get(raw_id, []))
            if not selected:
                missing.append(f"{country}:{raw_id}")
                continue
            selected_by_site[(country, selected["site"])].append(selected)

    written = []
    for (country, site), mappings in sorted(selected_by_site.items()):
        path = write_channels_file(country, site, mappings)
        written.append({"country": country, "site": site, "path": str(path.relative_to(ROOT)), "channels": len(mappings)})

    plan = {
        "mappingCsv": str(MAPPING_CSV.relative_to(ROOT)),
        "outputPattern": "data/sources/iptv-org/custom-uhf-<country>-<site>.channels.xml",
        "refreshScript": "python3 scripts/refresh_epg.py",
        "okUniqueTargets": sum(len(values) for values in target_ids_by_country.values()),
        "writtenFiles": written,
        "channelsByCountry": dict(Counter(item["country"] for item in written for _ in range(item["channels"]))),
        "missingGuideMappings": missing,
    }
    OUT_PLAN.parent.mkdir(parents=True, exist_ok=True)
    OUT_PLAN.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(plan, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
