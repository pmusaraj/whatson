#!/usr/bin/env python3
"""Refresh only the UHF/XTream custom EPG snapshots and export."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from xml.etree import ElementTree as ET

try:
    from refresh_epg import run
except ModuleNotFoundError:
    from scripts.refresh_epg import run

ROOT = Path(__file__).resolve().parents[1]
EPG_DIR = ROOT / ".cache" / "epg"
SOURCES_DIR = ROOT / "data" / "sources" / "iptv-org"
NORMALIZED_DIR = ROOT / "data" / "normalized"
DAYS_TO_GRAB = 4
START_DATE_OFFSET_DAYS = 1
GRAB_TIMEOUT_SECONDS = 120


def guide_output_for_channels_file(channels_file: Path) -> Path:
    stem = channels_file.name.removesuffix(".channels.xml")
    if not stem.startswith("custom-"):
        raise ValueError(f"Unexpected channels file name: {channels_file.name}")
    return NORMALIZED_DIR / f"guide-{stem.removeprefix('custom-')}.xml"


def is_python_grabber(channels_file: Path) -> bool:
    return channels_file.name.endswith(
        (
            "-orangetv.orange.es.channels.xml",
            "-tv.sfr.fr.channels.xml",
            "-movistarplus.es.channels.xml",
            "-virgintvgo.virginmedia.com.channels.xml",
            "-sky.com.channels.xml",
            "-canalplus.com.channels.xml",
        )
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--countries", nargs="+", help="Refresh only these country codes, e.g. CA ES")
    args = parser.parse_args(argv)
    NORMALIZED_DIR.mkdir(parents=True, exist_ok=True)

    run(["python3", "scripts/build_uhf_grab_lists.py"])

    channels_files = sorted(SOURCES_DIR.glob("custom-uhf-*.channels.xml"))
    plan_path = ROOT / "data" / "uhf" / "grab-plan.json"
    if SOURCES_DIR == ROOT / "data" / "sources" / "iptv-org" and plan_path.exists():
        active = {Path(item["path"]).name for item in json.loads(plan_path.read_text())["writtenFiles"]}
        channels_files = [path for path in channels_files if path.name in active]
    if args.countries:
        countries = {country.upper() for country in args.countries}
        channels_files = [path for path in channels_files if path.name.split("-")[2] in countries]
    if not channels_files:
        raise SystemExit(f"No custom-uhf channel XML files found under {SOURCES_DIR}")
    if any(not is_python_grabber(path) for path in channels_files) and not EPG_DIR.exists():
        raise SystemExit(f"Missing iptv-org EPG checkout: {EPG_DIR}")

    start_date = (datetime.now(timezone.utc) - timedelta(days=START_DATE_OFFSET_DAYS)).date().isoformat()
    env = os.environ.copy()
    env["CURR_DATE"] = start_date

    print(
        f"Refreshing {len(channels_files)} UHF EPG channel files from CURR_DATE={start_date} for {DAYS_TO_GRAB} days",
        flush=True,
    )

    failures: list[str] = []
    for channels_file in channels_files:
        output_file = guide_output_for_channels_file(channels_file)
        command = [
            "npm",
            "run",
            "grab",
            "--prefix",
            str(EPG_DIR),
            "--",
            "--channels",
            str(channels_file),
            "--output",
            str(output_file),
            "--days",
            str(DAYS_TO_GRAB),
            "--maxConnections",
            "1",
            "--timeout",
            "30000",
        ]
        # Orange returns every channel in each 8-hour segment. Fetch each
        # segment once instead of repeating nested requests for every channel.
        timeout = GRAB_TIMEOUT_SECONDS
        if channels_file.name.endswith("-orangetv.orange.es.channels.xml"):
            command = [
                "python3", "scripts/grab_orange_epg.py",
                "--channels", str(channels_file), "--output", str(output_file),
                "--start-date", start_date, "--days", str(DAYS_TO_GRAB),
            ]
            timeout = 300
        elif channels_file.name.endswith("-tv.sfr.fr.channels.xml"):
            command = [
                "python3", "scripts/grab_sfr_epg.py",
                "--channels", str(channels_file), "--output", str(output_file),
                "--start-date", start_date, "--days", str(DAYS_TO_GRAB),
            ]
            timeout = 300
        elif channels_file.name.endswith("-movistarplus.es.channels.xml"):
            command = [
                "python3", "scripts/grab_movistar_epg.py",
                "--channels", str(channels_file), "--output", str(output_file),
                "--start-date", start_date, "--days", str(DAYS_TO_GRAB),
            ]
            timeout = 900
        elif channels_file.name.endswith("-virgintvgo.virginmedia.com.channels.xml"):
            command = [
                "python3", "scripts/grab_virgin_epg.py",
                "--channels", str(channels_file), "--output", str(output_file),
                "--start-date", start_date, "--days", str(DAYS_TO_GRAB),
            ]
            timeout = 300
        elif channels_file.name.endswith("-sky.com.channels.xml"):
            command = [
                "python3", "scripts/grab_sky_uk_epg.py",
                "--channels", str(channels_file), "--output", str(output_file),
                "--start-date", start_date, "--days", str(DAYS_TO_GRAB),
            ]
            timeout = 180
        elif channels_file.name.endswith("-canalplus.com.channels.xml"):
            command = [
                "python3", "scripts/grab_canalplus_epg.py",
                "--channels", str(channels_file), "--output", str(output_file),
                "--start-date", start_date, "--days", str(DAYS_TO_GRAB),
            ]
            timeout = 300
        elif "-tvpassport.com.channels.xml" in channels_file.name or channels_file.name.startswith(("custom-uhf-CA-", "custom-uhf-FR-")):
            # A source-wide two-minute limit can kill a healthy large batch
            # before the grabber writes any of its results.
            timeout = max(timeout, min(900, len(ET.parse(channels_file).getroot()) * DAYS_TO_GRAB * 10))
        try:
            run(command, env=env, timeout=timeout)
        except subprocess.TimeoutExpired:
            message = f"TIMEOUT after {timeout}s: {channels_file.name}"
            print(message, flush=True)
            failures.append(message)
            output_file.unlink(missing_ok=True)
        except subprocess.CalledProcessError as error:
            message = f"FAILED exit {error.returncode}: {channels_file.name}"
            print(message, flush=True)
            failures.append(message)
            output_file.unlink(missing_ok=True)

    if failures:
        for failure in failures:
            print(f"- {failure}", flush=True)
        print("Skipping failed sources; building from successful snapshots", flush=True)

    run(["python3", "scripts/build_uhf_custom_xmltv.py"])
    run(["python3", "scripts/validate_uhf_xmltv.py"])
    print("UHF EPG refresh complete", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
