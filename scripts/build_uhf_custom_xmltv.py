#!/usr/bin/env python3
"""Build a UHF/XTream-specific XMLTV export from approved channel mappings.

This script is intentionally data-driven:

1. Refresh the targeted UHF XMLTV snapshots under data/normalized/guide-uhf-*.xml.
2. Rebuild data/uhf-channel-mapping.csv if the UHF channel list changed.
3. Run this script to emit an XMLTV file containing only rows marked `ok`.

Each UHF channel gets its own stable XMLTV channel id: `uhf:<uhf_pk>`.
That avoids collisions when several IPTV playlist rows map to the same guide
channel, and gives us a deterministic ID to write back into an M3U later.
"""

from __future__ import annotations

import csv
import gzip
import json
import sys
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from xml.etree import ElementTree as ET
import re

try:
    from build_web_data import canonical_network_id, is_premium_sports_channel
    from xmltv_utils import is_short_programme
except ModuleNotFoundError:
    from scripts.build_web_data import canonical_network_id, is_premium_sports_channel
    from scripts.xmltv_utils import is_short_programme

ROOT = Path(__file__).resolve().parents[1]
MAPPING_CSV = ROOT / "data" / "uhf-channel-mapping.csv"
NORMALIZED_DIR = ROOT / "data" / "normalized"
OUT_DIR = ROOT / "web" / "data" / "uhf"
OUT_STABLE_XML = OUT_DIR / "epg-stable.xml"
OUT_STABLE_GZ = OUT_DIR / "epg-stable.xml.gz"
OUT_SPORTS_XML = OUT_DIR / "epg-sports.xml"
OUT_SPORTS_GZ = OUT_DIR / "epg-sports.xml.gz"
OUT_ALIASES_JSON = OUT_DIR / "channel-aliases.json"
OUT_CHANNELS_CSV = OUT_DIR / "channels.csv"
OUT_CHANNELS_JSON = OUT_DIR / "channels.json"
OUT_SUMMARY_JSON = OUT_DIR / "summary.json"

SPORTS_MAPPING_NAME_RE = re.compile(
    r"\b(?:equidia|automoto|l[' ]?equipe|golf\+?|golf\s*channel|combat|fight|ufc|"
    r"sky\s*sports?\s*box\s*office|tnt\s*sports?\s*box\s*office|dazn\s*ppv|\bppv\b|"
    r"sports?|nba|nfl|nhl|mlb|mls|f\s*1|tennis|padel|racing)\b",
    re.I,
)
_NON_SPORTS_EXCLUSION_RE = re.compile(
    r"(?:canal\s*(?:\+|plus)?\s*(?:kids|cin[eé]mas?|docs|family|series|s[eé]ries|grand\s*[eé]cran|box\s*office)|"
    r"canalplus(?:kids|cinemas?|docs|family|series|grandecran|boxoffice)|"
    r"(?:accion|cine(?:\s*espanol)?|cocina|comedia|decasa|drama|estrenos|series)\s*(?:por\s*movistar)?|"
    r"movistar\s+(?:accion|cine|cocina|comedia|decasa|drama|estrenos|series)|"
    r"\beuronews\b|\bchasse\b)",
    re.I,
)
_ALIAS_PREFIX_RE = re.compile(
    r"^\s*[\[\(]?([A-Za-z]{2,14})[\]\)]?\s*[:\|\-–—/]+\s*(.+)$"
)
_ALIAS_COUNTRY_PREFIXES = {
    "us", "usa", "united states", "uk", "gb", "gbr", "united kingdom",
    "ca", "can", "canada", "fr", "fra", "france", "french",
    "es", "esp", "sp", "spain", "espana", "pt", "prt", "portugal",
    "de", "deu", "ger", "germany", "dach",
}
_ALIAS_SECONDARY_TAGS = {
    "sp", "sport", "sports", "fr", "en", "uk", "us", "ca", "pt", "de", "es",
    "hd", "fhd", "uhd", "sd", "tv", "vip", "raw", "live", "ppv",
}
_ALIAS_NOISE_TOKENS = {
    "uhd", "4k", "2160p", "fhd", "1080p", "1080i", "hd", "720p", "sd", "480p",
    "60fps", "50fps", "30fps", "fps", "raw", "hevc", "h265", "h264",
    "vip", "backup", "bk", "hq", "low", "ultra",
    "v1", "v2", "v3", "v4", "hd1", "hd2", "fhd1",
}
_ALIAS_TRAILING_COUNTRY_TOKENS = {
    "us", "usa", "uk", "gb", "ca", "can", "qc", "fr", "es", "esp", "sp", "pt", "de", "ger",
}

