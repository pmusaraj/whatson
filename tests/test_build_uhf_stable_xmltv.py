import gzip
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree as ET

from scripts import build_uhf_custom_xmltv as exporter
from scripts.build_uhf_custom_xmltv import (
    build_channel_aliases,
    build_sports_stable_xmltv,
    build_stable_xmltv,
    is_sports_mapping_row,
    write_outputs,
)


class StableXmltvTest(unittest.TestCase):
    def test_playlist_variants_share_stable_schedule_and_keep_name_aliases(self):
        root = ET.fromstring('''<tv>
          <channel id="uhf:1"><display-name>Canada- TSN 1</display-name><display-name>CA</display-name></channel>
          <channel id="uhf:99"><display-name>TSN1 HD</display-name><display-name>CA</display-name></channel>
          <programme channel="uhf:1" start="20260915170000 +0000" stop="20260915180000 +0000"><title>Sports</title></programme>
          <programme channel="uhf:99" start="20260915170000 +0000" stop="20260915180000 +0000"><title>Sports</title></programme>
        </tv>''')
        rows = [{"custom_xmltv_id": f"uhf:{pk}", "target_xmltv_id": "CA:TSN1.ca", "target_country": "CA"}
                for pk in (1, 99)]
        result = build_stable_xmltv(ET.ElementTree(root), rows).getroot()
        self.assertEqual([c.get("id") for c in result.findall("channel")], ["CA:TSN1.ca"])
        self.assertEqual([n.text for n in result.findall("channel/display-name")], ["Canada- TSN 1", "TSN1 HD"])
        self.assertEqual([p.get("channel") for p in result.findall("programme")], ["CA:TSN1.ca"])
        self.assertEqual(root.find("programme").get("channel"), "uhf:1")

    def test_is_sports_mapping_row_filters_non_sports_and_miscategorized(self):
        self.assertTrue(is_sports_mapping_row({
            "category": "Canada",
            "name": "Canada- TSN 1 HD CA",
            "target_xmltv_id": "CA:TSN1.ca",
            "target_name": "TSN1",
        }))
        self.assertTrue(is_sports_mapping_row({
            "category": "UK",
            "name": "UK- Sky Sports Box Office",
            "target_xmltv_id": "UK:SkySportsBoxOffice.uk",
            "target_name": "Sky Sports Box Office",
        }))
        self.assertFalse(is_sports_mapping_row({
            "category": "French Sports",
            "name": "FR-SP:Euronews",
            "target_xmltv_id": "FR:EuronewsEnglish.fr",
            "target_name": "Euronews English",
        }))
        self.assertFalse(is_sports_mapping_row({
            "category": "French-HD",
            "name": "FR- Canal+Docs",
            "target_xmltv_id": "FR:CanalPlusDocs.fr",
            "target_name": "Canal+ Docs",
        }))
        self.assertFalse(is_sports_mapping_row({
            "category": "Spain",
            "name": "ESP-Movistar Cocina",
            "target_xmltv_id": "ES:CanalCocina.es",
            "target_name": "Canal Cocina",
        }))

    def test_sports_xmltv_and_channel_aliases_export(self):
        root = ET.fromstring('''<tv>
          <channel id="uhf:1"><display-name>Canada- TSN 1</display-name><display-name>CA</display-name></channel>
          <channel id="uhf:2"><display-name>FR-SP:Euronews</display-name><display-name>FR</display-name></channel>
          <programme channel="uhf:1" start="20260915170000 +0000" stop="20260915180000 +0000"><title>NHL Hockey</title></programme>
          <programme channel="uhf:2" start="20260915170000 +0000" stop="20260915180000 +0000"><title>World News</title></programme>
        </tv>''')
        rows = [
            {
                "custom_xmltv_id": "uhf:1",
                "uhf_pk": "1",
                "category": "Canada",
                "name": "Canada- TSN 1 HD CA",
                "target_xmltv_id": "CA:TSN1.ca",
                "target_name": "TSN1",
                "target_country": "CA",
                "review": "ok",
            },
            {
                "custom_xmltv_id": "uhf:1b",
                "uhf_pk": "1b",
                "category": "USA",
                "name": "USA-ESPN-2",
                "target_xmltv_id": "US:ESPN2.us",
                "target_name": "ESPN 2",
                "target_country": "US",
                "review": "ok",
            },
            {
                "custom_xmltv_id": "uhf:2",
                "uhf_pk": "2",
                "category": "French Sports",
                "name": "FR-SP:Euronews",
                "target_xmltv_id": "FR:EuronewsEnglish.fr",
                "target_name": "Euronews English",
                "target_country": "FR",
                "review": "ok",
            },
        ]
        sports_tree = build_sports_stable_xmltv(ET.ElementTree(root), rows).getroot()
        self.assertEqual([c.get("id") for c in sports_tree.findall("channel")], ["CA:TSN1.ca"])
        self.assertEqual([p.get("channel") for p in sports_tree.findall("programme")], ["CA:TSN1.ca"])

        aliases = build_channel_aliases(rows, "2026-09-15T12:00:00Z")
        self.assertEqual(aliases["entryCount"], 3)
        by_alias = {entry["alias"]: entry for entry in aliases["aliases"]}
        self.assertEqual(by_alias["Canada- TSN 1 HD CA"]["canonicalNetworkId"], "tsn_1_ca")
        self.assertEqual(by_alias["Canada- TSN 1 HD CA"]["normalizedAlias"], "tsn 1")
        self.assertTrue(by_alias["Canada- TSN 1 HD CA"]["isSports"])
        self.assertEqual(by_alias["USA-ESPN-2"]["normalizedAlias"], "espn 2")
        self.assertEqual(by_alias["USA-ESPN-2"]["canonicalNetworkId"], "espn2_us")
        self.assertFalse(by_alias["FR-SP:Euronews"]["isSports"])

        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "uhf"
            out_dir.mkdir(parents=True)
            (out_dir / "epg.xml").write_text("<tv/>", encoding="utf-8")
            (out_dir / "epg.xml.gz").write_bytes(b"stale")
            (out_dir.parent / "epg.xml").write_text("<tv/>", encoding="utf-8")
            with patch.object(exporter, "OUT_DIR", out_dir):
                summary = {"generatedAt": "2026-09-15T12:00:00Z"}
                write_outputs(ET.ElementTree(root), rows, summary)
            self.assertFalse((out_dir / "epg.xml").exists())
            self.assertFalse((out_dir / "epg.xml.gz").exists())
            self.assertFalse((out_dir.parent / "epg.xml").exists())
            self.assertTrue((out_dir / "epg-stable.xml").exists())
            self.assertTrue((out_dir / "epg-stable.xml.gz").exists())
            self.assertTrue((out_dir / "epg-sports.xml").exists())
            self.assertTrue((out_dir / "epg-sports.xml.gz").exists())
            self.assertTrue((out_dir / "channel-aliases.json").exists())
            with gzip.open(out_dir / "epg-sports.xml.gz", "rb") as gz:
                gz_root = ET.parse(gz).getroot()
            self.assertEqual([c.get("id") for c in gz_root.findall("channel")], ["CA:TSN1.ca"])
            saved_summary = json.loads((out_dir / "summary.json").read_text(encoding="utf-8"))
            self.assertTrue(saved_summary["outputXml"].endswith("epg-stable.xml"))
            self.assertTrue(saved_summary["outputGzip"].endswith("epg-stable.xml.gz"))
            self.assertEqual(saved_summary["stableChannels"], 2)
            self.assertEqual(saved_summary["stableProgrammes"], 2)
            self.assertEqual(saved_summary["sportsChannels"], 1)
            self.assertEqual(saved_summary["sportsProgrammes"], 1)
            self.assertEqual(saved_summary["channelAliasCount"], 3)


if __name__ == "__main__":
    unittest.main()
