import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from scripts import build_live_sports


class BuildLiveSportsTest(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 9, 18, 12, 0, tzinfo=timezone.utc)

    def _write_payload(self, directory: Path, filename: str, country: str, channels: list[dict]) -> None:
        (directory / filename).write_text(
            json.dumps(
                {
                    "country": country,
                    "countryName": country,
                    "channels": channels,
                }
            ),
            encoding="utf-8",
        )

    def test_uncapped_collection_and_replays_filtered(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            programs = []
            for idx in range(15):
                start = (self.now + timedelta(minutes=30 * idx)).isoformat().replace("+00:00", "Z")
                end = (self.now + timedelta(minutes=30 * idx + 120)).isoformat().replace("+00:00", "Z")
                programs.append(
                    {
                        "title": f"TeamA{idx} vs TeamB{idx}",
                        "sportType": "Football",
                        "isLive": True,
                        "isReplay": False,
                        "startAt": start,
                        "endAt": end,
                    }
                )
            programs.append(
                {
                    "title": "TeamA0 vs TeamB0",
                    "sportType": "Football",
                    "isReplay": True,
                    "isLive": False,
                    "startAt": "2026-09-18T18:00:00Z",
                    "endAt": "2026-09-18T20:00:00Z",
                }
            )
            programs.append(
                {
                    "title": "Sports Documentary",
                    "categories": ["Documentary"],
                    "sportType": "Football",
                    "isLive": True,
                    "startAt": "2026-09-18T14:00:00Z",
                    "endAt": "2026-09-18T15:00:00Z",
                }
            )
            us_programs = []
            for idx in range(12):
                start = (self.now + timedelta(hours=1, minutes=20 * idx)).isoformat().replace("+00:00", "Z")
                end = (self.now + timedelta(hours=3, minutes=20 * idx)).isoformat().replace("+00:00", "Z")
                us_programs.append(
                    {
                        "title": f"Lakers vs Celtics {idx}",
                        "sportType": "Basketball",
                        "isLive": True,
                        "startAt": start,
                        "endAt": end,
                    }
                )
            self._write_payload(data_dir, "premium-UK.json", "UK", [{"id": "Sky.uk", "name": "Sky Sports", "programs": programs}])
            self._write_payload(data_dir, "premium-US.json", "US", [{"id": "ESPN.us", "name": "ESPN", "programs": us_programs}])

            payload = build_live_sports.build_live_sports_payload(data_dir, now=self.now)

        self.assertEqual(payload["eventCount"], 27)
        self.assertEqual(len(payload["picks"]), 27)
        titles = {event["title"] for event in payload["picks"]}
        self.assertNotIn("Sports Documentary", titles)

    def test_cross_country_simulcasts_group_and_distant_matches_stay_separate(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            self._write_payload(
                data_dir,
                "premium-UK.json",
                "UK",
                [
                    {
                        "id": "SkySportsMainEvent.uk",
                        "name": "Sky Sports Main Event",
                        "canonicalNetworkId": "sky_sports_main_event_uk",
                        "programs": [
                            {
                                "title": "Premier League: Arsenal vs Chelsea",
                                "sportType": "Football",
                                "competition": "Premier League",
                                "matchupKey": "arsenal|chelsea",
                                "isLive": True,
                                "startAt": "2026-09-18T15:00:00Z",
                                "endAt": "2026-09-18T17:00:00Z",
                            },
                            {
                                "title": "Premier League: Arsenal vs Chelsea",
                                "sportType": "Football",
                                "matchupKey": "arsenal|chelsea",
                                "isLive": True,
                                "startAt": "2026-09-19T18:00:00Z",
                                "endAt": "2026-09-19T20:00:00Z",
                            },
                        ],
                    }
                ],
            )
            self._write_payload(
                data_dir,
                "premium-FR.json",
                "FR",
                [
                    {
                        "id": "CanalPlusFoot.fr",
                        "name": "CANAL+FOOT",
                        "canonicalNetworkId": "canal_plus_foot_fr",
                        "programs": [
                            {
                                "title": "En direct : Arsenal / Chelsea",
                                "sportType": "Football",
                                "matchupKey": "arsenal|chelsea",
                                "isLive": True,
                                "startAt": "2026-09-18T15:10:00Z",
                                "endAt": "2026-09-18T17:05:00Z",
                            }
                        ],
                    }
                ],
            )
            self._write_payload(
                data_dir,
                "US.json",
                "US",
                [
                    {
                        "id": "tvguide:UFCBox.us",
                        "name": "UFC PPV",
                        "programs": [
                            {
                                "title": "UFC 320: Fighter A vs Fighter B",
                                "sportType": "Combat sports",
                                "isLive": True,
                                "isPPV": True,
                                "startAt": "2026-09-18T22:00:00Z",
                                "endAt": "2026-09-19T01:00:00Z",
                            }
                        ],
                    }
                ],
            )

            out_file = data_dir / "live-sports.json"
            payload = build_live_sports.build_live_sports_payload(data_dir, now=self.now)
            build_live_sports.write_live_sports_output(payload, out_file)
            reloaded = json.loads(out_file.read_text(encoding="utf-8"))

        # Second Arsenal vs Chelsea is a repeat within the same country (>30m later) so filtered out, leaving 2 events:
        self.assertEqual(reloaded["eventCount"], 2)
        soccer, ppv = reloaded["picks"]
        self.assertEqual(len(soccer["channels"]), 2)
        self.assertEqual({ch["country"] for ch in soccer["channels"]}, {"UK", "FR"})
        self.assertEqual(soccer["channels"][0]["canonicalNetworkId"], "canal_plus_foot_fr")
        self.assertEqual(soccer["channels"][1]["canonicalNetworkId"], "sky_sports_main_event_uk")
        self.assertTrue(ppv["isPPV"])

    def test_uk_fr_team_aliases_merge_and_false_positives_stay_excluded(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            self._write_payload(
                data_dir,
                "premium-UK.json",
                "UK",
                [
                    {
                        "id": "SkySportsMainEvent.uk",
                        "name": "Sky Sports Main Event",
                        "canonicalNetworkId": "sky_sports_main_event_uk",
                        "programs": [
                            {
                                "title": "Live: SNF",
                                "subtitle": "Newcastle v Arsenal 21.11",
                                "categories": [],
                                "startAt": "2026-09-18T17:30:00Z",
                                "endAt": "2026-09-18T19:30:00Z",
                            },
                            {
                                "title": "PL Greatest Games",
                                "subtitle": "West Ham v Man Utd 2011",
                                "categories": ["Sports"],
                                "startAt": "2026-09-18T20:00:00Z",
                                "endAt": "2026-09-18T21:00:00Z",
                            },
                        ],
                    }
                ],
            )
            self._write_payload(
                data_dir,
                "premium-FR.json",
                "FR",
                [
                    {
                        "id": "CanalPlusFoot.fr",
                        "name": "CANAL+FOOT",
                        "canonicalNetworkId": "canal_plus_foot_fr",
                        "programs": [
                            {
                                "title": "Newcastle United / Arsenal",
                                "subtitle": "Premier League - 12e journée",
                                "sportType": "Football",
                                "competition": "Premier League",
                                "isLive": True,
                                "startAt": "2026-09-18T17:30:00Z",
                                "endAt": "2026-09-18T19:30:00Z",
                            }
                        ],
                    },
                    {
                        "id": "CanalPlusBoxOffice.fr",
                        "name": "CANAL+ BOX OFFICE",
                        "programs": [
                            {
                                "title": "Classe moyenne",
                                "categories": ["Film"],
                                "startAt": "2026-09-18T18:00:00Z",
                                "endAt": "2026-09-18T20:00:00Z",
                            }
                        ],
                    },
                ],
            )

            payload = build_live_sports.build_live_sports_payload(data_dir, now=self.now)

        self.assertEqual(payload["eventCount"], 1)
        event = payload["picks"][0]
        self.assertEqual(event["matchupKey"], "arsenal|newcastle united")
        self.assertEqual({ch["country"] for ch in event["channels"]}, {"FR", "UK"})

    def test_60_hour_lookahead_boundary(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            inside_start = (self.now + timedelta(hours=60, seconds=-1)).isoformat().replace("+00:00", "Z")
            inside_end = (self.now + timedelta(hours=62)).isoformat().replace("+00:00", "Z")
            outside_start = (self.now + timedelta(hours=60)).isoformat().replace("+00:00", "Z")
            outside_end = (self.now + timedelta(hours=62)).isoformat().replace("+00:00", "Z")
            self._write_payload(
                data_dir,
                "premium-UK.json",
                "UK",
                [
                    {
                        "id": "Sky.uk",
                        "name": "Sky Sports",
                        "programs": [
                            {
                                "title": "Team Inside vs Team B",
                                "sportType": "Football",
                                "isLive": True,
                                "startAt": inside_start,
                                "endAt": inside_end,
                            },
                            {
                                "title": "Team Outside vs Team D",
                                "sportType": "Football",
                                "isLive": True,
                                "startAt": outside_start,
                                "endAt": outside_end,
                            },
                        ],
                    }
                ],
            )

            payload = build_live_sports.build_live_sports_payload(data_dir, now=self.now)

        self.assertEqual([event["title"] for event in payload["picks"]], ["Team Inside vs Team B"])

    def test_trims_uefa_champions_league_prefix_from_event_titles(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            self._write_payload(
                data_dir,
                "premium-UK.json",
                "UK",
                [
                    {
                        "id": "TNTSports1.uk",
                        "name": "TNT Sports 1",
                        "programs": [
                            {
                                "title": "UEFA Champions League: Arsenal vs Real Madrid",
                                "sportType": "Football",
                                "competition": "Champions League",
                                "isLive": True,
                                "startAt": "2026-09-18T18:00:00Z",
                                "endAt": "2026-09-18T20:00:00Z",
                            },
                            {
                                "title": "UEFA Champions League",
                                "subtitle": "Barcelona vs Man City",
                                "sportType": "Football",
                                "competition": "Champions League",
                                "isLive": True,
                                "startAt": "2026-09-18T20:00:00Z",
                                "endAt": "2026-09-18T22:00:00Z",
                            },
                        ],
                    }
                ],
            )

            payload = build_live_sports.build_live_sports_payload(data_dir, now=self.now)

        self.assertEqual(
            [event["title"] for event in payload["picks"]],
            ["Arsenal vs Real Madrid", "Barcelona vs Man City"],
        )
        self.assertEqual([event["competition"] for event in payload["picks"]], ["Champions League", "Champions League"])
        self.assertEqual(
            [event["channels"][0]["sourceTitle"] for event in payload["picks"]],
            ["UEFA Champions League: Arsenal vs Real Madrid", "UEFA Champions League"],
        )

    def test_soccer_schedule_promotes_es_mx_tr_and_skips_preshow_earliest(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            schedule_file = root / "soccer-schedule.json"
            schedule_file.write_text(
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
            soccer_schedule = build_live_sports.load_soccer_schedule(schedule_file)
            self._write_payload(
                root,
                "premium-ES.json",
                "ES",
                [
                    {
                        "id": "MLALIGA.es",
                        "name": "M LALIGA",
                        "programs": [
                            {
                                "title": "LaLiga EA Sports - T16, E07: Málaga CF-FC Barcelona",
                                "subtitle": "LaLiga EA Sports",
                                "categories": ["Fútbol"],
                                "sportType": "Football",
                                "competition": "LaLiga",
                                "isLive": False,
                                "startAt": "2026-12-12T17:24:00Z",
                                "endAt": "2026-12-12T19:30:00Z",
                            }
                        ],
                    }
                ],
            )
            self._write_payload(
                root,
                "premium-TR.json",
                "TR",
                [
                    {
                        "id": "SSport.tr",
                        "name": "S SPORT",
                        "programs": [
                            {
                                "title": "Malaga - Barcelona",
                                "categories": ["Spor"],
                                "sportType": "Football",
                                "competition": "LaLiga",
                                "isLive": False,
                                "startAt": "2026-12-12T17:30:00Z",
                                "endAt": "2026-12-12T19:30:00Z",
                            }
                        ],
                    }
                ],
            )
            self._write_payload(
                root,
                "premium-MX.json",
                "MX",
                [
                    {
                        "id": "SkySports16.mx",
                        "name": "Canal Sky Sports 16",
                        "programs": [
                            {
                                "title": "Levante vs. Alavés",
                                "categories": [],
                                "sportType": None,
                                "competition": None,
                                "isLive": True,
                                "startAt": "2026-12-12T12:15:00Z",
                                "endAt": "2026-12-12T13:00:00Z",
                            },
                            {
                                "title": "Levante vs. Alavés",
                                "categories": [],
                                "sportType": None,
                                "competition": None,
                                "isLive": True,
                                "startAt": "2026-12-12T13:00:00Z",
                                "endAt": "2026-12-12T15:00:00Z",
                            },
                        ],
                    }
                ],
            )

            now = datetime(2026, 12, 12, 10, 0, tzinfo=timezone.utc)
            payload = build_live_sports.build_live_sports_payload(root, now=now, soccer_schedule=soccer_schedule)

        by_matchup = {ev["matchupKey"]: ev for ev in payload["picks"]}
        self.assertIn("barcelona|malaga", by_matchup)
        self.assertEqual({ch["country"] for ch in by_matchup["barcelona|malaga"]["channels"]}, {"ES", "TR"})
        self.assertIn("alaves|levante", by_matchup)
        self.assertEqual(by_matchup["alaves|levante"]["competition"], "LaLiga")
        self.assertEqual(by_matchup["alaves|levante"]["channels"][0]["startAt"], "2026-12-12T13:00:00Z")

    def test_excludes_darts_snooker_ncaa_and_water_sports(self):
        start = "2026-09-18T15:00:00Z"
        end = "2026-09-18T17:00:00Z"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._write_payload(
                root,
                "premium-UK.json",
                "UK",
                [
                    {
                        "id": "SkySportsMainEvent.uk",
                        "name": "Sky Sports Main Event",
                        "programs": [
                            {
                                "title": "World Darts Championship",
                                "subtitle": "Day 2",
                                "sportType": "Darts",
                                "competition": "Formula 1",
                                "categories": ["Darts"],
                                "isLive": True,
                                "startAt": start,
                                "endAt": end,
                            },
                            {
                                "title": "Live Snooker: Shoot Out",
                                "sportType": "Snooker",
                                "categories": ["Snooker"],
                                "isLive": True,
                                "startAt": start,
                                "endAt": end,
                            },
                            {
                                "title": "Live: Ultimate Pool",
                                "subtitle": "Group 2",
                                "sportType": "Snooker",
                                "categories": ["Sports"],
                                "isLive": True,
                                "startAt": start,
                                "endAt": end,
                            },
                            {
                                "title": "College Basketball: Louisville at Kentucky",
                                "sportType": "Basketball",
                                "competition": "NCAA",
                                "isLive": True,
                                "startAt": start,
                                "endAt": end,
                            },
                            {
                                "title": "College Hockey: Minnesota-Duluth at North Dakota",
                                "sportType": "Hockey",
                                "competition": "NCAA",
                                "isLive": True,
                                "startAt": start,
                                "endAt": end,
                            },
                            {
                                "title": "Women's College Soccer: NCAA Tournament",
                                "sportType": "Football",
                                "competition": "NCAA",
                                "isLive": True,
                                "startAt": start,
                                "endAt": end,
                            },
                            {
                                "title": "Voile : Grand Prix d'Abu Dhabi",
                                "sportType": "Watersports",
                                "competition": "SailGP",
                                "isLive": True,
                                "startAt": start,
                                "endAt": end,
                            },
                            {
                                "title": "Swimming World Championships",
                                "sportType": "Sports",
                                "categories": ["Swimming"],
                                "isLive": True,
                                "startAt": start,
                                "endAt": end,
                            },
                            {
                                "title": "Olympic Diving Final",
                                "sportType": "Sports",
                                "isLive": True,
                                "startAt": start,
                                "endAt": end,
                            },
                            {
                                "title": "World Rowing Cup",
                                "sportType": "Sports",
                                "isLive": True,
                                "startAt": start,
                                "endAt": end,
                            },
                            {
                                "title": "WSL Surfing Pipeline",
                                "sportType": "Sports",
                                "isLive": True,
                                "startAt": start,
                                "endAt": end,
                            },
                            {
                                "title": "Water Polo Final",
                                "sportType": "Sports",
                                "isLive": True,
                                "startAt": start,
                                "endAt": end,
                            },
                            {
                                "title": "Liverpool vs Chelsea",
                                "description": "Live Premier League clash after a diving header.",
                                "sportType": "Football",
                                "competition": "Premier League",
                                "isLive": True,
                                "startAt": start,
                                "endAt": end,
                            },
                            {
                                "title": "Lakers vs Celtics",
                                "sportType": "Basketball",
                                "competition": "NBA",
                                "isLive": True,
                                "startAt": start,
                                "endAt": end,
                            },
                            {
                                "title": "Oilers vs Senators",
                                "sportType": "Hockey",
                                "competition": "NHL",
                                "isLive": True,
                                "startAt": start,
                                "endAt": end,
                            },
                            {
                                "title": "Cardiff vs Bath",
                                "subtitle": "Pool B",
                                "sportType": "Rugby",
                                "isLive": True,
                                "startAt": start,
                                "endAt": end,
                            },
                        ],
                    }
                ],
            )
            payload = build_live_sports.build_live_sports_payload(root, now=self.now)

        titles = {event["title"] for event in payload["picks"]}
        self.assertEqual(
            titles,
            {"Liverpool vs Chelsea", "Lakers vs Celtics", "Oilers vs Senators", "Cardiff vs Bath"},
        )

    def test_womens_champions_league_uses_distinct_competition_and_filters_replay(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            schedule_path = root / "soccer-schedule.json"
            schedule_path.write_text(
                json.dumps(
                    {
                        "generatedAt": "2026-09-18T12:00:00Z",
                        "source": "espn-soccer-all-scoreboard",
                        "window": {"startDate": "2026-09-18", "endDate": "2026-09-19"},
                        "fixtures": [
                            {
                                "id": "401916972",
                                "kickoffAt": "2026-09-18T20:00:00Z",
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
            schedule = build_live_sports.load_soccer_schedule(schedule_path)
            self._write_payload(
                root,
                "premium-BR.json",
                "BR",
                [
                    {
                        "id": "ESPN.us",
                        "name": "ESPN",
                        "programs": [
                            {
                                "title": "UEFA Women's Champions League: Bayern Munich vs Barcelona",
                                "description": "Live UWCL matchday 6.",
                                "categories": ["Liga dos Campeões de Futebol Feminino"],
                                "sportType": "Football",
                                "competition": None,
                                "isLive": True,
                                "isReplay": False,
                                "startAt": "2026-09-18T19:45:00Z",
                                "endAt": "2026-09-18T22:00:00Z",
                                "matchupKey": "barcelona|bayern de munique",
                            },
                            {
                                "title": "Bayern Munich vs Barcelona",
                                "description": "Replay coverage.",
                                "categories": ["Liga dos Campeões de Futebol Feminino"],
                                "sportType": "Football",
                                "competition": None,
                                "isLive": False,
                                "isReplay": False,
                                "startAt": "2026-09-19T03:30:00Z",
                                "endAt": "2026-09-19T05:30:00Z",
                                "matchupKey": "barcelona|bayern de munique",
                            },
                        ],
                    }
                ],
            )
            payload = build_live_sports.build_live_sports_payload(root, now=self.now, soccer_schedule=schedule)

        self.assertEqual(len(payload["picks"]), 1)
        event = payload["picks"][0]
        self.assertEqual(event["title"], "Bayern Munich vs Barcelona")
        self.assertEqual(event["competition"], "Women's Champions League")
        self.assertEqual(event["startAt"], "2026-09-18T19:45:00Z")


if __name__ == "__main__":
    unittest.main()
