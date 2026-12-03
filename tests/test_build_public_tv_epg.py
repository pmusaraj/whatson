import gzip
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from xml.etree import ElementTree as ET

from scripts.build_public_tv_epg import (
    build_from_config,
    build_public_epg_tree,
    extract_source_programmes,
    format_xmltv_utc,
    parse_m3u_metadata,
    parse_xmltv_timestamp,
)


class BuildPublicTvEpgTest(unittest.TestCase):
    def test_parse_xmltv_timestamp_normalizes_offsets_to_utc(self):
        dt_plus = parse_xmltv_timestamp("20261203153000 +0200")
        self.assertEqual(dt_plus, datetime(2026, 12, 3, 13, 30, 0, tzinfo=timezone.utc))
        self.assertEqual(format_xmltv_utc(dt_plus), "20261203133000 +0000")

        dt_minus = parse_xmltv_timestamp("20261203100000-05:00")
        self.assertEqual(dt_minus, datetime(2026, 12, 3, 15, 0, 0, tzinfo=timezone.utc))

        dt_naive = parse_xmltv_timestamp("20261203120000")
        self.assertEqual(dt_naive, datetime(2026, 12, 3, 12, 0, 0, tzinfo=timezone.utc))
        self.assertIsNone(parse_xmltv_timestamp("bad-timestamp"))

    def test_extract_filters_window_and_unrequested_channels(self):
        xml = b"""<?xml version="1.0" encoding="UTF-8"?>
        <tv>
          <channel id="Keep.A"><display-name>Keep A</display-name></channel>
          <channel id="Drop.B"><display-name>Drop B</display-name></channel>
          <programme start="20261203000000 +0000" stop="20261203020000 +0000" channel="Keep.A">
            <title>Too Old</title>
          </programme>
          <programme start="20261203110000 +0000" stop="20261203130000 +0000" channel="Keep.A">
            <title>In Window</title>
            <desc>Live news</desc>
          </programme>
          <programme start="20261203110000 +0000" stop="20261203130000 +0000" channel="Drop.B">
            <title>Unrequested</title>
          </programme>
        </tv>"""
        win_start = datetime(2026, 12, 3, 10, 0, 0, tzinfo=timezone.utc)
        win_end = datetime(2026, 12, 4, 10, 0, 0, tzinfo=timezone.utc)
        res = extract_source_programmes(xml, {"Keep.A"}, win_start, win_end)
        self.assertEqual(list(res.keys()), ["Keep.A"])
        self.assertEqual(len(res["Keep.A"]), 1)
        self.assertEqual(res["Keep.A"][0][2].findtext("title"), "In Window")

    def test_fallback_candidate_dedup_and_tvg_id_rewrite(self):
        win_start = datetime(2026, 12, 3, 0, 0, 0, tzinfo=timezone.utc)
        win_end = datetime(2026, 12, 5, 0, 0, 0, tzinfo=timezone.utc)

        primary_xml = b"""<tv>
          <programme start="20261203120000 +0100" stop="20261203130000 +0100" channel="F24.en">
            <title>World News</title>
          </programme>
          <programme start="20261203120000 +0100" stop="20261203130000 +0100" channel="F24.en">
            <title>World News</title>
          </programme>
        </tv>"""
        fallback_xml = b"""<tv>
          <programme start="20261203120000 +0000" stop="20261203130000 +0000" channel="Backup.id">
            <title>Backup Show</title>
          </programme>
        </tv>"""

        source_data = {
            "s1": extract_source_programmes(primary_xml, {"F24.en"}, win_start, win_end),
            "s2": extract_source_programmes(fallback_xml, {"Backup.id"}, win_start, win_end),
        }
        mapping = {
            "channels": [
                {
                    "tvg_id": "France24.fr@English",
                    "name": "France 24 English",
                    "group": "International",
                    "candidates": [{"source": "s1", "source_id": "F24.en"}],
                },
                {
                    "tvg_id": "FallbackTest.uk",
                    "name": "Fallback Test",
                    "group": "UK",
                    "candidates": [
                        {"source": "s1", "source_id": "Missing.id"},
                        {"source": "s2", "source_id": "Backup.id"},
                    ],
                },
            ]
        }
        m3u_meta = {
            "France24.fr@English": {"name": "France 24 English", "logo": "https://img/f24.png", "group": "International"},
            "FallbackTest.uk": {"name": "Fallback Test", "logo": "", "group": "UK"},
        }

        root, summary = build_public_epg_tree(mapping, m3u_meta, source_data)
        self.assertEqual(summary["channelsWithPrograms"], 2)
        self.assertEqual(summary["totalPrograms"], 2)
        self.assertEqual([c.get("id") for c in root.findall("channel")], ["France24.fr@English", "FallbackTest.uk"])

        f24_progs = [p for p in root.findall("programme") if p.get("channel") == "France24.fr@English"]
        self.assertEqual(len(f24_progs), 1)
        self.assertEqual(f24_progs[0].get("start"), "20261203110000 +0000")

        fb_progs = [p for p in root.findall("programme") if p.get("channel") == "FallbackTest.uk"]
        self.assertEqual(len(fb_progs), 1)
        self.assertEqual(fb_progs[0].findtext("title"), "Backup Show")

    def test_build_from_config_handles_failed_upstream_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            m3u = root / "test.m3u"
            m3u.write_text(
                '#EXTM3U url-tvg="https://example.com/epg.xml.gz"\n'
                '#EXTINF:-1 tvg-id="One.us" tvg-name="One" tvg-logo="https://img/1.png" group-title="USA",One\n'
                "https://example.com/1.m3u8\n",
                encoding="utf-8",
            )
            map_path = root / "map.json"
            map_path.write_text(
                json.dumps(
                    {
                        "sources": {
                            "broken": "https://broken.example/a.xml.gz",
                            "good": "https://good.example/b.xml.gz",
                        },
                        "channels": [
                            {
                                "tvg_id": "One.us",
                                "name": "One",
                                "group": "USA",
                                "candidates": [
                                    {"source": "broken", "source_id": "1"},
                                    {"source": "good", "source_id": "1"},
                                ],
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )

            def fake_fetcher(url: str) -> bytes:
                if "broken" in url:
                    raise OSError("timeout")
                return b"""<tv>
                  <programme start="20261203120000 +0000" stop="20261203130000 +0000" channel="1">
                    <title>Good Live Show</title>
                  </programme>
                </tv>"""

            out_gz = root / "out.xml.gz"
            out_summary = root / "summary.json"
            summary = build_from_config(
                map_path=map_path,
                m3u_path=m3u,
                out_gz=out_gz,
                out_summary=out_summary,
                min_channels=1,
                fetcher=fake_fetcher,
                now_utc=datetime(2026, 12, 3, 12, 0, 0, tzinfo=timezone.utc),
            )
            self.assertEqual(summary["channelsWithPrograms"], 1)
            self.assertFalse(summary["sourcesStatus"]["broken"]["ok"])
            self.assertTrue(summary["sourcesStatus"]["good"]["ok"])
            parsed = ET.fromstring(gzip.decompress(out_gz.read_bytes()))
            self.assertEqual(parsed.findtext("programme/title"), "Good Live Show")

    def test_repo_public_tv_map_matches_m3u_and_sources(self):
        repo_root = Path(__file__).resolve().parent.parent
        m3u_meta = parse_m3u_metadata(repo_root / "data" / "public-tv.m3u")
        mapping = json.loads((repo_root / "data" / "public-tv-epg-map.json").read_text(encoding="utf-8"))

        sources = mapping["sources"]
        seen_ids = set()
        for entry in mapping["channels"]:
            tid = entry["tvg_id"]
            self.assertIn(tid, m3u_meta, f"Mapped tvg_id missing from public-tv.m3u: {tid}")
            self.assertNotIn(tid, seen_ids, f"Duplicate tvg_id in mapping: {tid}")
            seen_ids.add(tid)
            self.assertTrue(entry["candidates"], f"No candidates for {tid}")
            for cand in entry["candidates"]:
                self.assertIn(cand["source"], sources, f"Unknown source {cand['source']} for {tid}")
                self.assertTrue(cand["source_id"], f"Empty source_id for {tid}")


if __name__ == "__main__":
    unittest.main()
