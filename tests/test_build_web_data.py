import importlib.util
import json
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

    def test_program_window_keeps_4_hour_lookback_and_72_hour_lookahead(self):
        now = datetime(2026, 5, 2, 12, 30, tzinfo=timezone.utc)
        programs = [
            {"title": "Too old", "startAt": "2026-05-02T07:00:00Z", "endAt": "2026-05-02T08:30:00Z"},
            {"title": "Long-running before window", "startAt": "2026-05-02T07:00:00Z", "endAt": "2026-05-02T09:00:00Z"},
            {"title": "Before now", "startAt": "2026-05-02T10:00:00Z", "endAt": "2026-05-02T11:00:00Z"},
            {"title": "Current", "startAt": "2026-05-02T12:00:00Z", "endAt": "2026-05-02T13:00:00Z"},
            {"title": "Next", "startAt": "2026-05-02T13:00:00Z", "endAt": "2026-05-02T14:00:00Z"},
            {"title": "Tomorrow", "startAt": "2026-05-03T01:00:00Z", "endAt": "2026-05-03T02:00:00Z"},
            {"title": "Tomorrow evening", "startAt": "2026-05-03T20:00:00Z", "endAt": "2026-05-03T22:00:00Z"},
            {"title": "Third night (+60h)", "startAt": "2026-05-05T00:30:00Z", "endAt": "2026-05-05T02:00:00Z"},
            {"title": "Just inside", "startAt": "2026-05-05T12:29:59Z", "endAt": "2026-05-05T14:00:00Z"},
            {"title": "Outside", "startAt": "2026-05-05T12:30:00Z", "endAt": "2026-05-05T14:00:00Z"},
        ]

        window = build_web_data.program_window(programs, now)

        self.assertEqual(
            [program["title"] for program in window],
            [
                "Long-running before window",
                "Before now",
                "Current",
                "Next",
                "Tomorrow",
                "Tomorrow evening",
                "Third night (+60h)",
                "Just inside",
            ],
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
        self.assertEqual(payload["windowHours"], 76)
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

    def test_canalplus_and_sfr_fusion_classification_and_aliases(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            canalplus = root / "canalplus.xml"
            sfr = root / "sfr.xml"
            canalplus.write_text(
                """<?xml version="1.0" encoding="UTF-8"?>
<tv>
  <channel id="CanalPlusFoot.fr"><display-name>CANAL+ FOOT</display-name></channel>
  <channel id="CanalPlusBoxOffice.fr"><display-name>CANAL+ BOX OFFICE</display-name></channel>
  <programme start="20260502080000 +0000" stop="20260502100000 +0000" channel="CanalPlusFoot.fr">
    <title>Nottingham Forest / Chelsea</title>
    <sub-title>Premier League - 12e journée</sub-title>
    <category>Sports</category>
  </programme>
  <programme start="20260502140000 +0000" stop="20260502160000 +0000" channel="CanalPlusFoot.fr">
    <title>Arsenal / Manchester City</title>
    <sub-title>Premier League - 12e journée</sub-title>
    <category>Sports</category>
  </programme>
  <programme start="20260502160000 +0000" stop="20260502170000 +0000" channel="CanalPlusFoot.fr">
    <title>Match of ze Day</title>
    <sub-title>Emission du 2 mai 2026</sub-title>
    <category>Magazine sportif</category>
  </programme>
  <programme start="20260502140000 +0000" stop="20260502160000 +0000" channel="CanalPlusBoxOffice.fr">
    <title>Classe moyenne</title>
    <category>Film</category>
  </programme>
</tv>
""",
                encoding="utf-8",
            )
            sfr.write_text(
                """<?xml version="1.0" encoding="UTF-8"?>
<tv>
  <channel id="CanalPlusFoot.fr"><display-name>CANAL+ FOOT</display-name></channel>
  <programme start="20260502080000 +0000" stop="20260502100000 +0000" channel="CanalPlusFoot.fr">
    <title>Football : Premier League</title>
    <desc>Diffusion Premier League</desc>
    <category>Football</category>
    <previously-shown/>
  </programme>
  <programme start="20260502140000 +0000" stop="20260502160000 +0000" channel="CanalPlusFoot.fr">
    <title>Football : Premier League</title>
    <desc>Arsenal reçoit Manchester City.</desc>
    <category>Football</category>
    <live/>
  </programme>
  <programme start="20260502160000 +0000" stop="20260502170000 +0000" channel="CanalPlusFoot.fr">
    <title>Match of ze Day</title>
    <category>Magazine sportif</category>
    <live/>
  </programme>
</tv>
""",
                encoding="utf-8",
            )

            payload = build_web_data.build_country_payload(
                "FR",
                [
                    build_web_data.LocalGuide(canalplus, "Canal+ France", "premium-canalplus-fr"),
                    build_web_data.LocalGuide(sfr, "SFR guide", "premium-sfr"),
                ],
                root,
                datetime(2026, 5, 2, 11, 0, tzinfo=timezone.utc),
                premium_sports_only=True,
            )

        self.assertEqual([ch["id"] for ch in payload["channels"]], ["CanalPlusFoot.fr"])
        self.assertFalse(build_web_data.is_premium_sports_channel("CanalPlusBoxOffice.fr", "CANAL+ BOX OFFICE", set()))
        self.assertFalse(build_web_data.infer_is_ppv("CanalPlusBoxOffice.fr", "CANAL+ BOX OFFICE", "Classe moyenne", None, None, ["Film"]))

        replay_prog, live_prog, studio_prog = payload["channels"][0]["programs"]
        self.assertEqual(replay_prog["title"], "Nottingham Forest / Chelsea")
        self.assertTrue(replay_prog["isReplay"])
        self.assertFalse(replay_prog["isLive"])
        self.assertEqual(live_prog["title"], "Arsenal / Manchester City")
        self.assertEqual(live_prog["description"], "Arsenal reçoit Manchester City.")
        self.assertEqual(live_prog["sportType"], "Football")
        self.assertEqual(live_prog["competition"], "Premier League")
        self.assertEqual(live_prog["matchupKey"], "arsenal|manchester city")
        self.assertTrue(live_prog["isLive"])
        self.assertFalse(live_prog["isReplay"])
        self.assertNotIn("_xmlLive", live_prog)
        self.assertTrue(studio_prog["isReplay"])
        self.assertFalse(studio_prog["isLive"])

    def test_uk_fr_sports_inference_replay_guards_and_team_aliases(self):
        self.assertEqual(build_web_data.infer_sport_type("Moto GP : Grand Prix du Portugal", None, []), "Motorsport")
        self.assertEqual(build_web_data.infer_sport_type("Judo : Grand Prix de Zagreb", None, []), "Combat sports")
        self.assertEqual(build_web_data.infer_sport_type("Live NFL Falcons @ Vikings", None, []), "American Football")
        self.assertEqual(build_web_data.infer_competition("Live NFL Falcons @ Vikings", None, []), "NFL")
        self.assertEqual(build_web_data.infer_competition("Live: SNF", "Newcastle v Arsenal 21.11", []), "Premier League")
        self.assertEqual(
            build_web_data.extract_matchup_key("Live PL: Arsenal v Manchester City"),
            build_web_data.extract_matchup_key("Arsenal / Manchester City"),
        )
        self.assertEqual(build_web_data.extract_matchup_key("Live: SNF", "Newcastle v Arsenal 21.11"), "arsenal|newcastle united")
        self.assertEqual(build_web_data.extract_matchup_key("Hambourg / Bayern Munich"), "bayern munich|hamburger sv")
        self.assertEqual(build_web_data.extract_matchup_key("Live NFL Falcons @ Vikings"), "atlanta falcons|minnesota vikings")
        self.assertEqual(build_web_data.extract_matchup_key("Live ILT20: Desert Vipers v Giants"), "desert vipers|giants")
        self.assertEqual(
            build_web_data.infer_competition("Memphis / Dayton", "NCAA - Saison régulière Championnat menant à la NBA", ["Basketball"]),
            "NCAA",
        )
        self.assertEqual(
            build_web_data.infer_competition("SLB x CH Bigues I Riells - WSE Champions League (Direto)", None, ["Sports"]),
            "WSE Champions League",
        )
        self.assertEqual(
            build_web_data.infer_competition("UEFA Champions League: Arsenal vs Bayern", None, ["Football"]),
            "Champions League",
        )
        self.assertEqual(
            build_web_data.infer_sport_type("Racing 92 / Pau", "Top 14 - 10e journée", ["Sports"]),
            "Rugby",
        )

        for title, subtitle in [
            ("PL: Man United v Brentford Hlts", None),
            ("PL: Brighton v Newcastle Higlights", None),
            ("PL Greatest Games", "West Ham v Man Utd 2011"),
            ("EFL Cup Retro", "Chelsea v Tottenham Hotspur: 2015 Final"),
            ("TNT Sports Reload", "Episode 46"),
            ("Canal Football Club", "Emission du 29 nov. 2026"),
            ("The Match", "Big Sunday"),
            ("Everton v Liverpool: The Match", "Premier League"),
            ("..programmes coming soon", None),
        ]:
            with self.subTest(title=title):
                self.assertTrue(build_web_data.infer_is_replay(title, subtitle, None, ["Sports"], False))

    def test_soccer_schedule_marks_unscheduled_or_delayed_football_as_rebroadcast(self):
        self.assertEqual(
            build_web_data.infer_sport_type("Hóquei Fem.: Benfica x Telecable HC - WSE Champions League", None, []),
            "Hockey",
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            schedule_path = root / "soccer-schedule.json"
            schedule_path.write_text(
                json.dumps(
                    {
                        "generatedAt": "2026-11-29T10:00:00Z",
                        "source": "espn-soccer-all-scoreboard",
                        "window": {"startDate": "2026-11-29", "endDate": "2026-11-30"},
                        "fixtures": [
                            {
                                "id": "fx1",
                                "kickoffAt": "2026-11-29T16:30:00Z",
                                "seasonSlug": "2026-27-english-premier-league",
                                "home": "Arsenal",
                                "away": "Manchester City",
                                "homeShort": "Arsenal",
                                "awayShort": "Man City",
                            },
                            {
                                "id": "fx2",
                                "kickoffAt": "2026-11-29T20:00:00Z",
                                "seasonSlug": "2026-27-laliga",
                                "home": "Real Sociedad",
                                "away": "Sevilla",
                            },
                            {
                                "id": "fx3",
                                "kickoffAt": "2026-11-29T20:30:00Z",
                                "seasonSlug": "2026-27-portuguese-primeira-liga",
                                "home": "FC Porto",
                                "away": "Sporting CP",
                                "homeShort": "FC Porto",
                                "awayShort": "Sporting",
                            },
                            {
                                "id": "fx4",
                                "kickoffAt": "2026-11-30T20:15:00Z",
                                "seasonSlug": "2026-27-portuguese-primeira-liga",
                                "home": "Benfica",
                                "away": "FC Famalicao",
                            },
                            {
                                "id": "fx5",
                                "kickoffAt": "2026-11-30T19:45:00Z",
                                "seasonSlug": "regular-season",
                                "home": "Oxford United",
                                "away": "Sheffield Wednesday",
                                "homeShort": "Oxford Utd",
                                "awayShort": "Sheffield Wed",
                            },
                        ],
                    }
                ),
                encoding="utf-8",
            )
            schedule = build_web_data.load_soccer_schedule(schedule_path)
            assert schedule is not None

            guide = root / "guide.xml"
            guide.write_text(
                """<?xml version="1.0" encoding="UTF-8"?>
<tv>
  <channel id="SkySportsMainEvent.uk"><display-name>Sky Sports Main Event</display-name></channel>
  <channel id="SkySportsPremierLeague.uk"><display-name>Sky Sports Premier League</display-name></channel>
  <channel id="beINSports1.fr"><display-name>beIN SPORTS 1</display-name></channel>
  <programme start="20261129153000 +0000" stop="20261129163000 +0000" channel="SkySportsMainEvent.uk">
    <title>Arsenal v Manchester City</title><category>Football</category>
  </programme>
  <programme start="20261129163000 +0000" stop="20261129183000 +0000" channel="SkySportsMainEvent.uk">
    <title>Live PL: Arsenal v Manchester City</title><category>Football</category>
  </programme>
  <programme start="20261129233000 +0000" stop="20261130003000 +0000" channel="SkySportsMainEvent.uk">
    <title>PL: Arsenal v Manchester City Hlts</title><category>Football</category>
  </programme>
  <programme start="20261129195000 +0000" stop="20261129220000 +0000" channel="SkySportsPremierLeague.uk">
    <title>La Liga EA Sports 2026-27 - Real Sociedad x Sevilha</title><category>Football</category>
  </programme>
  <programme start="20261129203000 +0000" stop="20261129223000 +0000" channel="beINSports1.fr">
    <title>FC Porto / Sporting Club Portugal</title><category>Football</category>
  </programme>
  <programme start="20261129213000 +0000" stop="20261129233000 +0000" channel="SkySportsMainEvent.uk">
    <title>Premier League 26/27 - Arsenal x Man. City</title><category>Football</category>
  </programme>
  <programme start="20261130100000 +0000" stop="20261130120000 +0000" channel="SkySportsMainEvent.uk">
    <title>UEFA Champions League 26/27 - Arsenal x B. Dortmund</title><category>Football</category>
  </programme>
  <programme start="20261130201500 +0000" stop="20261130221500 +0000" channel="beINSports1.fr">
    <title>Benfica Lisbonne / Famalicao</title><category>Football</category>
  </programme>
  <programme start="20261130193500 +0000" stop="20261130220000 +0000" channel="SkySportsPremierLeague.uk">
    <title>Live EFL: Oxford Utd v Sheff Weds</title><category>Football</category>
  </programme>
  <programme start="20261130203000 +0000" stop="20261130223000 +0000" channel="SkySportsMainEvent.uk">
    <title>Rugby: Racing 92 / Pau</title><category>Rugby</category>
  </programme>
  <programme start="20261201120000 +0000" stop="20261201140000 +0000" channel="SkySportsMainEvent.uk">
    <title>Chelsea v Liverpool</title><category>Football</category>
  </programme>
</tv>
""",
                encoding="utf-8",
            )
            now = datetime(2026, 11, 29, 15, 0, tzinfo=timezone.utc)
            payload_with_sched = build_web_data.build_country_payload(
                "UK",
                [build_web_data.LocalGuide(guide, "Test", "test")],
                root,
                now,
                premium_sports_only=True,
                soccer_schedule=schedule,
            )
            by_title = {
                p["title"]: p
                for ch in payload_with_sched["channels"]
                for p in ch["programs"]
            }

            # Pre-match ending right at kickoff -> marked rebroadcast
            self.assertTrue(by_title["Arsenal v Manchester City"]["isReplay"])
            self.assertFalse(by_title["Arsenal v Manchester City"]["isLive"])
            # Real live kickoffs (including cross-language names and UK abbreviations) -> live
            for live_title in (
                "Live PL: Arsenal v Manchester City",
                "La Liga EA Sports 2026-27 - Real Sociedad x Sevilha",
                "FC Porto / Sporting Club Portugal",
                "Benfica Lisbonne / Famalicao",
                "Live EFL: Oxford Utd v Sheff Weds",
            ):
                self.assertTrue(by_title[live_title]["isLive"], live_title)
                self.assertFalse(by_title[live_title]["isReplay"], live_title)
            # Highlights near kickoff stay replay
            self.assertTrue(by_title["PL: Arsenal v Manchester City Hlts"]["isReplay"])
            # Delayed replay (+5h) & unscheduled UCL fixture -> marked rebroadcast
            self.assertTrue(by_title["Premier League 26/27 - Arsenal x Man. City"]["isReplay"])
            self.assertFalse(by_title["Premier League 26/27 - Arsenal x Man. City"]["isLive"])
            self.assertTrue(by_title["UEFA Champions League 26/27 - Arsenal x B. Dortmund"]["isReplay"])
            self.assertFalse(by_title["UEFA Champions League 26/27 - Arsenal x B. Dortmund"]["isLive"])
            # Non-football sport stays untouched (live)
            self.assertTrue(by_title["Rugby: Racing 92 / Pau"]["isLive"])
            self.assertFalse(by_title["Rugby: Racing 92 / Pau"]["isReplay"])
            # Beyond schedule window -> unaffected (live)
            self.assertTrue(by_title["Chelsea v Liverpool"]["isLive"])
            self.assertFalse(by_title["Chelsea v Liverpool"]["isReplay"])

    def test_hyphenated_matchups_and_primera_division_inference(self):
        self.assertEqual(
            build_web_data.extract_matchup_key("LaLiga EA Sports - T16, E07: Málaga CF-FC Barcelona"),
            "barcelona|malaga",
        )
        self.assertEqual(
            build_web_data.extract_matchup_key("LaLiga EA Sports - T16, E02: Real Betis-Real Racing Club"),
            "racing santander|real betis",
        )
        self.assertEqual(
            build_web_data.extract_matchup_key("LaLiga EA Sports - T16, E06: Levante UD-Deportivo Alavés"),
            "alaves|levante",
        )
        self.assertEqual(
            build_web_data.extract_matchup_key("LaLiga EA Sports - T16, E10: Villarreal CF-Rayo Vallecano"),
            "rayo vallecano|villarreal",
        )
        self.assertEqual(
            build_web_data.extract_matchup_key("Malaga - Barcelona", allow_hyphen=True),
            "barcelona|malaga",
        )
        self.assertEqual(
            build_web_data.extract_matchup_key("TSG 1899 Hoffenheim - FC Bayern Monaco", allow_hyphen=True),
            "bayern munich|tsg 1899 hoffenheim",
        )
        self.assertEqual(
            build_web_data.extract_matchup_key("Borussia Dortmund - FC Augsburg", allow_hyphen=True),
            "borussia dortmund|fc augsburg",
        )
        self.assertEqual(
            build_web_data.extract_matchup_key("Live PL: FC Liverpool - Leeds United, 15. Spieltag", allow_hyphen=True),
            "leeds united|liverpool",
        )
        self.assertEqual(
            build_web_data.extract_matchup_key("Atlético de Madrid vs. ValenciaEn Vivo"),
            "atletico madrid|valencia",
        )

        for non_matchup, allow_hyphen in [
            ("Gru 3 - Mi villano favorito", False),
            ("F1: Rennen - GP Las Vegas", False),
            ("Sail GP - Racing on the Edge", False),
            ("Live BL: Sky90 - Die Fußballdebatte", True),
            ("Premier League Stories 2025-26 - Park Ji-Sung", True),
            ("Previa - T2026, E32: J16 Real Betis - Racing de Santander", True),
            ("Resúmenes DAZN LaLiga EA Sports - T16, E07: Málaga CF - FC Barcelona", True),
        ]:
            with self.subTest(non_matchup=non_matchup):
                self.assertIsNone(build_web_data.extract_matchup_key(non_matchup, allow_hyphen=allow_hyphen))

        self.assertEqual(build_web_data.infer_sport_type("Spanish Primera Division Soccer", "Málaga CF vs. Barcelona", []), "Football")
        self.assertEqual(build_web_data.infer_competition("Spanish Primera Division Soccer", "Málaga CF vs. Barcelona", []), "LaLiga")
        self.assertEqual(build_web_data.infer_competition("LaLiga 2: Cádiz vs Eibar", None, []), "LaLiga Hypermotion")
        self.assertEqual(build_web_data.infer_competition("LaLiga Hypermotion - J18", None, []), "LaLiga Hypermotion")

    def test_soccer_schedule_trusted_for_espn_live_and_replay_flags(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            schedule_path = root / "soccer-schedule.json"
            schedule_path.write_text(
                json.dumps(
                    {
                        "generatedAt": "2026-12-12T10:00:00Z",
                        "source": "espn-soccer-all-scoreboard",
                        "window": {"startDate": "2026-12-12", "endDate": "2026-12-13"},
                        "fixtures": [
                            {
                                "id": "ll1",
                                "kickoffAt": "2026-12-12T13:00:00Z",
                                "seasonSlug": "2026-27-laliga",
                                "home": "Levante",
                                "away": "Alavés",
                            },
                            {
                                "id": "ll2",
                                "kickoffAt": "2026-12-12T17:30:00Z",
                                "seasonSlug": "2026-27-laliga",
                                "home": "Málaga",
                                "away": "Barcelona",
                            },
                        ],
                    }
                ),
                encoding="utf-8",
            )
            schedule = build_web_data.load_soccer_schedule(schedule_path)
            assert schedule is not None

            es_guide = root / "es.xml"
            es_guide.write_text(
                """<?xml version="1.0" encoding="UTF-8"?>
<tv>
  <channel id="MLALIGA.es"><display-name>M LALIGA</display-name></channel>
  <channel id="DAZNLALIGA.es"><display-name>DAZN LALIGA</display-name></channel>
  <programme start="20261212172400 +0000" stop="20261212193000 +0000" channel="MLALIGA.es">
    <title>LaLiga EA Sports - T16, E07: Málaga CF-FC Barcelona</title>
    <sub-title>LaLiga EA Sports</sub-title>
    <category>Fútbol</category>
    <previously-shown/>
  </programme>
  <programme start="20261212172400 +0000" stop="20261212180000 +0000" channel="DAZNLALIGA.es">
    <title>Resúmenes DAZN LaLiga EA Sports - T16, E07: Málaga CF - FC Barcelona</title>
    <category>Fútbol</category>
  </programme>
</tv>
""",
                encoding="utf-8",
            )
            mx_guide = root / "mx.xml"
            mx_guide.write_text(
                """<?xml version="1.0" encoding="UTF-8"?>
<tv>
  <channel id="SkySports16.mx"><display-name>Canal Sky Sports 16</display-name></channel>
  <channel id="SkySports1.mx"><display-name>Canal Sky Sports 1</display-name></channel>
  <programme start="20261212121500 +0000" stop="20261212130000 +0000" channel="SkySports16.mx">
    <title>Levante vs. Alavés</title>
  </programme>
  <programme start="20261212130000 +0000" stop="20261212150000 +0000" channel="SkySports16.mx">
    <title>Levante vs. Alavés</title>
  </programme>
  <programme start="20261212173000 +0000" stop="20261212193000 +0000" channel="SkySports16.mx">
    <title>Málaga vs. Barcelona</title>
  </programme>
  <programme start="20261212193000 +0000" stop="20261212213000 +0000" channel="SkySports16.mx">
    <title>Málaga vs. Barcelona</title>
  </programme>
  <programme start="20261212180000 +0000" stop="20261212203000 +0000" channel="SkySports1.mx">
    <title>New York Rangers vs. Detroit Red Wings</title>
  </programme>
</tv>
""",
                encoding="utf-8",
            )

            now = datetime(2026, 12, 12, 10, 0, tzinfo=timezone.utc)
            es_payload = build_web_data.build_country_payload(
                "ES",
                [build_web_data.LocalGuide(es_guide, "Movistar", "movistar")],
                root,
                now,
                premium_sports_only=True,
                soccer_schedule=schedule,
            )
            mx_payload = build_web_data.build_country_payload(
                "MX",
                [build_web_data.LocalGuide(mx_guide, "Sky MX", "sky-mx")],
                root,
                now,
                premium_sports_only=True,
                soccer_schedule=schedule,
            )

        es_by_ch = {ch["id"]: ch["programs"] for ch in es_payload["channels"]}
        es_live = es_by_ch["MLALIGA.es"][0]
        es_hlts = es_by_ch["DAZNLALIGA.es"][0]
        self.assertTrue(es_live["isLive"])
        self.assertFalse(es_live["isReplay"])
        self.assertNotIn("previouslyShown", es_live)
        self.assertEqual(es_live["matchupKey"], "barcelona|malaga")
        self.assertTrue(es_hlts["isReplay"])
        self.assertFalse(es_hlts["isLive"])

        mx_by_ch = {ch["id"]: ch["programs"] for ch in mx_payload["channels"]}
        preshow, levante_live, barca_live, barca_replay = mx_by_ch["SkySports16.mx"]
        self.assertFalse(preshow["isLive"])
        self.assertTrue(preshow["isReplay"])
        self.assertEqual(preshow["sportType"], "Football")

        self.assertTrue(levante_live["isLive"])
        self.assertFalse(levante_live["isReplay"])
        self.assertEqual(levante_live["sportType"], "Football")
        self.assertEqual(levante_live["competition"], "LaLiga")

        self.assertTrue(barca_live["isLive"])
        self.assertFalse(barca_live["isReplay"])
        self.assertEqual(barca_live["sportType"], "Football")
        self.assertEqual(barca_live["competition"], "LaLiga")

        self.assertFalse(barca_replay["isLive"])
        self.assertTrue(barca_replay["isReplay"])
        self.assertEqual(barca_replay["sportType"], "Football")

        nhl = mx_by_ch["SkySports1.mx"][0]
        self.assertTrue(nhl["isLive"])
        self.assertFalse(nhl["isReplay"])
        self.assertIsNone(nhl["sportType"])

    def test_distinguishes_womens_champions_league_in_inference_and_espn_schedule(self):
        self.assertEqual(
            build_web_data.infer_competition(
                "UEFA Women's Champions League Soccer",
                "Barcelona at Bayern Munich from Allianz Arena",
                [],
            ),
            "Women's Champions League",
        )
        self.assertEqual(
            build_web_data.infer_competition(
                "Bayern de Munique x Barcelona",
                "Acompanhe as partidas da principal competição de futebol para equipes femininas da Europa.",
                ["Liga dos Campeões de Futebol Feminino"],
            ),
            "Women's Champions League",
        )
        self.assertEqual(
            build_web_data.infer_sport_type(
                "Bayern de Munique x Barcelona",
                "Acompanhe as partidas da principal competição de futebol para equipes femininas da Europa.",
                ["Liga dos Campeões de Futebol Feminino"],
            ),
            "Football",
        )
        self.assertEqual(
            build_web_data.infer_competition("UEFA Champions League: Arsenal vs Bayern", None, ["Football"]),
            "Champions League",
        )
        self.assertIsNone(
            build_web_data.infer_competition("EHF Women's Champions League: Győr vs Metz", None, ["Handball"])
        )

        with tempfile.TemporaryDirectory() as tmp:
            schedule_path = Path(tmp) / "soccer-schedule.json"
            schedule_path.write_text(
                json.dumps(
                    {
                        "generatedAt": "2026-12-15T12:00:00Z",
                        "source": "espn-soccer-all-scoreboard",
                        "window": {"startDate": "2026-12-15", "endDate": "2026-12-18"},
                        "fixtures": [
                            {
                                "id": "401916972",
                                "kickoffAt": "2026-12-16T20:00:00Z",
                                "leagueId": "19483",
                                "seasonSlug": "league-phase",
                                "home": "Bayern Munich",
                                "away": "Barcelona",
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            schedule = build_web_data.load_soccer_schedule(schedule_path)
            assert schedule is not None

            br_live = build_web_data.enrich_program_with_soccer_schedule(
                {
                    "title": "Bayern de Munique x Barcelona",
                    "description": "Acompanhe as partidas da principal competição de futebol para equipes femininas da Europa.",
                    "categories": ["Liga dos Campeões de Futebol Feminino"],
                    "sportType": "Football",
                    "competition": None,
                    "isLive": True,
                    "isReplay": False,
                    "startAt": "2026-12-16T19:45:00Z",
                    "endAt": "2026-12-16T22:00:00Z",
                    "matchupKey": "barcelona|bayern de munique",
                },
                schedule,
                channel_id="ESPN.us",
                channel_name="ESPN",
            )
            self.assertTrue(br_live["isLive"])
            self.assertFalse(br_live["isReplay"])
            self.assertEqual(br_live["competition"], "Women's Champions League")

            br_replay = build_web_data.enrich_program_with_soccer_schedule(
                {
                    "title": "Bayern de Munique x Barcelona",
                    "description": "Acompanhe as partidas da principal competição de futebol para equipes femininas da Europa.",
                    "categories": ["Liga dos Campeões de Futebol Feminino"],
                    "sportType": "Football",
                    "competition": None,
                    "isLive": False,
                    "isReplay": False,
                    "startAt": "2026-12-17T03:30:00Z",
                    "endAt": "2026-12-17T05:30:00Z",
                    "matchupKey": "barcelona|bayern de munique",
                },
                schedule,
                channel_id="ESPN.br",
                channel_name="ESPN Brasil",
            )
            self.assertFalse(br_replay["isLive"])
            self.assertTrue(br_replay["isReplay"])

            us_cbs_stale = build_web_data.enrich_program_with_soccer_schedule(
                {
                    "title": "UEFA Women's Champions League Soccer",
                    "description": "Barcelona at Bayern Munich from Allianz Arena",
                    "categories": [],
                    "sportType": "Football",
                    "competition": "Champions League",
                    "isLive": False,
                    "isReplay": False,
                    "startAt": "2026-12-16T20:00:00Z",
                    "endAt": "2026-12-16T22:00:00Z",
                },
                schedule,
                channel_id="CBSSportsNetworkUSA.us",
                channel_name="CBS Sports Network",
            )
            self.assertEqual(us_cbs_stale["competition"], "Women's Champions League")

            bare_live = {
                "title": "Bayern Munich vs Barcelona",
                "categories": ["Football"],
                "sportType": "Football",
                "competition": "Champions League",
                "isLive": False,
                "isReplay": False,
                "startAt": "2026-12-16T20:00:00Z",
                "endAt": "2026-12-16T22:00:00Z",
                "matchupKey": "barcelona|bayern munich",
            }
            build_web_data.apply_soccer_schedule_filter(bare_live, schedule)
            self.assertTrue(bare_live["isLive"])
            self.assertFalse(bare_live["isReplay"])
            self.assertEqual(bare_live["competition"], "Women's Champions League")


if __name__ == "__main__":
    unittest.main()
