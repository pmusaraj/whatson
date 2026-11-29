import unittest
from xml.etree import ElementTree as ET

from scripts.grab_virgin_epg import build_guide, xmltv_time


class VirginGuideTest(unittest.TestCase):
    def test_shared_segments_keep_channels_separate_and_deduplicate_boundaries(self):
        channels = ET.fromstring('<channels><channel site_id="1" xmltv_id="La1.es">La 1</channel>'
                                 '<channel site_id="2" xmltv_id="La2.es">La 2</channel></channels>')
        def listing(channel_id, title):
            return {"channelId": channel_id, "events": [{
                "title": title, "startTime": 1789488000, "endTime": 1789491600,
                "description": "News & culture", "genres": [{"name": "News"}],
            }]}
        first = [listing("1", "First"), listing("2", "Second"), listing("3", "Unselected")]
        root = build_guide(channels, [first, first]).getroot()
        self.assertEqual([(p.get("channel"), p.findtext("title")) for p in root.findall("programme")],
                         [("La1.es", "First"), ("La2.es", "Second")])
        self.assertEqual(root.find("programme").get("stop"), "20260915170000 +0000")
        self.assertEqual(root.find("programme/desc").text, "News & culture")
        self.assertEqual(root.find("programme/category").text, "News")

    def test_string_genres_emit_categories(self):
        channels = ET.fromstring('<channels><channel site_id="1520" xmltv_id="SkySportsMainEvent.uk">Main Event</channel></channels>')
        segment = [{"channelId": "1520", "events": [{
            "title": "Live: Premier League",
            "startTime": 1789488000,
            "endTime": 1789491600,
            "genres": ["Sports", "Football"],
        }]}]
        root = build_guide(channels, [segment]).getroot()
        self.assertEqual([cat.text for cat in root.findall("programme/category")], ["Sports", "Football"])

    def test_empty_results_fail_instead_of_publishing_empty_guide(self):
        with self.assertRaises(ValueError):
            build_guide(ET.fromstring('<channels/>'), [[]])

    def test_offsets_and_seconds_convert_to_utc(self):
        self.assertEqual(xmltv_time("2026-09-15T23:00:00+02:00"), xmltv_time(1789506000))


if __name__ == "__main__":
    unittest.main()