CHANNEL_FIELDS = [
    "custom_xmltv_id",
    "uhf_pk",
    "category",
    "name",
    "target_xmltv_id",
    "target_name",
    "target_country",
    "target_guide_sites",
    "source_epg_channel_id",
    "logo_url",
]


def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def add_text(parent: ET.Element, tag: str, value: str | None, **attrs: str) -> ET.Element | None:
    if not value:
        return None
    child = ET.SubElement(parent, tag, attrs)
    child.text = value
    return child


def copy_child_texts(source: ET.Element, dest: ET.Element, tag: str) -> None:
    for child in source.findall(tag):
        if child.text:
            add_text(dest, tag, child.text, **child.attrib)


def add_display_name(channel: ET.Element, value: str | None, seen: set[str]) -> None:
    if not value:
        return
    normalized = re.sub(r"\s+", " ", value).strip().casefold()
    if not normalized or normalized in seen:
        return
    seen.add(normalized)
    add_text(channel, "display-name", value)


def copy_programme(source_programme: ET.Element, custom_channel_id: str) -> ET.Element:
    attrs = dict(source_programme.attrib)
    attrs["channel"] = custom_channel_id
    copied = ET.Element("programme", attrs)
    # Preserve normal XMLTV metadata used by the app and other guide clients.
    for child in list(source_programme):
        copied.append(copy_element(child))
    return copied


def copy_element(element: ET.Element) -> ET.Element:
    copied = ET.Element(element.tag, dict(element.attrib))
    copied.text = element.text
    copied.tail = element.tail
    for child in list(element):
        copied.append(copy_element(child))
    return copied


def load_ok_mappings() -> list[dict[str, str]]:
    if not MAPPING_CSV.exists():
        raise FileNotFoundError(f"Missing mapping CSV: {MAPPING_CSV}")
    with MAPPING_CSV.open(newline="", encoding="utf-8") as infile:
        rows = [row for row in csv.DictReader(infile) if row.get("review") == "ok" and row.get("target_xmltv_id")]
    for row in rows:
        row["custom_xmltv_id"] = f"uhf:{row['uhf_pk']}"
    rows.sort(key=lambda row: (row["target_country"], row["category"], row["name"], row["uhf_pk"]))
    return rows


def source_xml_files() -> list[Path]:
    files = sorted(NORMALIZED_DIR.glob("guide-uhf-*.xml"))
    # Old snapshots remain available for debugging but must not override the
    # source currently selected for FR/US/UK channels after a source switch.
    plan_path = ROOT / "data" / "uhf" / "grab-plan.json"
    if plan_path.exists():
        active = {"guide-" + Path(item["path"]).name.removeprefix("custom-").removesuffix(".channels.xml") + ".xml"
                  for item in json.loads(plan_path.read_text())["writtenFiles"]}
        files = [path for path in files if not path.name.startswith(("guide-uhf-US-", "guide-uhf-UK-", "guide-uhf-FR-"))
                 or path.name in active]
    if not files:
        raise FileNotFoundError(f"Missing source XMLTV: no {NORMALIZED_DIR}/guide-uhf-*.xml")
    return files


def target_id_for_source_channel(path: Path, raw_id: str) -> str:
    if ":" in raw_id:
        return raw_id
    match = re.match(r"guide-uhf-([A-Z]+)-", path.name)
    if match:
        return f"{match.group(1)}:{raw_id}"
    # Fallback for malformed/legacy inputs.
    return raw_id


def source_epg_indexes() -> tuple[dict[str, ET.Element], dict[str, list[ET.Element]], list[str]]:
    channels: dict[str, ET.Element] = {}
    programmes_by_channel: dict[str, list[ET.Element]] = defaultdict(list)
    seen_programmes: set[tuple[str, str, str, str]] = set()
    source_files = source_xml_files()

    for source_file in source_files:
        root = ET.parse(source_file).getroot()
        for channel in root.findall("channel"):
            raw_id = channel.attrib["id"]
            target_id = target_id_for_source_channel(source_file, raw_id)
            if target_id not in channels:
                copied = copy_element(channel)
                copied.attrib["id"] = target_id
                channels[target_id] = copied
        for programme in root.findall("programme"):
            if is_short_programme(programme):
                continue
            raw_channel_id = programme.attrib["channel"]
            target_id = target_id_for_source_channel(source_file, raw_channel_id)
            key = (
                target_id,
                programme.attrib.get("start", ""),
                programme.attrib.get("stop", ""),
                (programme.findtext("title") or ""),
            )
            if key in seen_programmes:
                continue
            seen_programmes.add(key)
            copied = copy_element(programme)
            copied.attrib["channel"] = target_id
            programmes_by_channel[target_id].append(copied)

    source_names = [str(path.relative_to(ROOT)) for path in source_files]
    return channels, dict(programmes_by_channel), source_names


