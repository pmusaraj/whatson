import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from scripts import build_live_soccer_radio


class BuildLiveSoccerRadioTest(unittest.TestCase):
    def setUp(self):
        # Saturday 2026-11-21 14:30 UTC
        self.now = datetime(2026, 11, 21, 14, 30, tzinfo=timezone.utc)
        self.stations_path = Path(__file__).resolve().parents[1] / "data" / "radio-multiplex-stations.json"

    def test_real_station_registry_schema_and_no_urls(self):
        languages, stations = build_live_soccer_radio.load_station_registry(self.stations_path)
        self.assertEqual(set(languages), {"en", "fr", "es", "it", "pt"})
        self.assertEqual(len(stations), 24)

        seen_ids = set()
        for station in stations:
            sid = station["stationId"]
            self.assertNotIn(sid, seen_ids)
            seen_ids.add(sid)
            self.assertIn(station["language"], {"en", "fr", "es", "it", "pt"})
            self.assertIn(station["mediaKind"], {"radio_only", "visual_radio", "tv_multiplex"})
            self.assertTrue(station["competitions"])
            self.assertTrue(station["aliases"])
            self.assertTrue(station["tvgIds"])
            serialized = json.dumps(station)
            self.assertNotIn("http://", serialized)
            self.assertNotIn("https://", serialized)

        self.assertIn("radio:uk:talksport-2", seen_ids)

    def test_matches_competitions_clusters_multiplexes_and_gates_sky_sports_news(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data_dir = root / "web_data"
            data_dir.mkdir()

            soccer_schedule = root / "soccer-schedule.json"
            soccer_schedule.write_text(
                json.dumps(
                    {
                        "generatedAt": "2026-11-21T12:00:00Z",
                        "window": {"startDate": "2026-11-20", "endDate": "2026-11-25"},
                        "fixtures": [
                            {
                                "id": "laliga-1",
                                "kickoffAt": "2026-11-21T15:15:00Z",
                                "seasonSlug": "2026-27-spanish-laliga",
                                "home": "Real Madrid",
                                "away": "Barcelona",
                                "homeTeamId": "86",
                                "awayTeamId": "83",
                            },
                            {
                                "id": "laliga-2",
                                "kickoffAt": "2026-11-21T17:30:00Z",
                                "seasonSlug": "2026-27-spanish-laliga",
                                "home": "Sevilla",
                                "away": "Real Betis",
                                "homeTeamId": "243",
                                "awayTeamId": "244",
                            },
                            {
                                "id": "epl-sat",
                                "kickoffAt": "2026-11-21T15:00:00Z",
                                "seasonSlug": "2026-27-english-premier-league",
                                "home": "Arsenal",
                                "away": "Chelsea",
                                "homeTeamId": "359",
                                "awayTeamId": "363",
                            },
                            {
                                "id": "epl-sun",
                                "kickoffAt": "2026-11-22T16:30:00Z",
                                "seasonSlug": "2026-27-english-premier-league",
                                "home": "Liverpool",
                                "away": "Manchester United",
                                "homeTeamId": "364",
                                "awayTeamId": "360",
                            },
                            {
                                "id": "pt-1",
                                "kickoffAt": "2026-11-21T20:30:00Z",
                                "seasonSlug": "2026-27-portuguese-primeira-liga",
                                "home": "Benfica",
                                "away": "FC Porto",
                            },
                            {
                                "id": "br-1",
                                "kickoffAt": "2026-11-21T21:00:00Z",
                                "seasonSlug": "2026-brazilian-serie-a",
                                "home": "Flamengo",
                                "away": "Palmeiras",
                            },
                            {
                                "id": "it-1",
                                "kickoffAt": "2026-11-21T19:45:00Z",
                                "seasonSlug": "2026-27-italian-serie-a",
                                "home": "Inter",
                                "away": "AC Milan",
                            },
                            {
                                "id": "fr-1",
                                "kickoffAt": "2026-11-21T20:00:00Z",
                                "seasonSlug": "2026-27-french-ligue-1",
                                "home": "Paris Saint-Germain",
                                "away": "Marseille",
                            },
                            {
                                "id": "ucl-1",
                                "kickoffAt": "2026-11-23T20:00:00Z",
                                "seasonSlug": "2026-27-uefa-champions-league",
                                "home": "Bayern Munich",
                                "away": "Real Madrid",
                            },
                        ],
                    }
                ),
                encoding="utf-8",
            )

            # Sky Sports News has Soccer Saturday only on Saturday 15:00-18:00, and regular news on Sunday
            (data_dir / "premium-UK.json").write_text(
                json.dumps(
                    {
                        "country": "UK",
                        "channels": [
                            {
                                "id": "SkySportsNews.uk",
                                "name": "Sky Sports News HD",
                                "programs": [
                                    {
                                        "title": "Soccer Saturday",
                                        "startAt": "2026-11-21T15:00:00Z",
                                        "endAt": "2026-11-21T18:00:00Z",
                                    },
                                    {
                                        "title": "Sky Sports News",
                                        "startAt": "2026-11-22T16:00:00Z",
                                        "endAt": "2026-11-22T19:00:00Z",
                                    },
                                ],
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )

            payload = build_live_soccer_radio.build_live_soccer_radio_payload(
                stations_path=self.stations_path,
                soccer_schedule_path=soccer_schedule,
                live_sports_path=data_dir / "live-sports.json",
                data_dir=data_dir,
                now=self.now,
                lookahead_hours=60,
            )

        events_by_id = {ev["id"]: ev for ev in payload["events"]}
        self.assertEqual(payload["eventCount"], 9)

        # LaLiga gets Spanish stations + RMC Talk Sport (since RMC covers LaLiga)
        self.assertIn("radio:es:cadena-ser", events_by_id["soccer-laliga-1"]["radioStationIds"])
        self.assertIn("radio:es:rne-nacional", events_by_id["soccer-laliga-1"]["radioStationIds"])
        self.assertEqual(events_by_id["soccer-laliga-1"]["homeTeamId"], "86")

        # Sky Sports News matches Saturday EPL during Soccer Saturday, NOT Sunday EPL
        self.assertIn("radio:uk:sky-sports-news", events_by_id["soccer-epl-sat"]["radioStationIds"])
        self.assertIn("radio:uk:talksport", events_by_id["soccer-epl-sat"]["radioStationIds"])
        self.assertNotIn("radio:uk:sky-sports-news", events_by_id["soccer-epl-sun"]["radioStationIds"])
        self.assertIn("radio:uk:talksport", events_by_id["soccer-epl-sun"]["radioStationIds"])

        # PT, BR, IT, FR, UCL
        self.assertIn("radio:pt:rtp-antena1", events_by_id["soccer-pt-1"]["radioStationIds"])
        self.assertIn("radio:pt:radio-renascenca", events_by_id["soccer-pt-1"]["radioStationIds"])
        self.assertIn("radio:br:jovem-pan", events_by_id["soccer-br-1"]["radioStationIds"])
        self.assertIn("radio:br:radio-bandeirantes", events_by_id["soccer-br-1"]["radioStationIds"])
        self.assertIn("radio:it:radio-sportiva", events_by_id["soccer-it-1"]["radioStationIds"])
        self.assertIn("radio:it:7-gold", events_by_id["soccer-it-1"]["radioStationIds"])
        self.assertIn("radio:fr:rmc-talk-sport", events_by_id["soccer-fr-1"]["radioStationIds"])
        self.assertIn("radio:fr:rtl", events_by_id["soccer-fr-1"]["radioStationIds"])
        self.assertIn("radio:fr:lequipe", events_by_id["soccer-fr-1"]["radioStationIds"])
        self.assertIn("radio:es:cadena-ser", events_by_id["soccer-ucl-1"]["radioStationIds"])
        self.assertIn("radio:pt:rtp-antena1", events_by_id["soccer-ucl-1"]["radioStationIds"])

        # Cadena SER clusters the two Saturday LaLiga games (15:15..17:15 and 17:30..19:30, 15m gap <= 90m)
        ser_multiplexes = [
            m for m in payload["activeMultiplexes"] if m["stationId"] == "radio:es:cadena-ser"
        ]
        self.assertEqual(len(ser_multiplexes), 2)  # Saturday LaLiga cluster + Monday UCL
        sat_cluster = ser_multiplexes[0]
        self.assertEqual(sat_cluster["eventCount"], 2)
        self.assertEqual(sat_cluster["eventIds"], ["soccer-laliga-1", "soccer-laliga-2"])
        self.assertEqual(sat_cluster["summaryTitle"], "Real Madrid vs Barcelona + 1 more")
        self.assertEqual(sat_cluster["startAt"], "2026-11-21T15:15:00Z")
        self.assertEqual(sat_cluster["endAt"], "2026-11-21T19:30:00Z")

    def test_falls_back_to_live_sports_when_soccer_schedule_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data_dir = root / "web_data"
            data_dir.mkdir()
            live_sports = data_dir / "live-sports.json"
            live_sports.write_text(
                json.dumps(
                    {
                        "generatedAt": "2026-11-21T14:00:00Z",
                        "eventCount": 2,
                        "picks": [
                            {
                                "id": "live-1",
                                "title": "Real Madrid vs Barcelona",
                                "sportType": "Football",
                                "competition": "La Liga",
                                "matchupKey": "barcelona|real madrid",
                                "startAt": "2026-11-21T15:00:00Z",
                                "endAt": "2026-11-21T17:00:00Z",
                            },
                            {
                                "id": "live-2",
                                "title": "Lakers vs Celtics",
                                "sportType": "Basketball",
                                "competition": "NBA",
                                "startAt": "2026-11-21T15:00:00Z",
                                "endAt": "2026-11-21T17:30:00Z",
                            },
                        ],
                    }
                ),
                encoding="utf-8",
            )

            payload = build_live_soccer_radio.build_live_soccer_radio_payload(
                stations_path=self.stations_path,
                soccer_schedule_path=root / "missing-soccer-schedule.json",
                live_sports_path=live_sports,
                data_dir=data_dir,
                now=self.now,
            )

        self.assertEqual(payload["eventCount"], 1)
        self.assertEqual(payload["events"][0]["title"], "Real Madrid vs Barcelona")
        self.assertIn("radio:es:cadena-ser", payload["events"][0]["radioStationIds"])

    def test_live_sports_fallback_rejects_non_soccer_champions_league_and_ncaa(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data_dir = root / "web_data"
            data_dir.mkdir()
            live_sports = data_dir / "live-sports.json"
            live_sports.write_text(
                json.dumps(
                    {
                        "generatedAt": "2026-11-21T14:00:00Z",
                        "eventCount": 5,
                        "picks": [
                            {
                                "id": "live-wse",
                                "title": "SLB x CH Bigues I Riells - WSE Champions League (Direto)",
                                "sportType": "Hockey",
                                "competition": "Champions League",
                                "startAt": "2026-11-21T15:00:00Z",
                                "endAt": "2026-11-21T17:00:00Z",
                            },
                            {
                                "id": "live-ehf",
                                "title": "EHF Champions League: Barcelona vs Kiel",
                                "sportType": None,
                                "competition": "Champions League",
                                "startAt": "2026-11-21T15:00:00Z",
                                "endAt": "2026-11-21T17:00:00Z",
                            },
                            {
                                "id": "live-wse-blank",
                                "title": "WSE Champions League: Porto vs Barcelos",
                                "sportType": "",
                                "competition": "Champions League",
                                "startAt": "2026-11-21T15:00:00Z",
                                "endAt": "2026-11-21T17:00:00Z",
                            },
                            {
                                "id": "live-ncaa",
                                "title": "Women's College Soccer: NCAA Tournament",
                                "sportType": "Football",
                                "competition": "NCAA",
                                "matchupKey": "duke|vanderbilt",
                                "startAt": "2026-11-21T15:00:00Z",
                                "endAt": "2026-11-21T17:00:00Z",
                            },
                            {
                                "id": "live-ucl",
                                "title": "Arsenal vs Real Madrid",
                                "sportType": "Football",
                                "competition": "Champions League",
                                "matchupKey": "arsenal|real madrid",
                                "startAt": "2026-11-21T15:00:00Z",
                                "endAt": "2026-11-21T17:00:00Z",
                            },
                        ],
                    }
                ),
                encoding="utf-8",
            )

            payload = build_live_soccer_radio.build_live_soccer_radio_payload(
                stations_path=self.stations_path,
                soccer_schedule_path=root / "missing-soccer-schedule.json",
                live_sports_path=live_sports,
                data_dir=data_dir,
                now=self.now,
            )

        self.assertEqual(payload["eventCount"], 1)
        self.assertEqual(payload["events"][0]["title"], "Arsenal vs Real Madrid")


if __name__ == "__main__":
    unittest.main()
