import importlib.util
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

MODULE_PATH = Path(__file__).resolve().parents[1] / "scripts" / "build_web_data.py"
spec = importlib.util.spec_from_file_location("build_web_data", MODULE_PATH)
build_web_data = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build_web_data)


class BuildWebDataTest(unittest.TestCase):
    def test_duplicate_merge_preserves_previously_shown(self):
        programs = {}
        rerun = {
            "title": "Rerun",
            "startAt": "2026-05-02T12:00:00Z",
            "endAt": "2026-05-02T13:00:00Z",
            "previouslyShown": True,
            "isNew": True,
            "isPremiere": True,
        }
        richer = {
            "title": "Rerun",
            "startAt": "2026-05-02T12:00:00Z",
            "endAt": "2026-05-02T13:00:00Z",
            "description": "Richer duplicate",
            "subtitle": "Extra details",
            "imageUrl": "https://example.com/rerun.jpg",
            "categories": ["Documentary"],
        }

        build_web_data.add_program(programs, "A.fr", rerun)
        build_web_data.add_program(programs, "A.fr", richer)

        self.assertTrue(programs["A.fr"][0]["previouslyShown"])
        self.assertTrue(programs["A.fr"][0]["isNew"])
        self.assertTrue(programs["A.fr"][0]["isPremiere"])

    def test_program_window_keeps_4_hour_lookback_and_48_hour_lookahead(self):
        now = datetime(2026, 5, 2, 12, 30, tzinfo=timezone.utc)
        programs = [
            {"title": "Too old", "startAt": "2026-05-02T07:00:00Z", "endAt": "2026-05-02T08:30:00Z"},
            {"title": "Long-running before window", "startAt": "2026-05-02T07:00:00Z", "endAt": "2026-05-02T09:00:00Z"},
            {"title": "Before now", "startAt": "2026-05-02T10:00:00Z", "endAt": "2026-05-02T11:00:00Z"},
            {"title": "Current", "startAt": "2026-05-02T12:00:00Z", "endAt": "2026-05-02T13:00:00Z"},
            {"title": "Next", "startAt": "2026-05-02T13:00:00Z", "endAt": "2026-05-02T14:00:00Z"},
            {"title": "Tomorrow", "startAt": "2026-05-03T01:00:00Z", "endAt": "2026-05-03T02:00:00Z"},
            {"title": "Tomorrow evening", "startAt": "2026-05-03T20:00:00Z", "endAt": "2026-05-03T22:00:00Z"},
            {"title": "Just inside", "startAt": "2026-05-04T12:29:59Z", "endAt": "2026-05-04T14:00:00Z"},
            {"title": "Outside", "startAt": "2026-05-04T12:30:00Z", "endAt": "2026-05-04T14:00:00Z"},
        ]

        window = build_web_data.program_window(programs, now)

        self.assertEqual(
            [program["title"] for program in window],
            ["Long-running before window", "Before now", "Current", "Next", "Tomorrow", "Tomorrow evening", "Just inside"],
        )

    def test_build_country_payload_contains_channel_schedules(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            guide = root / "guide.xml"
            guide.write_text(
                """<?xml version=\"1.0\" encoding=\"UTF-8\"?>
<tv>
  <channel id=\"A.fr\"><display-name>Alpha</display-name><icon src=\"https://example.com/a.png\" /></channel>
  <programme start="20260502120000 +0000" stop="20260502130000 +0000" channel="A.fr"><title>News</title><desc>Midday news</desc><date>20260502</date><category>Sports</category><category>Hockey</category><episode-num system="onscreen">S01E01</episode-num><new/><premiere/><icon src="https://example.com/news.jpg" /></programme>
  <programme start="20260502120000 +0000" stop="20260502130000 +0000" channel="A.fr"><title>News</title><desc>Duplicate from another source</desc></programme>
  <programme start="20260502120000 +0000" stop="20260502130000 +0000" channel="A.fr"><title>Alternate same-slot source</title></programme>
  <programme start="20260502121500 +0000" stop="20260502124500 +0000" channel="A.fr"><title>Overlapping duplicate source</title></programme>
  <programme start="20260502130000 +0000" stop="20260502140000 +0000" channel="A.fr"><title>Movie</title><previously-shown/></programme>
</tv>
""",
                encoding="utf-8",
            )

            payload = build_web_data.build_country_payload(
                "FR",
                [build_web_data.LocalGuide(guide, "Validated grabber", "validated")],
                root,
                datetime(2026, 5, 2, 12, 15, tzinfo=timezone.utc),
            )

        self.assertEqual(payload["country"], "FR")
        self.assertEqual(payload["windowHours"], 52)
        self.assertEqual(payload["windowStartOffsetHours"], 4)
        self.assertEqual(payload["channels"][0]["name"], "Alpha")
        self.assertEqual(payload["channels"][0]["provider"], "Validated grabber")
        self.assertEqual(payload["channels"][0]["programs"][0]["title"], "News")
        self.assertEqual(payload["channels"][0]["programs"][0]["categories"], ["Sports", "Hockey"])
        self.assertEqual(payload["channels"][0]["programs"][0]["sportType"], "Hockey")
        self.assertEqual(payload["channels"][0]["programs"][0]["imageUrl"], "https://example.com/news.jpg")
        self.assertEqual(payload["channels"][0]["programs"][0]["originalDate"], "20260502")
        self.assertEqual(payload["channels"][0]["programs"][0]["episode"], "S01E01")
        self.assertTrue(payload["channels"][0]["programs"][0]["isNew"])
        self.assertTrue(payload["channels"][0]["programs"][0]["isPremiere"])
        self.assertEqual(len(payload["channels"][0]["programs"]), 2)
        self.assertEqual(payload["channels"][0]["programs"][1]["title"], "Movie")
        self.assertTrue(payload["channels"][0]["programs"][1]["previouslyShown"])

    def test_is_premium_sports_channel_uses_keywords_and_ids(self):
        self.assertTrue(build_web_data.is_premium_sports_channel("TSN1.ca", "Movie Channel", set()))
        self.assertTrue(build_web_data.is_premium_sports_channel("CanalPlusSport.fr", "Canal+ Sport", {"CanalPlusSport.fr"}))
        self.assertTrue(build_web_data.is_premium_sports_channel("Any.id", "DAZN 1", set()))
        self.assertTrue(build_web_data.is_premium_sports_channel("SkySportsMainEvent.uk", "Movies", set()))
        self.assertTrue(build_web_data.is_premium_sports_channel("Tennis.id", "Tennis Channel", set()))
        self.assertTrue(build_web_data.is_premium_sports_channel("BoxOffice.uk", "Sky Sports Box Office", set()))
        self.assertTrue(build_web_data.is_premium_sports_channel("UFCFightPass.us", "UFC Fight Pass", set()))
        self.assertTrue(build_web_data.is_premium_sports_channel("ESPNPlus.us", "ESPN+", set()))
        self.assertTrue(build_web_data.is_premium_sports_channel("CanalPlusLive1.fr", "Canal+ Live 1", set()))
        self.assertTrue(build_web_data.is_premium_sports_channel("beINSportsMax4.fr", "beIN Sports Max 4", set()))
        self.assertFalse(build_web_data.is_premium_sports_channel("News.id", "World News", set()))

    def test_structured_program_flags_and_canonical_ids(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            guide = root / "guide.xml"
            guide.write_text(
                """<?xml version="1.0" encoding="UTF-8"?>
<tv>
  <channel id="SkySportsBoxOffice.uk"><display-name>Sky Sports Box Office</display-name></channel>
  <channel id="SkySportsPremierLeague.uk"><display-name>Sky Sports Premier League</display-name></channel>
  <programme start="20260502180000 +0000" stop="20260502210000 +0000" channel="SkySportsBoxOffice.uk">
    <title>Championship Boxing: Main Card</title>
    <category>Sports</category>
  </programme>
  <programme start="20260502140000 +0000" stop="20260502160000 +0000" channel="SkySportsPremierLeague.uk">
    <title>Premier League: Arsenal vs Chelsea</title>
    <category>Sports</category>
  </programme>
  <programme start="20260502163000 +0000" stop="20260502173000 +0000" channel="SkySportsPremierLeague.uk">
    <title>Arsenal vs Chelsea Highlights</title>
    <category>Sports</category>
  </programme>
</tv>
""",
                encoding="utf-8",
            )
            payload = build_web_data.build_country_payload(
                "UK",
                [build_web_data.LocalGuide(guide, "Sky UK", "sky-uk")],
                root,
                datetime(2026, 5, 2, 13, 0, tzinfo=timezone.utc),
                premium_sports_only=True,
            )

        by_id = {ch["id"]: ch for ch in payload["channels"]}
        self.assertEqual(by_id["SkySportsBoxOffice.uk"]["canonicalNetworkId"], "sky_sports_box_office_uk")
        ppv_prog = by_id["SkySportsBoxOffice.uk"]["programs"][0]
        self.assertTrue(ppv_prog["isPPV"])
        self.assertTrue(ppv_prog["isLive"])
        self.assertFalse(ppv_prog["isReplay"])

        self.assertEqual(by_id["SkySportsPremierLeague.uk"]["canonicalNetworkId"], "sky_sports_premier_league_uk")
        live_prog, replay_prog = by_id["SkySportsPremierLeague.uk"]["programs"]
        self.assertTrue(live_prog["isLive"])
        self.assertFalse(live_prog["isReplay"])
        self.assertEqual(live_prog["matchupKey"], "arsenal|chelsea")
        self.assertFalse(replay_prog["isLive"])
        self.assertTrue(replay_prog["isReplay"])
        self.assertEqual(
            build_web_data.extract_matchup_key("Premier League 26/27 - Newcastle United x Arsenal (Direto)"),
            build_web_data.extract_matchup_key("Newcastle United x Arsenal - Premier League (Direto)"),
        )
        self.assertEqual(build_web_data.infer_sport_type("ISU Grand Prix of Figure Skating", None, []), "Winter sports")

    def test_build_country_payload_can_filter_premium_sports_channels(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            guide = root / "guide.xml"
            guide.write_text(
                """<?xml version=\"1.0\" encoding=\"UTF-8\"?>
<tv>
  <channel id="Sport.fr"><display-name>Canal+ Sport</display-name></channel>
  <channel id="News.fr"><display-name>World News</display-name></channel>
  <programme start="20260502120000 +0000" stop="20260502130000 +0000" channel="Sport.fr"><title>Live match</title></programme>

</tv>
""",
                encoding="utf-8",
            )

            payload = build_web_data.build_country_payload(
                "FR",
                [build_web_data.LocalGuide(guide, "Validated grabber", "validated")],
                root,
                datetime(2026, 5, 2, 12, 15, tzinfo=timezone.utc),
                premium_sports_only=True,
            )

        self.assertEqual([channel["name"] for channel in payload["channels"]], ["Canal+ Sport"])
    def test_mls_apple_event_feed_preserves_overlapping_matches(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            guide = root / "guide.xml"
            guide.write_text(
                """<?xml version=\"1.0\" encoding=\"UTF-8\"?>
<tv>
  <channel id=\"MLSSeasonPass.us\"><display-name>MLS Season Pass</display-name></channel>
  <programme start=\"20260502120000 +0000\" stop=\"20260502143000 +0000\" channel=\"MLSSeasonPass.us\"><title>A vs B</title><category>Sports</category><category>Soccer</category><category>MLS</category><category>Apple TV</category></programme>
  <programme start=\"20260502120000 +0000\" stop=\"20260502143000 +0000\" channel=\"MLSSeasonPass.us\"><title>C vs D</title><category>Sports</category><category>Soccer</category><category>MLS</category><category>Apple TV</category></programme>
</tv>
""",
                encoding="utf-8",
            )

            payload = build_web_data.build_country_payload(
                "US",
                [build_web_data.LocalGuide(guide, "MLS Apple TV guide", "premium-mls-apple")],
                root,
                datetime(2026, 5, 2, 12, 15, tzinfo=timezone.utc),
                premium_sports_only=True,
            )

        programs = payload["channels"][0]["programs"]
        self.assertEqual([program["title"] for program in programs], ["A vs B", "C vs D"])
        self.assertEqual(programs[0]["sportType"], "Football")
        self.assertEqual(programs[0]["competition"], "MLS")


if __name__ == "__main__":
    unittest.main()