def build_xmltv(rows: list[dict[str, str]]) -> tuple[ET.ElementTree, dict]:
    source_channels, source_programmes, source_files = source_epg_indexes()
    generated_at = now_utc()
    tv = ET.Element(
        "tv",
        {
            "generator-info-name": "heywhatson.tv UHF custom XMLTV",
            "generator-info-url": "https://heywhatson.tv",
            "source-info-name": "UHF OK mappings over targeted guide snapshots",
            "date": generated_at,
        },
    )
    tv.append(ET.Comment(f" Generated from {MAPPING_CSV.relative_to(ROOT)} and targeted guide-uhf snapshots at {generated_at} "))

    included_rows = []
    missing_source_targets = []
    missing_programme_targets = []
    programme_count = 0

    for row in rows:
        target_id = row["target_xmltv_id"]
        source_channel = source_channels.get(target_id)
        programmes = source_programmes.get(target_id, [])
        if source_channel is None:
            missing_source_targets.append(target_id)
            continue
        if not programmes:
            missing_programme_targets.append(target_id)
            continue

        channel = ET.SubElement(tv, "channel", {"id": row["custom_xmltv_id"]})
        display_names: set[str] = set()
        add_display_name(channel, row["name"], display_names)
        add_display_name(channel, row["target_name"], display_names)
        for display_name in source_channel.findall("display-name"):
            add_display_name(channel, display_name.text, display_names)
        add_display_name(channel, row["target_country"], display_names)
        logo = row.get("logo_url")
        if not logo:
            source_icon = source_channel.find("icon")
            logo = source_icon.attrib.get("src") if source_icon is not None else ""
        if logo:
            ET.SubElement(channel, "icon", {"src": logo})

        for programme in programmes:
            tv.append(copy_programme(programme, row["custom_xmltv_id"]))
            programme_count += 1
        included_rows.append(row)

    ET.indent(tv, space="  ")
    summary = {
        "generatedAt": generated_at,
        "mappingCsv": str(MAPPING_CSV.relative_to(ROOT)),
        "sourceXmlFiles": source_files,
        "outputXml": _display_path(OUT_STABLE_XML),
        "outputGzip": _display_path(OUT_STABLE_GZ),
        "okMappingRows": len(rows),
        "includedChannels": len(included_rows),
        "programmes": programme_count,
        "missingCurrentSourceTargets": len(set(missing_source_targets)),
        "missingProgrammeTargets": len(set(missing_programme_targets)),
        "includedByCategory": dict(Counter(row["category"] for row in included_rows)),
        "includedByCountry": dict(Counter(row["target_country"] for row in included_rows)),
        "duplicateTargetMappings": {
            target_id: count
            for target_id, count in Counter(row["target_xmltv_id"] for row in included_rows).items()
            if count > 1
        },
        "missingSourceTargetSamples": sorted(set(missing_source_targets))[:50],
        "missingProgrammeTargetSamples": sorted(set(missing_programme_targets))[:50],
    }
    return ET.ElementTree(tv), summary


def _display_path(path: Path) -> str:
    try:
        return str(path.relative_to(ROOT))
    except ValueError:
        return str(path)


def is_sports_mapping_row(row: dict[str, str]) -> bool:
    """Return True if a UHF mapping row represents a sports/PPV channel by name or target ID."""
    target_id = (row.get("target_xmltv_id") or "").strip()
    target_name = (row.get("target_name") or "").strip()
    name = (row.get("name") or "").strip()
    combined = f"{target_id} {target_name} {name}"
    if _NON_SPORTS_EXCLUSION_RE.search(combined):
        return False
    if is_premium_sports_channel(target_id, target_name, set()):
        return True
    if is_premium_sports_channel(target_id, name, set()):
        return True
    if SPORTS_MAPPING_NAME_RE.search(combined):
        return True
    return False


