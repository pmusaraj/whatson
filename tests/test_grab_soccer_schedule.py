from datetime import date, datetime, timezone
import unittest

from scripts.grab_soccer_schedule import build_schedule_payload, parse_fixtures


class GrabSoccerScheduleTest(unittest.TestCase):
    def test_parses_orders_home_away_deduplicates_and_formats_window(self):
        pages = [
            {
                "events": [
                    {
                        "id": "1002",
                        "date": "2026-11-29T16:30Z",
                        "season": {"slug": "2026-27-english-premier-league"},
                        "competitions": [
                            {
                                "competitors": [
                                    {
                                        "homeAway": "away",
                                        "team": {
                                            "displayName": "Manchester City",
                                            "shortDisplayName": "Man City",
                                            "name": "Manchester City",
                                        },
                                    },
                                    {
                                        "homeAway": "home",
                                        "team": {
                                            "displayName": "Arsenal",
                                            "shortDisplayName": "Arsenal",
                                            "name": "Arsenal",
                                        },
                                    },
                                ]
                            }
                        ],
                    },
                    {
                        "id": "invalid-no-teams",
                        "date": "2026-11-29T12:00Z",
                        "competitions": [{"competitors": []}],
                    },
                ]
            },
            {
                "events": [
                    {
                        "id": "1002",
                        "date": "2026-11-29T16:30:00Z",
                        "season": {"slug": "2026-27-english-premier-league"},
                        "status": {"type": {"state": "pre"}},
                        "competitions": [
                            {
                                "competitors": [
                                    {
                                        "homeAway": "home",
                                        "team": {
                                            "id": "359",
                                            "displayName": "Arsenal",
                                            "shortDisplayName": "Arsenal",
                                            "name": "Arsenal",
                                        },
                                    },
                                    {
                                        "homeAway": "away",
                                        "team": {
                                            "id": "382",
                                            "displayName": "Manchester City",
                                            "shortDisplayName": "Man City",
                                            "name": "Manchester City",
                                        },
                                    },
                                ]
                            }
                        ],
                    },
                    {
                        "id": "1001",
                        "date": "2026-11-28T20:00Z",
                        "season": {"slug": "2026-27-portuguese-primeira-liga"},
                        "competitions": [
                            {
                                "competitors": [
                                    {
                                        "homeAway": "home",
                                        "team": {
                                            "displayName": "FC Porto",
                                            "shortDisplayName": "FC Porto",
                                            "name": "FC Porto",
                                        },
                                    },
                                    {
                                        "homeAway": "away",
                                        "team": {
                                            "displayName": "Sporting CP",
                                            "shortDisplayName": "Sporting",
                                            "name": "Sporting CP",
                                        },
                                    },
                                ]
                            }
                        ],
                    },
                ]
            },
        ]

        fixtures = parse_fixtures(pages)
        self.assertEqual([f["id"] for f in fixtures], ["1001", "1002"])
        self.assertEqual(fixtures[0]["homeTeamId"], "")
        self.assertEqual(fixtures[0]["awayTeamId"], "")
        self.assertEqual(fixtures[0]["status"], "")
        self.assertEqual(fixtures[1]["home"], "Arsenal")
        self.assertEqual(fixtures[1]["away"], "Manchester City")
        self.assertEqual(fixtures[1]["awayShort"], "Man City")
        self.assertEqual(fixtures[1]["kickoffAt"], "2026-11-29T16:30:00Z")
        self.assertEqual(fixtures[1]["homeTeamId"], "359")
        self.assertEqual(fixtures[1]["awayTeamId"], "382")
        self.assertEqual(fixtures[1]["status"], "pre")

        payload = build_schedule_payload(
            pages,
            start_date=date(2026, 11, 28),
            days=5,
            now=datetime(2026, 11, 29, 10, 0, tzinfo=timezone.utc),
        )
        self.assertEqual(payload["source"], "espn-soccer-all-scoreboard")
        self.assertEqual(payload["window"], {"startDate": "2026-11-28", "endDate": "2026-12-02"})
        self.assertEqual(payload["fixtureCount"], 2)

    def test_raises_when_all_pages_have_no_fixtures(self):
        with self.assertRaises(ValueError):
            parse_fixtures([{"events": []}, {}])

    def test_extracts_espn_league_id_from_uid_with_empty_fallback(self):
        pages = [
            {
                "events": [
                    {
                        "id": "401916972",
                        "uid": "s:600~l:19483~e:401916972",
                        "date": "2026-12-16T20:00Z",
                        "season": {"slug": "league-phase"},
                        "status": {"type": {"state": "pre"}},
                        "competitions": [
                            {
                                "competitors": [
                                    {"homeAway": "home", "team": {"displayName": "Bayern Munich"}},
                                    {"homeAway": "away", "team": {"displayName": "Barcelona"}},
                                ]
                            }
                        ],
                    },
                    {
                        "id": "401915284",
                        "uid": "s:600~l:775~e:401915284",
                        "date": "2026-12-08T20:00Z",
                        "season": {"slug": "league-phase"},
                        "status": {"type": {"state": "post"}},
                        "competitions": [
                            {
                                "competitors": [
                                    {"homeAway": "home", "team": {"displayName": "Bayern Munich"}},
                                    {"homeAway": "away", "team": {"displayName": "Slavia Prague"}},
                                ]
                            }
                        ],
                    },
                    {
                        "id": "no-uid",
                        "date": "2026-12-16T18:00Z",
                        "season": {"slug": "2026-27-laliga"},
                        "competitions": [
                            {
                                "competitors": [
                                    {"homeAway": "home", "team": {"displayName": "Sevilla"}},
                                    {"homeAway": "away", "team": {"displayName": "Real Betis"}},
                                ]
                            }
                        ],
                    },
                ]
            }
        ]
        fixtures = {item["id"]: item for item in parse_fixtures(pages)}
        self.assertEqual(fixtures["401916972"]["leagueId"], "19483")
        self.assertEqual(fixtures["401915284"]["leagueId"], "775")
        self.assertEqual(fixtures["no-uid"]["leagueId"], "")


if __name__ == "__main__":
    unittest.main()
