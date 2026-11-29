import io
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree as ET

from scripts import grab_canalplus_epg
from scripts.grab_canalplus_epg import (
    build_guide,
    infer_category,
    is_placeholder_broadcast,
    normalize_site_id,
)


class CanalPlusGuideTest(unittest.TestCase):
    def test_normalize_site_id_and_placeholder_filtering(self):
        self.assertEqual(normalize_site_id("#301"), "301")
        self.assertEqual(normalize_site_id("19"), "19")
        self.assertTrue(is_placeholder_broadcast("Anything", "Pas de diffusion"))
        self.assertTrue(is_placeholder_broadcast("Vivez en direct les évènements de CANAL+", None))
        self.assertTrue(is_placeholder_broadcast("A venir : Everton / Liverpool", "Mag. Sport"))
        self.assertTrue(is_placeholder_broadcast("Terminé : Everton / Liverpool", "Mag. Sport"))
        self.assertTrue(is_placeholder_broadcast("beIN SPORTS, le plus grand des spectacles", "Mag. Sport"))
        self.assertTrue(is_placeholder_broadcast("Fin des programmes", "Divers"))
        self.assertFalse(is_placeholder_broadcast("Everton / Liverpool", "Premier League - 12e journée"))

    def test_category_inference_and_guide_building(self):
        self.assertEqual(infer_category("Doc. Sport"), "Documentaire")
        self.assertEqual(infer_category("Mag. Football"), "Magazine sportif")
        self.assertEqual(infer_category("Mag. Cinéma"), "Magazine")
        self.assertEqual(infer_category("Premier League - 12e journée"), "Sports")

        channels = ET.fromstring(
            "<channels>"
            '<channel site_id="#19" xmltv_id="CanalPlusFoot.fr">CANAL+ FOOT</channel>'
            '<channel site_id="1135" xmltv_id="CanalPlusLive1.fr">CANAL+LIVE 1</channel>'
            "</channels>"
        )
        events = [
            (
                "19",
                [
                    {
                        "title": "Arsenal / Manchester City",
                        "subtitle": "Premier League - 12e journée",
                        "startTime": 1795968000000,
                        "endTime": 1795975200000,
                    },
                    {
                        "title": "Fin des programmes",
                        "subtitle": "Divers",
                        "startTime": 1795975200000,
                        "endTime": 1795982400000,
                    },
                ],
            ),
            (
                "1135",
                [
                    {
                        "title": "Vivez en direct les évènements de CANAL+",
                        "subtitle": "Pas de diffusion",
                        "startTime": 1795960000000,
                        "endTime": 1795964000000,
                    },
                    {
                        "title": "ASM Clermont / Toulon",
                        "subtitle": "Top 14 - 10e journée",
                        "startTime": 1795980000000,
                        "endTime": 1795987200000,
                    },
                ],
            ),
        ]

        root = build_guide(channels, events).getroot()
        progs = root.findall("programme")
        self.assertEqual(len(progs), 2)
        self.assertEqual(progs[0].attrib["channel"], "CanalPlusFoot.fr")
        self.assertEqual(progs[0].findtext("title"), "Arsenal / Manchester City")
        self.assertEqual(progs[0].findtext("sub-title"), "Premier League - 12e journée")
        self.assertEqual(progs[0].findtext("category"), "Sports")
        self.assertEqual(progs[1].attrib["channel"], "CanalPlusLive1.fr")
        self.assertEqual(progs[1].findtext("title"), "ASM Clermont / Toulon")

    def test_main_uses_simple_user_agent_and_paris_day_offsets(self):
        seen_urls = []
        seen_uas = []

        def fake_urlopen(request, timeout=None):
            seen_urls.append(request.full_url)
            seen_uas.append(request.get_header("User-agent"))
            if "authenticate.json" in request.full_url:
                return io.BytesIO(json.dumps({"token": "tok123"}).encode())
            return io.BytesIO(
                json.dumps(
                    {
                        "timeSlices": [
                            {
                                "contents": [
                                    {
                                        "title": "Everton / Liverpool",
                                        "subtitle": "Premier League - 12e journée",
                                        "startTime": 1795953300000,
                                        "endTime": 1795960800000,
                                    }
                                ]
                            }
                        ]
                    }
                ).encode()
            )

        class FakeParisDatetime(datetime):
            @classmethod
            def now(cls, tz=None):
                return datetime(2026, 11, 29, 10, 0, tzinfo=timezone.utc)

        with tempfile.TemporaryDirectory() as tmp:
            channels_path = Path(tmp) / "channels.xml"
            output_path = Path(tmp) / "out.xml"
            channels_path.write_text(
                '<channels><channel site_id="#19" xmltv_id="CanalPlusFoot.fr">CANAL+ FOOT</channel></channels>',
                encoding="utf-8",
            )
            with (
                patch.object(grab_canalplus_epg, "urlopen", side_effect=fake_urlopen),
                patch.object(grab_canalplus_epg, "datetime", FakeParisDatetime),
                patch("sys.argv", ["grab_canalplus_epg.py", "--channels", str(channels_path), "--output", str(output_path), "--start-date", "2026-11-28", "--days", "2"]),
            ):
                self.assertEqual(grab_canalplus_epg.main(), 0)
            root = ET.parse(output_path).getroot()
            self.assertEqual(len(root.findall("programme")), 1)
        self.assertEqual(set(seen_uas), {"Mozilla/5.0"})
        self.assertIn("https://hodor.canalplus.pro/api/v2/mycanal/channels/tok123/19/broadcasts/day/-1", seen_urls)
        self.assertIn("https://hodor.canalplus.pro/api/v2/mycanal/channels/tok123/19/broadcasts/day/0", seen_urls)


if __name__ == "__main__":
    unittest.main()