def _normalize_alias_name(name: str) -> str:
    working = name.strip()
    compound = re.match(
        r"^\s*[\[\(]?([A-Za-z]{2,14})[\-\s_]([A-Za-z]{2,6})[\]\)]?\s*[:\|\-–—/]+\s*(.+)$",
        working,
    )
    if compound and compound.group(1).lower() in _ALIAS_COUNTRY_PREFIXES and compound.group(2).lower() in _ALIAS_SECONDARY_TAGS:
        working = compound.group(3).strip()
    else:
        simple = _ALIAS_PREFIX_RE.match(working)
        if simple and simple.group(1).lower() in _ALIAS_COUNTRY_PREFIXES:
            working = simple.group(2).strip()

    folded = "".join(
        ch for ch in unicodedata.normalize("NFKD", working) if not unicodedata.combining(ch)
    ).lower()
    folded = folded.replace("+", " plus ").replace("&", " and ")
    spaced = []
    prev_space = True
    for ch in folded:
        if ch.isalnum():
            if spaced and not prev_space and spaced[-1].isdigit() != ch.isdigit():
                spaced.append(" ")
            spaced.append(ch)
            prev_space = False
        elif not prev_space:
            spaced.append(" ")
            prev_space = True
    tokens = [tok for tok in "".join(spaced).split() if tok not in _ALIAS_NOISE_TOKENS]
    while len(tokens) >= 3 and tokens[-2] == "v" and tokens[-1].isdigit():
        tokens = tokens[:-2]
    while len(tokens) > 1 and tokens[-1] in _ALIAS_TRAILING_COUNTRY_TOKENS:
        tokens.pop()
    return " ".join(tokens)


def build_channel_aliases(rows: list[dict[str, str]], generated_at: str) -> dict:
    """Export curated IPTV provider channel aliases mapped to canonical targets."""
    entries: list[dict] = []
    seen: set[tuple[str, str, str]] = set()
    for row in rows:
        if row.get("review") not in (None, "", "ok"):
            continue
        target_xmltv_id = (row.get("target_xmltv_id") or "").strip()
        if not target_xmltv_id:
            continue
        alias = (row.get("name") or "").strip()
        country = (row.get("target_country") or "").strip().upper()
        target_name = (row.get("target_name") or "").strip()
        if not alias:
            continue
        dedupe_key = (country, alias.casefold(), target_xmltv_id)
        if dedupe_key in seen:
            continue
        seen.add(dedupe_key)

        canon = canonical_network_id(target_xmltv_id, target_name, country) or canonical_network_id(
            target_xmltv_id, alias, country
        )
        entry: dict[str, object] = {
            "alias": alias,
            "normalizedAlias": _normalize_alias_name(alias),
            "country": country,
            "targetXmltvId": target_xmltv_id,
            "targetName": target_name,
            "isSports": is_sports_mapping_row(row),
        }
        if canon:
            entry["canonicalNetworkId"] = canon
        entries.append(entry)

    entries.sort(key=lambda item: (str(item["country"]), str(item["targetXmltvId"]), str(item["alias"]).casefold()))
    return {
        "generatedAt": generated_at,
        "version": 1,
        "entryCount": len(entries),
        "aliases": entries,
    }


def build_sports_stable_xmltv(tree: ET.ElementTree, rows: list[dict[str, str]]) -> ET.ElementTree:
    """Filter a UHF XMLTV tree to sports/PPV channels and normalize to stable IDs."""
    source = tree.getroot()
    sports_rows = [row for row in rows if is_sports_mapping_row(row)]
    allowed_ids = {row["custom_xmltv_id"] for row in sports_rows}
    filtered = ET.Element("tv", dict(source.attrib))
    for channel in source.findall("channel"):
        if channel.attrib.get("id") in allowed_ids:
            filtered.append(copy_element(channel))
    for programme in source.findall("programme"):
        if programme.attrib.get("channel") in allowed_ids:
            filtered.append(copy_element(programme))
    return build_stable_xmltv(ET.ElementTree(filtered), sports_rows)


