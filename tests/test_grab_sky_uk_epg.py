import unittest
from xml.etree import ElementTree as ET

from scripts.grab_sky_uk_epg import build_guide, chunk_site_ids, xmltv_time


class SkyUkGuideTest(unittest.TestCase):
    def test_chunks_unique_site_ids_in_batches_of_15(self):
        xml = "<channels>" + "".join(
            f'<channel site_id="{idx}" xmltv_id="Ch{idx}.uk">Ch {idx}</channel>' for idx in range(1, 19)
        ) + '<channel site_id="1" xmltv_id="Dup1.uk">Dup 1</channel></channels>'
        batches = chunk_site_ids(ET.fromstring(xml))
        self.assertEqual([len(batch) for batch in batches], [15, 3])
        self.assertEqual(batches[0][0], "1")
        self.assertEqual(batches[1], ["16", "17", "18"])

    def test_builds_sport_categories_ppv_and_new_tags(self):
        channels = ET.fromstring(
            "<channels>"
            '<channel site_id="4002" xmltv_id="SkySportsMainEvent.uk">Sky Sports Main Event</channel>'
            '<channel site_id="1035" xmltv_id="SkySportsBoxOffice.uk">Sky Sports Box Office</channel>'
            "</channels>"
        )
        schedules = [[
            {
                "sid": "4002",
                "events": [
                    {
                        "st": 1795968000,
                        "d": 7200,
                        "t": "Live PL: Arsenal v Manchester City",
                        "sy": "Super Sunday showdown.",
                        "eg": 7,
                        "esg": 8,
                        "new": True,
                        "ippv": False,
                        "oppv": False,
                    },
                    {
                        "st": 1795975200,
                        "d": 0,
                        "t": "Zero duration skipped",
                    },
                ],
            },
            {
                "sid": "1035",
                "events": [
                    {
                        "st": 1795980000,
                        "d": 10800,
                        "t": "Championship Boxing",
                        "sy": "Main card PPV",
                        "eg": 7,
                        "esg": 5,
                        "new": False,
                        "ippv": True,
                        "oppv": False,
                    }
                ],
            },
        ]]

        root = build_guide(channels, schedules).getroot()
        programmes = root.findall("programme")
        self.assertEqual(len(programmes), 2)

        box_office, main_event = sorted(programmes, key=lambda item: item.attrib["channel"])
        self.assertEqual(main_event.attrib["channel"], "SkySportsMainEvent.uk")
        self.assertEqual(main_event.attrib["start"], xmltv_time(1795968000))
        self.assertEqual(main_event.attrib["stop"], xmltv_time(1795975200))
        self.assertEqual(main_event.findtext("desc"), "Super Sunday showdown.")
        self.assertIsNotNone(main_event.find("new"))
        self.assertEqual([cat.text for cat in main_event.findall("category")], ["Sports", "Football"])

        self.assertEqual(box_office.attrib["channel"], "SkySportsBoxOffice.uk")
        self.assertIsNone(box_office.find("new"))
        self.assertEqual([cat.text for cat in box_office.findall("category")], ["Sports", "Boxing", "PPV"])

    def test_empty_schedules_raise_error(self):
        channels = ET.fromstring('<channels><channel site_id="4002" xmltv_id="SkySportsMainEvent.uk">Main</channel></channels>')
        with self.assertRaises(ValueError):
            build_guide(channels, [[]])


if __name__ == "__main__":
    unittest.main()