def write_outputs(tree: ET.ElementTree, rows: list[dict[str, str]], summary: dict) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out_stable_xml = OUT_DIR / "epg-stable.xml"
    out_stable_gz = OUT_DIR / "epg-stable.xml.gz"
    out_channels_csv = OUT_DIR / "channels.csv"
    out_channels_json = OUT_DIR / "channels.json"
    out_summary_json = OUT_DIR / "summary.json"
    out_sports_xml = OUT_DIR / "epg-sports.xml"
    out_sports_gz = OUT_DIR / "epg-sports.xml.gz"
    out_aliases_json = OUT_DIR / "channel-aliases.json"

    # Remove retired legacy per-row XMLTV files so cached CI restores cannot re-ship them.
    (OUT_DIR / "epg.xml").unlink(missing_ok=True)
    (OUT_DIR / "epg.xml.gz").unlink(missing_ok=True)

    # The channel list is the rebuildable join table: UHF row -> custom XMLTV id -> source guide id.
    included_custom_ids = {
        channel.attrib["id"]
        for channel in tree.getroot().findall("channel")
    }
    included_rows = [row for row in rows if row["custom_xmltv_id"] in included_custom_ids]
    with out_channels_csv.open("w", newline="", encoding="utf-8") as outfile:
        writer = csv.DictWriter(outfile, fieldnames=CHANNEL_FIELDS)
        writer.writeheader()
        writer.writerows([{field: row.get(field, "") for field in CHANNEL_FIELDS} for row in included_rows])
    out_channels_json.write_text(json.dumps(included_rows, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # Stable IDs are independent of UHF's database primary keys, which change
    # after a playlist is imported again.
    stable = build_stable_xmltv(tree, included_rows)
    stable.write(out_stable_xml, encoding="utf-8", xml_declaration=True)
    with out_stable_gz.open("wb") as raw_file:
        with gzip.GzipFile(filename="", mode="wb", fileobj=raw_file, mtime=0) as gzip_file:
            stable.write(gzip_file, encoding="utf-8", xml_declaration=True)
    # Older UHF manual selections still refer to this provider URL.
    stable.write(OUT_DIR.parent / "epg.xml", encoding="utf-8", xml_declaration=True)

    sports_stable = build_sports_stable_xmltv(tree, included_rows)
    sports_stable.write(out_sports_xml, encoding="utf-8", xml_declaration=True)
    with out_sports_gz.open("wb") as raw_file:
        with gzip.GzipFile(filename="", mode="wb", fileobj=raw_file, mtime=0) as gzip_file:
            sports_stable.write(gzip_file, encoding="utf-8", xml_declaration=True)

    aliases_payload = build_channel_aliases(rows, summary.get("generatedAt") or now_utc())
    out_aliases_json.write_text(json.dumps(aliases_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    stable_root = stable.getroot()
    sports_root = sports_stable.getroot()
    summary["outputXml"] = _display_path(out_stable_xml)
    summary["outputGzip"] = _display_path(out_stable_gz)
    summary["stableChannels"] = len(stable_root.findall("channel"))
    summary["stableProgrammes"] = len(stable_root.findall("programme"))
    summary["sportsOutputXml"] = _display_path(out_sports_xml)
    summary["sportsOutputGzip"] = _display_path(out_sports_gz)
    summary["sportsChannels"] = len(sports_root.findall("channel"))
    summary["sportsProgrammes"] = len(sports_root.findall("programme"))
    summary["channelAliasesJson"] = _display_path(out_aliases_json)
    summary["channelAliasCount"] = aliases_payload["entryCount"]
    out_summary_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def build_stable_xmltv(tree: ET.ElementTree, rows: list[dict[str, str]]) -> ET.ElementTree:
    source = tree.getroot()
    tv = ET.Element("tv", dict(source.attrib))
    mappings = {row["custom_xmltv_id"]: row for row in rows}
    channels: dict[str, ET.Element] = {}
    names: dict[str, set[str]] = defaultdict(set)
    selected_source: dict[str, str] = {}
    for channel in source.findall("channel"):
        row = mappings[channel.attrib["id"]]
        target = row["target_xmltv_id"]
        if target not in channels:
            channels[target] = ET.SubElement(tv, "channel", {"id": target})
            selected_source[target] = channel.attrib["id"]
        for alias in channel.findall("display-name"):
            # A country code is not a channel name and creates ambiguous aliases.
            if alias.text != row["target_country"]:
                add_display_name(channels[target], alias.text, names[target])
    source_channels = {channel.attrib["id"]: channel for channel in source.findall("channel")}
    for target, channel in channels.items():
        for icon in source_channels[selected_source[target]].findall("icon"):
            channel.append(copy_element(icon))
    for programme in source.findall("programme"):
        source_id = programme.attrib["channel"]
        target = mappings[source_id]["target_xmltv_id"]
        if selected_source[target] == source_id:
            tv.append(copy_programme(programme, target))
    ET.indent(tv, space="  ")
    return ET.ElementTree(tv)


def main() -> int:
    rows = load_ok_mappings()
    tree, summary = build_xmltv(rows)
    write_outputs(tree, rows, summary)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
