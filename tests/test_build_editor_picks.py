import importlib.util
import io
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock, patch

MODULE_PATH = Path(__file__).resolve().parents[1] / "scripts" / "build_editor_picks.py"
spec = importlib.util.spec_from_file_location("build_editor_picks", MODULE_PATH)
build_editor_picks = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build_editor_picks)


class BuildEditorPicksTest(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 9, 4, 12, tzinfo=timezone.utc)

    def test_60_hour_lookahead_boundary(self):
        for offset, expected in [(timedelta(hours=36), True),
                                 (timedelta(hours=48), True),
                                 (timedelta(hours=60, seconds=-1), True),
                                 (timedelta(hours=60), False),
                                 (timedelta(hours=61), False)]:
            with self.subTest(offset=offset):
                start = self.now + offset
                program = self.program("Live: Team A vs Team B", start.isoformat(),
                                       end=(start + timedelta(hours=2)).isoformat())
                self.assertEqual(build_editor_picks.is_current_original(program, self.now), expected)

    def test_league_priority_and_second_tiers(self):
        leagues = ["Premier League", "La Liga", "Serie A", "Ligue 1", "Bundesliga"]
        programs = [{**self.program(f"{league}: A vs B (Direto)", "2026-09-04T18:00:00Z"),
                     "categories": [], "sportType": None, "competition": None} for league in leagues]
        for league in ["2. Bundesliga", "Bundesliga 2", "Ligue 2", "Serie B", "LaLiga 2", "LaLiga Hypermotion", "EFL Championship", "Liga Portugal 2", "Série B", "Segunda División"]:
            program = self.program(f"Live: {league}: C vs D", "2026-09-04T18:00:00Z")
            self.assertFalse(build_editor_picks.is_candidate(program, self.now), league)
        for program in [
            {"title": "Caribbean Premier League", "categories": ["Cricket"], "competition": "Premier League"},
            {"title": "Argentine Primera División", "competition": "Premier League", "description": "The premier league in Argentina"},
            {"title": "World Championship Final"},
        ]:
            self.assertEqual(build_editor_picks.league_rank(program), 5)
        with tempfile.TemporaryDirectory() as tmp:
            self.write_country(Path(tmp), "US", [{"id": "sports", "name": "Sports", "programs": programs[::-1]}])
            candidates = build_editor_picks.collect_candidates(Path(tmp), self.now)
        self.assertEqual([c["title"] for c in candidates], [p["title"] for p in programs])

    def test_candidates_are_global_deduplicated_and_exclude_non_events(self):
        channels = [
            {
                "id": "sports-one",
                "name": "Sports One",
                "programs": [
                    self.program("Live: Team A vs Team B", "2026-09-04T18:00:00Z"),
                    self.program("Live: Team A vs Team B", "2026-09-04T18:00:00Z"),
                    {**self.program("Live: Team A vs Team B", "2026-09-04T20:00:00Z"), "description": "Alternate coverage"},
                    self.program("Match highlights", "2026-09-04T19:00:00Z"),
                    self.program("Live: LaLiga", "2026-09-04T19:30:00Z"),
                    self.program("Yesterday's game", "2026-09-04T08:00:00Z", end="2026-09-04T10:00:00Z"),
                ],
            },
            {
                "id": "sports-two",
                "name": "Sports Two",
                "programs": [self.program("Live: Team A vs Team B", "2026-09-04T18:00:10Z")],
            },
        ]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            self.write_country(path, "US", channels)
            self.write_country(path, "FR", [{"id": "sports-fr", "name": "Sport FR", "programs": [self.program("Live: Paris vs Lyon", "2026-09-04T20:00:00Z")]}])

            candidates = build_editor_picks.collect_candidates(path, self.now)

        self.assertEqual({candidate["country"] for candidate in candidates}, {"US", "FR"})
        self.assertEqual([candidate["title"] for candidate in candidates], ["Live: Team A vs Team B", "Live: Team A vs Team B", "Live: Paris vs Lyon"])
        self.assertEqual(candidates[0]["startAt"], "2026-09-04T18:00:00Z")
        self.assertEqual([candidate["channelName"] for candidate in candidates[:2]], ["Sports One", "Sports Two"])
        self.assertEqual([candidate["id"] for candidate in candidates], ["event-1", "event-2", "event-3"])

    def test_candidate_cap_keeps_every_country_in_the_global_pool(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            programs = [
                {
                    **self.program(
                        f"U.S. Open - Men’s Singles Round {index}",
                        (self.now + timedelta(minutes=index)).isoformat().replace("+00:00", "Z"),
                        end="2026-09-05T09:00:00Z",
                    ),
                    "isNew": True,
                    "subtitle": "Championship match",
                    "originalDate": "2026",
                    "sportType": "Tennis",
                }
                for index in range(10)
            ]
            programs.append({
                **self.program("New nature documentary", "2026-09-05T06:00:00Z", end="2026-09-05T07:00:00Z"),
                "categories": ["Documentary"],
                "originalDate": "2026",
            })
            programs.append({
                **self.program("Festival film premiere", "2026-09-05T07:00:00Z", end="2026-09-05T08:00:00Z"),
                "categories": ["Film"],
                "sportType": None,
                "competition": None,
                "isPremiere": True,
            })
            programs.append({
                **self.program("U.S. Open - Women’s Singles Final", "2026-09-04T20:00:00Z"),
                "categories": [], "sportType": "Tennis", "competition": None,
            })
            self.write_country(path, "ES", [{"id": "sports-es", "name": "Sport ES", "programs": programs}])
            self.write_country(path, "DE", [{"id": "sports-de", "name": "Sport DE", "programs": [
                self.program("Live: Champions Berlin vs Munich", "2026-09-05T07:00:00Z", end="2026-09-05T08:00:00Z"),
                {**self.program("U.S. Open Tennis", "2026-09-05T06:00:00Z", end="2026-09-05T07:00:00Z"), "competition": None, "sportType": "Tennis"},
            ]}])

            candidates = build_editor_picks.collect_candidates(path, self.now)

        self.assertEqual({candidate["country"] for candidate in candidates}, {"DE", "ES"})
        self.assertNotIn("New nature documentary", [candidate["title"] for candidate in candidates])
        self.assertIn("U.S. Open - Women’s Singles Final", [candidate["title"] for candidate in candidates])
        titles = [candidate["title"] for candidate in candidates]
        self.assertLess(titles.index("Live: Champions Berlin vs Munich"), titles.index("U.S. Open Tennis"))
        self.assertNotIn("Festival film premiere", titles)
        self.assertTrue(all(candidate["highlightType"] == "liveSport" for candidate in candidates))

    def test_candidate_cap_keeps_all_channels_for_the_same_event(self):
        channels = [
            {
                "id": f"sports-{index}",
                "name": f"Sports {index}",
                "programs": [self.program("Live: Team A vs Team B", "2026-09-04T18:00:00Z")],
            }
            for index in range(12)
        ]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            self.write_country(path, "US", channels)

            candidates = build_editor_picks.collect_candidates(path, self.now)

        self.assertEqual(len(candidates), 12)

    def test_candidate_cap_keeps_same_live_event_with_translated_subtitles(self):
        strong_events = [
            self.program(f"Live: Champions Team {index} vs Team X", "2026-09-04T18:00:00Z")
            for index in range(9)
        ]
        channels = [
            {"id": "strong", "name": "Strong", "programs": strong_events},
            {
                "id": "english",
                "name": "English",
                "programs": [{**self.program("Live: Team A vs Team B", "2026-09-04T18:00:00Z"), "subtitle": "English coverage"}],
            },
            {
                "id": "spanish",
                "name": "Spanish",
                "programs": [{**self.program("Live: Team A vs Team B", "2026-09-04T18:00:00Z"), "subtitle": "Cobertura en español"}],
            },
        ]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            self.write_country(path, "US", channels)

            candidates = build_editor_picks.collect_candidates(path, self.now)

        self.assertEqual(len(candidates), 11)

    def test_selection_accepts_only_unique_supplied_ids_within_limit(self):
        candidates = [
            {
                "id": f"event-{index}",
                "country": "US",
                "countryName": "United States",
                "channelId": f"channel-{index}",
                "channelName": f"Channel {index}",
                "title": f"Local title {index}",
                "startAt": "2026-09-04T18:00:00Z",
                "endAt": "2026-09-04T20:00:00Z",
            }
            for index in range(1, 8)
        ]
        candidates[-1]["startAt"] = "2026-09-05T18:00:00Z"
        candidates[-2]["highlightType"] = "freshProgramme"
        for candidate in candidates[:-2]:
            candidate["highlightType"] = "liveSport"

        selected = build_editor_picks.validate_selection(json.dumps({
            "picks": [{"title": "Translated event", "pick_ids": ["event-2", "event-1"]}],
        }), candidates)

        self.assertEqual(selected[0]["title"], "Translated event")
        self.assertEqual([channel["channelId"] for channel in selected[0]["channels"]], ["channel-2", "channel-1"])
        self.assertEqual([channel["sourceTitle"] for channel in selected[0]["channels"]], ["Local title 2", "Local title 1"])
        for invalid in (
            '{"picks":[{"title":"Event","pick_ids":["invented"]}]}',
            '{"picks":[{"title":"Event","pick_ids":["event-1","event-1"]}]}',
            '{"picks":[{"title":"One","pick_ids":["event-1"]},{"title":"Two","pick_ids":["event-1"]}]}',
            '{"picks":[{"title":"Wrongly grouped","pick_ids":["event-1","event-7"]}]}',
            '{"picks":[{"title":"Mixed types","pick_ids":["event-1","event-6"]}]}',
            json.dumps({"picks": [{"title": str(index), "pick_ids": [f"event-{index}"]} for index in range(21)]}),
        ):
            with self.assertRaises(ValueError):
                build_editor_picks.validate_selection(invalid, candidates)

    def test_today_survives_tomorrow_and_duplicate_feeds(self):
        now = build_editor_picks.parse_time("2026-09-19T12:00:00Z")
        channels = []
        for day, count in [(19, 9), (20, 10)]:
            for index in range(count):
                for feed, title in [
                    ("nos", f"Team {day}{index} x Opponent {index} - Premier League (Direto)"),
                    ("meo", f"Premier League 26/27 - Team {day}{index} x Opponent {index} (Direto)"),
                ]:
                    channels.append({"id": f"{feed}-{day}-{index}", "name": feed, "programs": [
                        self.program(title, f"2026-09-{day}T16:00:00Z", f"2026-09-{day}T18:00:00Z")]})
        title = "La Liga EA Sports 2026-27 - Sevilha x Barcelona (Direto)"
        channels.append({"id": "sevilla", "name": "DAZN", "programs": [
            self.program(title, "2026-09-19T18:46:00Z", "2026-09-19T21:00:00Z")]})
        with tempfile.TemporaryDirectory() as tmp:
            self.write_country(Path(tmp), "PT", channels)
            candidates = build_editor_picks.collect_candidates(Path(tmp), now)
        self.assertIn(title, [c["title"] for c in candidates])
        self.assertEqual({c["channelId"] for c in candidates}, {c["id"] for c in channels})

    def test_candidate_buckets_use_utc_dates_and_keep_the_full_horizon(self):
        now = build_editor_picks.parse_time("2026-09-19T12:00:00Z")
        rows = [
            ("ongoing", "2026-09-18T23:00:00Z", "2026-09-19T13:00:00Z"),
            ("today", "2026-09-20T00:30:00+02:00", "2026-09-20T01:30:00+02:00"),
            ("tomorrow", "2026-09-19T23:30:00-02:00", "2026-09-20T01:30:00-02:00"),
            ("third", "2026-09-21T23:00:00Z", "2026-09-22T01:00:00Z"),
            ("outside", "2026-09-22T00:00:00Z", "2026-09-22T02:00:00Z"),
        ]
        channels = [{"id": name, "name": name, "programs": [
            self.program(f"Live: Premier League: {name} vs Opponent", start, end)]}
            for name, start, end in rows]
        with tempfile.TemporaryDirectory() as tmp, patch.object(build_editor_picks, "CANDIDATES_PER_COUNTRY", 1):
            self.write_country(Path(tmp), "PT", channels)
            candidates = build_editor_picks.collect_candidates(Path(tmp), now)
        self.assertEqual({c["channelId"] for c in candidates}, {"ongoing", "tomorrow", "third"})

    def test_candidate_slot_grouping_requires_identity_and_bounded_overlap(self):
        primary = self.program("Premier League 26/27 - Alpha x Beta (Direto)", "2026-09-04T16:00:00Z", "2026-09-04T17:00:00Z")
        duplicate = self.program("Alpha x Beta - Premier League (Direto)", "2026-09-04T16:30:00Z")
        for second, shares_slot in [
            (duplicate, True),
            ({**duplicate, "title": "Alpha x Gamma - Premier League (Direto)"}, False),
            ({**duplicate, "startAt": "2026-09-04T18:00:00Z"}, False),
            ({**duplicate, "startAt": "2026-09-04T17:00:00Z"}, False),
            ({**duplicate, "previouslyShown": True}, False),
            ({**duplicate, "description": "Replay"}, False),
        ]:
            with self.subTest(second=second), tempfile.TemporaryDirectory() as tmp, patch.object(build_editor_picks, "CANDIDATES_PER_COUNTRY", 1):
                self.write_country(Path(tmp), "PT", [
                    {"id": "one", "name": "one", "programs": [primary]},
                    {"id": "two", "name": "two", "programs": [second]},
                ])
                candidates = build_editor_picks.collect_candidates(Path(tmp), self.now)
                self.assertEqual(len(candidates), 2 if shares_slot else 1)
        generic = {**primary, "title": "Live football", "subtitle": "Alpha vs Beta"}
        self.assertNotEqual(build_editor_picks.candidate_event_key(generic),
                            build_editor_picks.candidate_event_key({**generic, "subtitle": "Gamma vs Delta"}))

    def test_selection_accepts_limit_picks_and_truncates_over_limit(self):
        limit = build_editor_picks.PICK_LIMIT
        candidates = [
            {"id": f"event-{index}", "title": f"Live event {index}",
             "channelId": f"channel-{index}", "highlightType": "liveSport",
             "startAt": "2026-09-04T18:00:00Z", "endAt": "2026-09-04T20:00:00Z"}
            for index in range(limit + 1)
        ]
        candidates.append({**candidates[0], "id": "simulcast", "channelId": "other-channel"})
        groups = [{"title": item["title"], "pick_ids": [item["id"]]} for item in candidates[:limit]]
        selected = build_editor_picks.validate_selection(json.dumps({"picks": groups}), candidates)
        self.assertEqual(len(selected), limit)
        self.assertEqual([channel["channelId"] for channel in selected[0]["channels"]], ["channel-0", "other-channel"])
        groups.append({"title": "Extra event", "pick_ids": [f"event-{limit}"]})
        selected = build_editor_picks.validate_selection(json.dumps({"picks": groups}), candidates)
        self.assertEqual(len(selected), limit)
        self.assertNotIn("Extra event", [pick["title"] for pick in selected])

    def test_selection_adds_same_event_channels_the_model_omits(self):
        candidates = [
            {
                "id": f"event-{index}",
                "channelId": f"channel-{index}",
                "channelName": f"Channel {index}",
                "title": "Live: Team A vs Team B",
                "highlightType": "liveSport",
                "startAt": "2026-09-04T18:00:00Z",
                "endAt": "2026-09-04T20:00:00Z",
            }
            for index in (1, 2, 3)
        ]
        candidates[1]["startAt"] = "2026-09-04T18:50:00Z"
        candidates[2]["startAt"] = "2026-09-04T19:10:00Z"
        candidates.append({**candidates[0], "id": "distant", "channelId": "distant", "startAt": "2026-09-04T19:40:00Z"})

        selected = build_editor_picks.validate_selection(
            '{"picks":[{"title":"Team A vs Team B","pick_ids":["event-1"]}]}',
            candidates,
        )

        self.assertEqual([channel["channelId"] for channel in selected[0]["channels"]], ["channel-1", "channel-2", "channel-3"])

        chinese = [
            {**candidates[0], "id": "football", "title": "足球赛事直播"},
            {**candidates[0], "id": "basketball", "channelId": "basketball", "title": "篮球赛事直播"},
        ]
        selected = build_editor_picks.validate_selection(
            '{"picks":[{"title":"Live football","pick_ids":["football"]}]}',
            chinese,
        )
        self.assertEqual([channel["channelId"] for channel in selected[0]["channels"]], ["channel-1"])

    def test_candidates_require_live_sports_or_fresh_quality_programming(self):
        base = {
            "title": "Programme",
            "startAt": "2026-09-04T18:00:00Z",
            "endAt": "2026-09-04T20:00:00Z",
        }
        self.assertTrue(build_editor_picks.is_candidate({**base, "title": "Live: Team A vs Team B", "categories": ["Sports"]}, self.now))
        self.assertTrue(build_editor_picks.is_candidate({**base, "title": "Team A vs Team B", "subtitle": "Live", "categories": ["Sports"]}, self.now))
        self.assertTrue(build_editor_picks.is_candidate({**base, "title": "Team A x Team B (Direto)", "categories": ["Sports"]}, self.now))
        self.assertTrue(build_editor_picks.is_candidate({**base, "title": "Arsenal / Manchester City", "categories": ["Football"], "isLive": True}, self.now))
        self.assertFalse(build_editor_picks.is_candidate({**base, "title": "Arsenal / Manchester City", "categories": ["Football"], "isLive": False, "isReplay": True}, self.now))
        self.assertFalse(build_editor_picks.is_candidate({**base, "title": "Match of ze Day", "categories": ["Sports"], "isLive": True}, self.now))
        self.assertFalse(build_editor_picks.is_candidate({**base, "title": "Team A vs Team B", "categories": ["Sports"]}, self.now))
        self.assertFalse(build_editor_picks.is_candidate({**base, "title": "Live: Team A vs Team B", "categories": ["Sports"]}, self.now, aired_earlier=True))
        self.assertFalse(build_editor_picks.is_candidate({**base, "title": "Live: Team A vs Team B", "categories": ["Sports"], "previouslyShown": True}, self.now))
        self.assertTrue(build_editor_picks.is_candidate({**base, "title": "New nature series", "categories": ["Documentary"], "originalDate": "2026"}, self.now))
        self.assertTrue(build_editor_picks.is_candidate({**base, "title": "New sports documentary", "categories": ["Documentary", "Sports"], "originalDate": "2026"}, self.now))
        self.assertTrue(build_editor_picks.is_candidate({**base, "title": "Drama pilot", "categories": ["Drama"], "episode": "S01E01"}, self.now))
        self.assertTrue(build_editor_picks.is_candidate({**base, "title": "Festival film premiere", "categories": ["Film"], "isPremiere": True}, self.now))
        self.assertTrue(build_editor_picks.is_candidate({**base, "title": "2026 US Open Tennis", "sportType": "Tennis", "categories": []}, self.now))
        self.assertTrue(build_editor_picks.is_candidate({**base, "title": "Amerika Açık", "description": "Tek Kadınlar Finali (Canlı)", "categories": ["Spor"]}, self.now))
        self.assertFalse(build_editor_picks.is_candidate({**base, "title": "Amerika Açık", "description": "Tek Kadınlar Finali (Tekrar)", "categories": ["Spor"]}, self.now))
        self.assertFalse(build_editor_picks.is_candidate({**base, "title": "Routine drama episode", "categories": ["Drama"], "originalDate": "2026"}, self.now))
        self.assertFalse(build_editor_picks.is_candidate({**base, "title": "Old documentary", "categories": ["Documentary"], "originalDate": "2021"}, self.now))

    def test_localized_us_open_finals_are_distinct_live_sport_airings(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            self.write_country(path, "US", [{"id": "espn", "name": "ESPN", "programs": [{
                **self.program("2026 US Open Tennis", "2026-09-04T20:00:00Z", end="2026-09-04T23:00:00Z"),
                "categories": [], "sportType": "Tennis",
            }]}])
            self.write_country(path, "TR", [{"id": "eurosport", "name": "Eurosport", "programs": [
                {**self.program("Amerika Açık", "2026-09-04T16:00:00Z", end="2026-09-04T18:30:00Z"), "description": "Çift Erkekler Finali (Canlı)", "categories": ["Spor"], "sportType": None, "competition": None},
                {**self.program("Amerika Açık", "2026-09-04T18:50:00Z"), "description": "Tek Kadınlar Finali (Canlı)", "categories": ["Spor"], "sportType": None, "competition": None},
            ]}])

            candidates = build_editor_picks.collect_candidates(path, self.now)

        us = next(candidate for candidate in candidates if candidate["country"] == "US")
        women = next(candidate for candidate in candidates if "Kadınlar" in candidate.get("description", ""))
        self.assertEqual({us["highlightType"], women["highlightType"]}, {"liveSport"})
        selected = build_editor_picks.validate_selection(
            json.dumps({"picks": [{"title": "US Open Women’s Final", "pick_ids": [us["id"], women["id"]]}]}),
            candidates,
        )
        self.assertEqual([channel["channelName"] for channel in selected[0]["channels"]], ["ESPN", "Eurosport"])

    def test_opencode_go_request_uses_first_model_and_retries_twice(self):
        candidate = {
            "id": "event-1",
            "country": "US",
            "channelName": "Sports One",
            "title": "Team A vs Team B",
            "startAt": "2026-09-04T18:00:00Z",
            "endAt": "2026-09-04T20:00:00Z",
        }
        response = io.BytesIO(b'{"choices":[{"message":{"content":"{\\"picks\\":[{\\"title\\":\\"Team A vs Team B\\",\\"pick_ids\\":[\\"event-1\\"]}]}"}}]}')
        opener = Mock(side_effect=[TimeoutError(), TimeoutError(), response])

        picks = build_editor_picks.select_with_opencode_go([candidate], "key", opener=opener)

        self.assertEqual(picks[0]["title"], "Team A vs Team B")
        self.assertEqual(picks[0]["channels"][0]["channelName"], "Sports One")
        self.assertEqual(opener.call_count, 3)
        request = opener.call_args.args[0]
        self.assertEqual(request.full_url, "https://opencode.ai/zen/go/v1/chat/completions")
        body = json.loads(request.data)
        self.assertEqual(body["model"], build_editor_picks.OPENCODE_GO_MODELS[0])
        self.assertIn(f"Select up to {build_editor_picks.PICK_LIMIT}", body["messages"][1]["content"])
        self.assertIn(f"next {build_editor_picks.LOOKAHEAD_HOURS} hours", body["messages"][1]["content"])
        self.assertEqual(request.get_header("Authorization"), "Bearer key")
        self.assertEqual(request.get_header("User-agent"), "whatson-editor-picks/1.0")
        self.assertEqual(request.get_header("X-opencode-session"), "whatson-editor-picks")
        self.assertTrue(all(call.kwargs["timeout"] == 180 for call in opener.call_args_list))

        exhausted = Mock(side_effect=TimeoutError())
        with self.assertRaises(TimeoutError):
            build_editor_picks.select_with_opencode_go([candidate], "key", opener=exhausted)
        self.assertEqual(exhausted.call_count, 3 * len(build_editor_picks.OPENCODE_GO_MODELS))

    def test_temperature_omitted_for_models_without_support(self):
        candidate = {
            "id": "event-1",
            "country": "US",
            "channelName": "Sports One",
            "title": "Team A vs Team B",
            "startAt": "2026-09-04T18:00:00Z",
            "endAt": "2026-09-04T20:00:00Z",
        }

        def body_for(model):
            response = io.BytesIO(b'{"choices":[{"message":{"content":"{\\"picks\\":[]}"}}]}')
            opener = Mock(return_value=response)
            with patch.object(build_editor_picks, "OPENCODE_GO_MODELS", (model,)):
                build_editor_picks.select_with_opencode_go([candidate], "key", opener=opener)
            return json.loads(opener.call_args.args[0].data)

        self.assertNotIn("temperature", body_for("claude-haiku-5-5"))
        self.assertEqual(body_for("deepseek-v4.1-flash")["temperature"], 0)

    def test_muse_ember_model_config_and_prompt_guidance(self):
        self.assertEqual(
            build_editor_picks.OPENCODE_GO_MODELS,
            ("muse-ember-1.1", "gpt-6-luna", "claude-haiku-5-5"),
        )
        candidate = {
            "id": "event-1",
            "country": "ES",
            "channelName": "Sports One",
            "title": "Team A vs Team B",
            "startAt": "2026-09-04T18:00:00Z",
            "endAt": "2026-09-04T20:00:00Z",
        }

        def body_for(model):
            response = io.BytesIO(b'{"choices":[{"message":{"content":"{\\"picks\\":[]}"}}]}')
            opener = Mock(return_value=response)
            with patch.object(build_editor_picks, "OPENCODE_GO_MODELS", (model,)):
                build_editor_picks.select_with_opencode_go([candidate], "key", opener=opener)
            return json.loads(opener.call_args.args[0].data)

        muse_body = body_for("muse-ember-1.1")
        self.assertEqual(muse_body["reasoning_effort"], "low")
        self.assertEqual(muse_body["max_tokens"], 16000)
        self.assertEqual(muse_body["temperature"], 0)

        luna_body = body_for("gpt-6-luna")
        self.assertNotIn("reasoning_effort", luna_body)
        self.assertEqual(luna_body["max_tokens"], 16000)
        self.assertEqual(luna_body["temperature"], 0)

        haiku_body = body_for("claude-haiku-5-5")
        self.assertNotIn("reasoning_effort", haiku_body)
        self.assertNotIn("temperature", haiku_body)
        self.assertEqual(haiku_body["max_tokens"], 16000)

        prompt_text = muse_body["messages"][1]["content"]
        self.assertIn("Balance top-5 European football with major live events in other flagship sports", prompt_text)
        self.assertIn('Team A vs Team B — La Liga', prompt_text)
        self.assertIn('not "LaLiga EA Sports"', prompt_text)

    def test_answer_extracted_from_reasoning_content(self):
        thinking = "We need answer JSON only. Considering all candidates carefully..."
        answer = '{"picks":[]}'
        bodies = [
            {"choices": [{"message": {"content": thinking, "reasoning_content": answer}}]},
            {"choices": [{"message": {"content": answer, "reasoning_content": thinking}}]},
            {"choices": [{"message": {"content": "", "reasoning_content": answer}}]},
        ]
        for body in bodies:
            opener = Mock(return_value=io.BytesIO(json.dumps(body).encode()))
            self.assertEqual(build_editor_picks.select_with_opencode_go([], "key", opener=opener), [])

    def test_model_fallback_is_ordered_and_only_for_unavailability(self):
        from email.message import Message
        from urllib.error import HTTPError

        response = b'{"choices":[{"message":{"content":"{\\"picks\\":[]}"}}]}'
        for code in (403, 404, 429, 503, 401, 400):
            with self.subTest(code=code):
                opener = Mock(side_effect=[HTTPError("https://example.com", code, "Unavailable", Message(), None), io.BytesIO(response)])
                if code in (401, 400):
                    with self.assertRaises(HTTPError):
                        build_editor_picks.select_with_opencode_go([], "key", opener=opener)
                    self.assertEqual(opener.call_count, 1)
                else:
                    self.assertEqual(build_editor_picks.select_with_opencode_go([], "key", opener=opener), [])
                    self.assertEqual([json.loads(c.args[0].data)["model"] for c in opener.call_args_list],
                                     list(build_editor_picks.OPENCODE_GO_MODELS[:2]))
        opener = Mock(side_effect=HTTPError("https://example.com", 403, "Unavailable", Message(), None))
        with self.assertRaises(HTTPError):
            build_editor_picks.select_with_opencode_go([], "key", opener=opener)
        self.assertEqual([json.loads(c.args[0].data)["model"] for c in opener.call_args_list],
                         list(build_editor_picks.OPENCODE_GO_MODELS))

    def test_bad_group_does_not_erase_valid_picks_and_failure_preserves_output(self):
        candidates = [
            {**self.program(f"Live: Match {index}", "2026-09-04T18:00:00Z"),
             "id": f"event-{index}", "highlightType": "liveSport"}
            for index in range(3)
        ]
        candidates[2].update(startAt="2026-09-05T18:00:00Z", endAt="2026-09-05T21:00:00Z")
        good = {"title": "Match zero", "pick_ids": ["event-0"]}
        bad = {"title": "Different broadcasts", "pick_ids": ["event-1", "event-2"]}
        for groups in ([bad, good], [good, bad]):
            selected = build_editor_picks.validate_selection(json.dumps({"picks": groups}), candidates)
            self.assertEqual([pick["title"] for pick in selected], ["Match zero"])
        with self.assertRaises(ValueError):
            build_editor_picks.validate_selection(json.dumps({"picks": [bad]}), candidates)
        self.assertEqual(build_editor_picks.validate_selection('{"picks":[]}', candidates), [])

        from unittest.mock import patch
        with patch.object(build_editor_picks, "collect_candidates", side_effect=ValueError("invalid selection")), \
             patch.object(build_editor_picks, "write_output") as write:
            self.assertEqual(build_editor_picks.main([]), 1)
            write.assert_not_called()

    def test_semantic_expansion_reaches_sparse_cross_language_simulcasts(self):
        # Source-shaped September 14 listings; model responses below are test doubles.
        now = datetime(2026, 9, 14, 16, tzinfo=timezone.utc)
        rows = [
            ("PT", "DAZN2.uk", "La Liga EA Sports 2026-27 - Villarreal x Bétis (Direto)", "2627", "Assiste ao jogo da LALIGA entre Villarreal x Real Betis.", "18:50", ["Football"]),
            ("UK", "PremierSports1.ie", "Live: LaLiga", "Villarreal CF v Real Betis", "The Ceramica is the setting for this Monday night LALIGA fixture.", "18:55", ["Football"]),
            ("UK", "1638/premier-sports-1-hd", "Live LaLiga", "Villarreal v Real Betis", None, "18:55", []),
            ("TR", "SSport.tr", "Villareal - Real Betis", None, "La Liga 5. Hafta Maçı", "19:00", ["Spor"]),
            ("MX", "SkySports24.mx", "Villarreal vs. Real Betis", None, None, "19:00", []),
            ("PT", "DAZN1.uk", "Premier League 26/27 - Leeds x Newcastle (Direto)", "2627", "Assiste ao jogo da Premier League entre Leeds x Newcastle.", "18:50", ["Football"]),
            ("BR", "ESPN.br", "Leeds United x Newcastle United", None, "Todas as emoções da Premier League", "18:50", ["Campeonato Inglês"]),
            ("FR", "CanalPlusFoot.fr", "Football : Premier League", None, "Cette affiche du lundi soir présente des enjeux importants pour Leeds et Newcastle.", "18:55", ["Football"]),
            ("DE", "magenta-de:5555", "Live PL: Leeds United - Newcastle United, 4. Spieltag", None, "Aus dem Elland Road Stadium", "18:55", ["Fußball"]),
            ("UK", "SkySportsMainEvent.uk", "Live MNF", "Leeds United v Newcastle United 14.09", None, "17:30", []),
            ("UK", "SkySportsPremierLeague.uk", "Live MNF", "Leeds United v Newcastle United 14.09", None, "17:30", []),
            ("UK", "different", "Live LaLiga", "Barcelona v Real Madrid", None, "19:00", []),
            ("UK", "replay", "Live LaLiga", "Villarreal v Real Betis", "Replay", "19:00", []),
            ("UK", "previously-shown", "Live LaLiga", "Villarreal v Real Betis", None, "19:00", []),
            ("UK", "late", "Live LaLiga", "Villarreal v Real Betis", None, "23:00", []),
            ("UK", "expired", "Live LaLiga", "Earlier fixture", None, "12:00", []),
            ("FR", "earlier-generic", "Football : Premier League", None, "Arsenal contre Liverpool", "12:00", ["Football"]),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            countries = {}
            for country, channel, title, subtitle, description, start, categories in rows:
                program: dict = dict(title=title, subtitle=subtitle, description=description, categories=categories,
                               startAt=f"2026-09-14T{start}:00Z", endAt="2026-09-14T21:00:00Z")
                if channel == "SSport.tr":
                    program["endAt"] = "2026-09-15T20:59:00Z"  # Bad source duration must not widen matching.
                if channel == "late":
                    program["endAt"] = "2026-09-15T01:00:00Z"
                if channel == "expired":
                    program["endAt"] = "2026-09-14T14:00:00Z"
                if channel == "previously-shown":
                    program["previouslyShown"] = True
                countries.setdefault(country, []).append(dict(id=channel, name=channel, programs=[program]))
            for country, channels in countries.items():
                self.write_country(path, country, channels)
            candidates = build_editor_picks.collect_candidates(path, now)
            self.assertEqual({c["channelId"] for c in candidates}, {"DAZN1.uk", "DAZN2.uk"})
            seeds = build_editor_picks.validate_selection(json.dumps({"picks": [
                {"title": c["title"], "pick_ids": [c["id"]]} for c in candidates
            ]}), candidates)
            expected = [set(row[1] for row in rows[:5]), set(row[1] for row in rows[5:11])]

            def respond(request, **kwargs):
                prompt = json.loads(request.data)["messages"][1]["content"]
                public = json.loads(prompt.split("Candidates:\n")[1].split("\n\nReturn JSON only")[0])
                supplied = {c["channel"]: c for c in public}
                selected = json.loads(prompt.split("Selected events:\n")[1].split("\n\nCandidates:\n")[0])
                self.assertEqual(len(selected), 1)
                self.assertTrue(all("highlightType" not in c for c in public))
                channels = next(channels for channels in expected
                                if any(channel in supplied and supplied[channel]["id"] in selected[0]["pick_ids"] for channel in channels))
                self.assertTrue(channels <= supplied.keys())
                self.assertIn("different", supplied)
                other_seed = "DAZN1.uk" if "DAZN2.uk" in channels else "DAZN2.uk"
                self.assertNotIn(other_seed, supplied)
                self.assertTrue({"replay", "previously-shown", "late", "expired"}.isdisjoint(supplied))
                if "CanalPlusFoot.fr" in supplied:
                    self.assertIn("Leeds et Newcastle", supplied["CanalPlusFoot.fr"]["description"])
                if "1638/premier-sports-1-hd" in supplied:
                    self.assertIn("Villarreal v Real Betis", supplied["1638/premier-sports-1-hd"]["subtitle"])
                groups = [{"title": "Same event", "pick_ids": [supplied[channel]["id"] for channel in sorted(channels)]}]
                return io.BytesIO(json.dumps({"choices": [{"message": {"content": json.dumps({"picks": groups})}}]}).encode())

            opener = Mock(side_effect=respond)
            expanded = build_editor_picks.expand_with_opencode_go(seeds, "key", path, now, opener=opener)
            self.assertEqual(opener.call_count, 2)
            self.assertEqual({frozenset(c["channelId"] for c in p["channels"]) for p in expanded}, {frozenset(s) for s in expected})
            self.assertTrue(all(p["highlightType"] == "liveSport" for p in expanded))

    def test_expansion_validation_and_failure_preserve_selected_events(self):
        candidates = [{**self.program("Live MNF", "2026-09-04T18:00:00Z"),
                       "subtitle": f"Fixture {index}", "id": f"event-{index}", "channelId": str(index),
                       "highlightType": "liveSport"} for index in range(4)]
        groups = [{"title": "Fixture zero", "pick_ids": ["event-0"], "eligible_ids": ["event-0", "event-2"]},
                  {"title": "Fixture one", "pick_ids": ["event-1"], "eligible_ids": ["event-1", "event-3"]}]
        good = [{"title": g["title"], "pick_ids": g["pick_ids"]} for g in groups]
        result = build_editor_picks.validate_selection(json.dumps({"picks": good}), candidates, groups)
        self.assertEqual([len(p["channels"]) for p in result], [1, 1])  # No exact-title expansion.
        for invalid in ([], good[:1],
                        [{"title": "Merged", "pick_ids": ["event-0", "event-1"]}],
                        [good[0], {"title": "Wrong window", "pick_ids": ["event-1", "event-2"]}],
                        [good[0], {"title": "Omitted seed", "pick_ids": ["event-3"]}],
                        [good[0], {"title": "Invented", "pick_ids": ["event-1", "invented"]}],
                        [good[0], {"title": "Duplicate", "pick_ids": ["event-1", "event-1"]}],
                        [{"title": "Malformed", "pick_ids": 42}]):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                build_editor_picks.validate_selection(json.dumps({"picks": invalid}), candidates, groups)
        with self.assertRaises(ValueError):
            build_editor_picks.validate_selection(json.dumps({"picks": good}), [*candidates, candidates[0]], groups)
        candidates[2].update(startAt="2026-09-04T20:00:00Z", endAt="2026-09-05T23:00:00Z")
        with self.assertRaises(ValueError):
            build_editor_picks.validate_selection(json.dumps({"picks": [
                {"title": "Too late", "pick_ids": ["event-0", "event-2"]}, good[1]]}), candidates, groups)
        with patch.dict("os.environ", {"OPENCODE_GO_API_KEY": "test-key"}), \
             patch.object(build_editor_picks, "collect_candidates", return_value=candidates), \
             patch.object(build_editor_picks, "select_with_opencode_go", return_value=result), \
             patch.object(build_editor_picks, "expand_with_opencode_go", side_effect=ValueError("Expansion grouped non-overlapping broadcasts")), \
             patch.object(build_editor_picks, "write_output") as write, \
             patch("sys.stderr", new_callable=io.StringIO) as stderr:
            self.assertEqual(build_editor_picks.main([]), 0)
            self.assertEqual(write.call_args.args, (result,))
            self.assertIn("keeping validated selections", stderr.getvalue())
            self.assertIn("non-overlapping broadcasts", stderr.getvalue())

    def test_expansion_failure_on_one_event_keeps_other_expansions(self):
        now = datetime(2026, 9, 4, 16, tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            programs = [self.program(title, "2026-09-04T18:00:00Z")
                        for title in ("Live: Team A vs Team B", "Live: Team C vs Team D")]
            self.write_country(path, "US", [{"id": "chan", "name": "Chan", "programs": programs}])
            candidates = build_editor_picks.collect_candidates(path, now)
            seeds = build_editor_picks.validate_selection(json.dumps({"picks": [
                {"title": c["title"], "pick_ids": [c["id"]]} for c in candidates
            ]}), candidates)
            calls = []

            def respond(eligible, api_key, opener=None, selected_groups=None):
                (group,) = selected_groups
                calls.append(group["title"])
                if "Team A" in group["title"]:
                    raise ValueError("Expansion grouped non-overlapping broadcasts")
                pool = build_editor_picks.collect_candidates(path, now, broad=True)
                return build_editor_picks.validate_selection(json.dumps({"picks": [{
                    "title": group["title"], "pick_ids": group["pick_ids"]}]}), pool, [group])

            with patch.object(build_editor_picks, "select_with_opencode_go", side_effect=respond):
                expanded = build_editor_picks.expand_with_opencode_go(seeds, "key", path, now)
            self.assertEqual(len(expanded), 2)
            self.assertEqual(len(expanded[0]["channels"]), 1)  # unexpanded seed kept
            self.assertEqual([c["sourceTitle"] for c in expanded[1]["channels"]],
                             [c["sourceTitle"] for c in seeds[1]["channels"]])
            self.assertEqual(calls, [s["title"] for s in seeds])

    def test_exact_title_fallback_does_not_merge_different_fixtures(self):
        candidates = [{**self.program("Live football", "2026-09-04T18:00:00Z"),
                       "id": str(index), "subtitle": f"Fixture {index}"} for index in range(2)]
        result = build_editor_picks.validate_selection('{"picks":[{"title":"Fixture zero","pick_ids":["0"]}]}', candidates)
        self.assertEqual(len(result[0]["channels"]), 1)

    def test_expansion_preserves_simultaneous_event_feed_matches(self):
        now = datetime(2026, 9, 4, 16, tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            programs = [self.program(title, "2026-09-04T18:00:00Z")
                        for title in ("Live: Team A vs Team B", "Live: Team C vs Team D")]
            for program in programs:
                program["categories"] = ["Sports", "MLS", "Apple TV"]
            self.write_country(path, "US", [{"id": "MLSSeasonPass.us", "name": "MLS", "programs": programs}])
            candidates = build_editor_picks.collect_candidates(path, now)
            seeds = build_editor_picks.validate_selection(json.dumps({"picks": [
                {"title": c["title"], "pick_ids": [c["id"]]} for c in candidates
            ]}), candidates)

            def respond(request, **kwargs):
                prompt = json.loads(request.data)["messages"][1]["content"]
                groups = json.loads(prompt.split("Selected events:\n")[1].split("\n\nCandidates:\n")[0])
                return io.BytesIO(json.dumps({"choices": [{"message": {"content": json.dumps({"picks": groups})}}]}).encode())

            expanded = build_editor_picks.expand_with_opencode_go(seeds, "key", path, now, opener=respond)
            self.assertEqual(len(expanded), 2)
            for pick in expanded:
                self.assertEqual([c["sourceTitle"] for c in pick["channels"]], [pick["title"]])

            # Other events' seeds and already-claimed non-seed broadcasts are
            # blocked from later expansion prompts so picks stay disjoint.
            shared_program = {
                **self.program("Match Day Coverage", "2026-09-04T18:00:00Z"),
                "categories": [],
            }
            self.write_country(path, "US", [
                {"id": "MLSSeasonPass.us", "name": "MLS", "programs": programs},
                {"id": "Shared.us", "name": "Shared", "programs": [shared_program]},
            ])
            seen_candidates = []

            def reuse_broadcast(request, **kwargs):
                prompt = json.loads(request.data)["messages"][1]["content"]
                public = json.loads(prompt.split("Candidates:\n")[1].split("\n\nReturn JSON only")[0])
                seen_candidates.append(public)
                group = {"title": "Merged fixtures", "pick_ids": [c["id"] for c in public]}
                return io.BytesIO(json.dumps({"choices": [{"message": {"content": json.dumps({"picks": [group]})}}]}).encode())

            expanded_disjoint = build_editor_picks.expand_with_opencode_go(seeds, "key", path, now, opener=reuse_broadcast)
            self.assertEqual(len(seen_candidates), 2)
            self.assertEqual([c["channel"] for c in seen_candidates[0]], ["MLS", "Shared"])
            self.assertEqual([c["channel"] for c in seen_candidates[1]], ["MLS"])
            self.assertEqual(len(expanded_disjoint[0]["channels"]), 2)
            self.assertEqual(len(expanded_disjoint[1]["channels"]), 1)
            self.assertTrue(
                {c["channelId"] for c in expanded_disjoint[0]["channels"]} != {c["channelId"] for c in expanded_disjoint[1]["channels"]}
            )

            # Defensive guard still rejects if a model call somehow returns an already-used broadcast.
            with patch.object(
                build_editor_picks,
                "select_with_opencode_go",
                side_effect=[[seeds[0]], [seeds[0]]],
            ), self.assertRaisesRegex(ValueError, "reused broadcasts"):
                build_editor_picks.expand_with_opencode_go(seeds, "key", path, now)

    def test_http_403_skips_picks_but_other_http_errors_still_fail(self):
        from email.message import Message
        from urllib.error import HTTPError

        for stage in ("select_with_opencode_go", "expand_with_opencode_go"):
            for code in (403, 401, 500):
                with self.subTest(stage=stage, code=code), \
                     patch.dict("os.environ", {"OPENCODE_GO_API_KEY": "test-key"}), \
                     patch.object(build_editor_picks, "collect_candidates", return_value=[{}]), \
                     patch.object(build_editor_picks, "select_with_opencode_go", return_value=[{}]), \
                     patch.object(build_editor_picks, stage, side_effect=HTTPError("https://example.com", code, "Denied", Message(), None)), \
                     patch.object(build_editor_picks, "write_output") as write, \
                     patch("sys.stderr", new_callable=io.StringIO) as stderr:
                    self.assertEqual(build_editor_picks.main([]), 0 if code == 403 else 1)
                    write.assert_not_called()
                    self.assertIn("previous output preserved", stderr.getvalue())
                    self.assertIn("warning:" if code == 403 else "error:", stderr.getvalue())

    def test_output_replacement_is_atomic_on_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "editors-picks.json"
            output.write_text("previous output", encoding="utf-8")
            with patch.object(Path, "replace", side_effect=OSError("disk error")), self.assertRaises(OSError):
                build_editor_picks.write_output([], self.now, output)
            self.assertEqual(output.read_text(), "previous output")
            self.assertEqual(list(Path(tmp).iterdir()), [output])
            build_editor_picks.write_output([], self.now, output)
            self.assertEqual(json.loads(output.read_text())["picks"], [])

    def test_json_extraction_survives_thinking_traces_and_trailing_prose(self):
        good = json.dumps({"picks": [{"title": "Derby", "pick_ids": ["event-1"]}]})
        cases = [
            f"Analysis done.\n{good}",
            f"{good}\nHope that helps! Let me know.",
            f"```json\n{good}\n```",
            f"Thinking {{\"scratch\": 1}} then answer: {good} trailing {{oops",
            f"{json.dumps({'notes': 'no picks here'})}\n{good}",
        ]
        for content in cases:
            with self.subTest(content=content[:60]):
                result = build_editor_picks.extract_json_object(content, "test-model")
                self.assertEqual(result["picks"][0]["title"], "Derby")
        with self.assertRaises(ValueError):
            build_editor_picks.extract_json_object("no braces at all", "test-model")
        with self.assertRaises(ValueError):
            build_editor_picks.extract_json_object("just {oops", "test-model")

    def test_production_malformed_answers_validate_after_extraction(self):
        candidates = [
            {
                "id": "event-62", "country": "ES", "countryName": "Spain",
                "channelId": "dazn", "channelName": "DAZN 1", "title": "Liverpool vs Man Utd",
                "startAt": "2026-11-22T16:00:00Z", "endAt": "2026-11-22T18:00:00Z",
                "highlightType": "liveSport",
            },
        ]
        good = json.dumps({"picks": [{"title": "Liverpool vs Manchester United", "pick_ids": ["event-62"]}]})
        # qwen-style: valid JSON followed by commentary reusing braces.
        selected = build_editor_picks.validate_selection(good + ' (same fixture, DAZN 1 {simulcast})', candidates)
        self.assertEqual(selected[0]["title"], "Liverpool vs Manchester United")
        # glm-style: prose analysis naming candidate IDs before the answer.
        selected = build_editor_picks.validate_selection(
            "Selected: event-62. Grouping DAZN 1 event-62 (same fixture).\n" + good, candidates)
        self.assertEqual([channel["sourceTitle"] for channel in selected[0]["channels"]], ["Liverpool vs Man Utd"])

    def test_prompt_repeats_json_contract_after_candidates(self):
        seen = {}

        class FakeResponse:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self, *args):
                inner = json.dumps({"picks": []})
                return json.dumps({"choices": [{"message": {"content": inner}}]}).encode()

        def opener(request, timeout=None):
            seen["body"] = json.loads(request.data.decode())
            return FakeResponse()

        candidates = [{"id": "event-1", "country": "US", "channel": "ESPN",
                       "title": "Match", "subtitle": "", "description": "Live",
                       "categories": [], "sport": "", "competition": "", "highlightType": "liveSport",
                       "originalDate": "", "episode": "", "isPremiere": False, "isNew": False,
                       "startAt": "2026-09-04T18:00:00Z", "endAt": "2026-09-04T20:00:00Z"}]
        build_editor_picks.select_with_opencode_go(candidates, "key", opener)
        prompt = seen["body"]["messages"][-1]["content"]
        closing = prompt.rsplit("Candidates:", 1)[1]
        self.assertIn("Return JSON only", closing)
        self.assertLess(prompt.rfind("Return JSON only"), len(prompt))
        self.assertGreater(prompt.rfind("Return JSON only"), prompt.find("Candidates:"))

    def test_fetch_live_data_mirrors_deployed_payloads(self):
        with tempfile.TemporaryDirectory() as source:
            payload = {"country": "US", "countryName": "U", "channels": []}
            (Path(source) / "premium-US.json").write_text(json.dumps(payload), encoding="utf-8")
            (Path(source) / "US.json").write_text(json.dumps(payload), encoding="utf-8")
            (Path(source) / "countries.json").write_text(json.dumps({"countries": [
                {"country": "US", "dataUrl": "data/US.json", "premiumDataUrl": "data/premium-US.json"},
            ]}), encoding="utf-8")
            with tempfile.TemporaryDirectory() as dest:
                out = build_editor_picks.fetch_live_data(Path(source).as_uri(), Path(dest))
                self.assertEqual(json.loads((out / "countries.json").read_text())["countries"][0]["country"], "US")
                self.assertTrue((out / "US.json").exists())
                self.assertTrue((out / "premium-US.json").exists())

    def test_trims_uefa_champions_league_prefix_from_event_titles(self):
        candidates = [
            {
                **self.program("UEFA Champions League 26/27 - Barcelona x Man. City (Direto)", "2026-09-04T18:00:00Z"),
                "id": "event-1",
                "channelId": "dazn1",
                "channelName": "DAZN 1",
                "competition": None,
                "highlightType": "liveSport",
            },
            {
                **self.program("Barcelona x Manchester City", "2026-09-04T18:00:00Z"),
                "id": "event-2",
                "channelId": "tnt1",
                "channelName": "TNT Sports 1",
                "competition": "Champions League",
                "highlightType": "liveSport",
            },
            {
                **self.program("Arsenal x Real Madrid", "2026-09-04T20:00:00Z"),
                "id": "event-3",
                "channelId": "dazn2",
                "channelName": "DAZN 2",
                "competition": None,
                "highlightType": "liveSport",
            },
            {
                **self.program("1st Test, Day 2: Australia v New Zealand", "2026-09-04T21:00:00Z", end="2026-09-04T23:00:00Z"),
                "id": "event-4",
                "channelId": "tnt2",
                "channelName": "TNT Sports 2",
                "sportType": "Cricket",
                "categories": ["Sports", "Cricket"],
                "competition": None,
                "highlightType": "liveSport",
            },
            {
                **self.program("UEFA Champions League:", "2026-09-04T22:00:00Z", end="2026-09-04T23:59:00Z"),
                "id": "event-5",
                "channelId": "dazn3",
                "channelName": "DAZN 3",
                "competition": None,
                "highlightType": "liveSport",
            },
        ]

        selected = build_editor_picks.validate_selection(
            json.dumps({
                "picks": [
                    {"title": "UEFA Champions League: Barcelona vs Manchester City", "pick_ids": ["event-1", "event-2"]},
                    {"title": "uefa champions league: Arsenal vs Real Madrid", "pick_ids": ["event-3"]},
                    {"title": "UEFA Champions League: First Test, Day 2: Australia vs New Zealand", "pick_ids": ["event-4"]},
                    {"title": "UEFA Champions League:", "pick_ids": ["event-5"]},
                ]
            }),
            candidates,
        )

        self.assertEqual(selected[0]["title"], "Barcelona vs Manchester City")
        self.assertEqual(selected[0]["competition"], "Champions League")
        self.assertEqual(
            [ch["sourceTitle"] for ch in selected[0]["channels"]],
            ["UEFA Champions League 26/27 - Barcelona x Man. City (Direto)", "Barcelona x Manchester City"],
        )

        self.assertEqual(selected[1]["title"], "Arsenal vs Real Madrid")
        self.assertEqual(selected[1]["competition"], "Champions League")
        self.assertEqual(selected[1]["channels"][0]["sourceTitle"], "Arsenal x Real Madrid")

        self.assertEqual(selected[2]["title"], "First Test, Day 2: Australia vs New Zealand")
        self.assertIsNone(selected[2]["competition"])

        self.assertEqual(selected[3]["title"], "UEFA Champions League:")

        direct_pick = {
            **self.program("UEFA Champions League: Liverpool vs Porto", "2026-09-04T19:00:00Z"),
            "competition": None,
            "highlightType": "liveSport",
            "channels": [{"country": "UK", "channelId": "tnt", "channelName": "TNT Sports 1", "sourceTitle": "UEFA Champions League: Liverpool v Porto", "startAt": "2026-09-04T19:00:00Z", "endAt": "2026-09-04T21:00:00Z"}],
        }
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "editors-picks.json"
            build_editor_picks.write_output([direct_pick], self.now, output)
            written = json.loads(output.read_text(encoding="utf-8"))["picks"]

        self.assertEqual(written[0]["title"], "Liverpool vs Porto")
        self.assertEqual(written[0]["competition"], "Champions League")
        self.assertEqual(written[0]["channels"][0]["sourceTitle"], "UEFA Champions League: Liverpool v Porto")
        self.assertEqual(direct_pick["title"], "UEFA Champions League: Liverpool vs Porto")
        self.assertIsNone(direct_pick["competition"])

    def test_la_liga_primera_ranking_espn_enrichment_and_prompt_guidance(self):
        now = datetime(2026, 12, 12, 10, 0, tzinfo=timezone.utc)
        schedule_file = None
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            schedule_file = path / "soccer-schedule.json"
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
            soccer_schedule = build_editor_picks.load_soccer_schedule(schedule_file)

            # Canada TSN4 has Spanish Primera Division Soccer competing against 10 higher-ranked/noisy programs.
            ca_programs = [
                {
                    "title": f"NBA Basketball {idx}",
                    "subtitle": f"Team {idx} vs Team {idx + 1}",
                    "description": "Live NBA action",
                    "categories": ["Sports", "Basketball"],
                    "sportType": "Basketball",
                    "competition": "NBA",
                    "isLive": True,
                    "startAt": f"2026-12-12T{11 + idx // 2:02d}:{(idx % 2) * 30:02d}:00Z",
                    "endAt": f"2026-12-12T{13 + idx // 2:02d}:{(idx % 2) * 30:02d}:00Z",
                }
                for idx in range(11)
            ]
            ca_primera = {
                "title": "Spanish Primera Division Soccer",
                "subtitle": "Málaga CF vs. Barcelona",
                "description": "La Liga coverage",
                "categories": ["Sports", "Soccer"],
                "sportType": "Football",
                "competition": None,
                "isLive": True,
                "startAt": "2026-12-12T17:00:00Z",
                "endAt": "2026-12-12T19:30:00Z",
            }
            self.write_country(
                path,
                "CA",
                [
                    {"id": "TSN1.ca", "name": "TSN1", "programs": ca_programs},
                    {"id": "TSN4.ca", "name": "TSN4", "programs": [ca_primera]},
                ],
            )
            self.write_country(
                path,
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
                            },
                            {
                                "title": "La Casa del Fútbol Previa - T2026, E03: Málaga CF - FC Barcelona",
                                "subtitle": "La Casa del Fútbol Previa",
                                "categories": ["Fútbol"],
                                "sportType": "Football",
                                "isLive": False,
                                "startAt": "2026-12-12T16:30:00Z",
                                "endAt": "2026-12-12T17:24:00Z",
                            },
                        ],
                    }
                ],
            )
            self.write_country(
                path,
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
            self.write_country(
                path,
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

            candidates = build_editor_picks.collect_candidates(path, now, soccer_schedule=soccer_schedule)

        by_country = {(c["country"], c["channelId"]): c for c in candidates}
        self.assertIn(("CA", "TSN4.ca"), by_country)
        self.assertEqual(build_editor_picks.league_rank(by_country[("CA", "TSN4.ca")]), 1)
        self.assertEqual(len([c for c in candidates if c["country"] == "CA"]), 10)
        self.assertIn(("ES", "MLALIGA.es"), by_country)
        self.assertEqual(by_country[("ES", "MLALIGA.es")]["matchupKey"], "barcelona|malaga")
        self.assertIn(("TR", "SSport.tr"), by_country)
        self.assertEqual(build_editor_picks.league_rank(by_country[("TR", "SSport.tr")]), 1)
        self.assertIn(("MX", "SkySports16.mx"), by_country)
        self.assertEqual(by_country[("MX", "SkySports16.mx")]["startAt"], "2026-12-12T13:00:00Z")
        self.assertEqual(by_country[("MX", "SkySports16.mx")]["competition"], "LaLiga")

        # Explicit isLive=False must not be overridden by incidental "live" text in description.
        self.assertFalse(
            build_editor_picks.is_candidate(
                {
                    **self.program("Team A vs Team B", "2026-12-12T18:00:00Z", "2026-12-12T20:00:00Z"),
                    "description": "Live coverage replay",
                    "isLive": False,
                },
                now,
            )
        )
        self.assertFalse(
            build_editor_picks.is_candidate(
                {
                    **self.program("Team A vs Team B", "2026-12-12T18:00:00Z", "2026-12-12T20:00:00Z"),
                    "description": "Live from Madrid",
                    "isLive": False,
                },
                now,
            )
        )

        # Verify LLM prompt contains promoted-club and marquee-club guidance.
        opener = Mock(return_value=io.BytesIO(b'{"choices":[{"message":{"content":"{\\"picks\\":[]}"}}]}'))
        build_editor_picks.select_with_opencode_go(candidates[:1], "key", opener=opener)
        prompt_text = json.loads(opener.call_args.args[0].data)["messages"][1]["content"]
        self.assertIn("promoted club", prompt_text)
        self.assertIn("marquee top-5 European football clubs", prompt_text)

    def test_excludes_darts_snooker_ncaa_and_water_sports_without_false_positives(self):
        start = "2026-09-04T19:00:00Z"
        end = "2026-09-04T21:00:00Z"
        excluded_cases = [
            {
                "title": "World Darts Championship",
                "subtitle": "Day 2",
                "categories": ["Sports", "Darts"],
                "sportType": "Darts",
                "competition": "Formula 1",
                "isLive": True,
                "startAt": start,
                "endAt": end,
            },
            {
                "title": "Live Snooker: Shoot Out",
                "subtitle": "Semi-Final",
                "categories": ["Sports", "Snooker"],
                "sportType": "Snooker",
                "isLive": True,
                "startAt": start,
                "endAt": end,
            },
            {
                "title": "Live: Ultimate Pool",
                "subtitle": "Group 2",
                "categories": ["Sports"],
                "sportType": "Snooker",
                "isLive": True,
                "startAt": start,
                "endAt": end,
            },
            {
                "title": "College Basketball: Louisville at Kentucky",
                "categories": ["Sports", "Basketball"],
                "sportType": "Basketball",
                "competition": "NCAA",
                "isLive": True,
                "startAt": start,
                "endAt": end,
            },
            {
                "title": "Women's College Soccer: NCAA Tournament",
                "subtitle": "Duke vs. Vanderbilt",
                "categories": ["Sports", "Football"],
                "sportType": "Football",
                "competition": "NCAA",
                "isLive": True,
                "startAt": start,
                "endAt": end,
            },
            {
                "title": "Voile : Grand Prix d'Abu Dhabi",
                "categories": ["Sports nautiques"],
                "sportType": "Watersports",
                "competition": "SailGP",
                "isLive": True,
                "startAt": start,
                "endAt": end,
            },
            {
                "title": "Swimming World Championships",
                "categories": ["Sports", "Swimming"],
                "sportType": "Sports",
                "isLive": True,
                "startAt": start,
                "endAt": end,
            },
            {
                "title": "Water Polo Final",
                "categories": ["Sports"],
                "sportType": "Sports",
                "isLive": True,
                "startAt": start,
                "endAt": end,
            },
            {
                "title": "Olympic Diving",
                "subtitle": "Men's 10m Platform",
                "categories": ["Sports"],
                "sportType": "Sports",
                "isLive": True,
                "startAt": start,
                "endAt": end,
            },
            {
                "title": "World Rowing Cup",
                "categories": ["Sports"],
                "sportType": "Sports",
                "isLive": True,
                "startAt": start,
                "endAt": end,
            },
            {
                "title": "WSL Surfing",
                "subtitle": "Pipeline Pro",
                "categories": ["Sports"],
                "sportType": "Sports",
                "isLive": True,
                "startAt": start,
                "endAt": end,
            },
        ]
        for program in excluded_cases:
            with self.subTest(title=program["title"]):
                self.assertFalse(build_editor_picks.is_candidate(program, self.now))

        kept_epl = {
            **self.program("Liverpool vs Arsenal", start, end),
            "competition": "Premier League",
            "description": "Live match report of a diving header by Carlos Vela before a striker darts into the box.",
            "isLive": True,
        }
        kept_rugby = {
            "title": "Bristol Bears vs Munster",
            "subtitle": "Pool A",
            "description": "Investec Champions Cup live rugby match.",
            "categories": ["Sports", "Rugby"],
            "sportType": "Rugby",
            "competition": "Champions Cup",
            "isLive": True,
            "startAt": start,
            "endAt": end,
        }
        self.assertTrue(build_editor_picks.is_candidate(kept_epl, self.now))
        self.assertTrue(build_editor_picks.is_candidate(kept_rugby, self.now))

        opener = Mock(return_value=io.BytesIO(b'{"choices":[{"message":{"content":"{\\"picks\\":[]}"}}]}'))
        candidate = {**kept_epl, "id": "event-1", "country": "UK", "channelName": "Sky Sports", "highlightType": "liveSport"}
        build_editor_picks.select_with_opencode_go([candidate], "key", opener=opener)
        prompt_text = json.loads(opener.call_args.args[0].data)["messages"][1]["content"]
        self.assertIn("Exclude darts, snooker, NCAA/college sports, and water sports.", prompt_text)

    def test_preserves_and_labels_womens_champions_league_picks(self):
        candidates = [
            {
                **self.program("UEFA Women's Champions League: Bayern Munich vs Barcelona", "2026-12-16T19:45:00Z", end="2026-12-16T22:00:00Z"),
                "id": "event-1",
                "channelId": "CBSSportsNetworkUSA.us",
                "channelName": "CBS Sports Network",
                "competition": None,
                "highlightType": "liveSport",
            },
            {
                **self.program("Bayern de Munique x Barcelona", "2026-12-16T19:45:00Z", end="2026-12-16T22:00:00Z"),
                "id": "event-2",
                "country": "BR",
                "channelId": "ESPN.us",
                "channelName": "ESPN",
                "categories": ["Liga dos Campeões de Futebol Feminino"],
                "competition": None,
                "highlightType": "liveSport",
            },
            {
                **self.program("UEFA Women's Champions League: Győr vs Metz", "2026-12-16T18:00:00Z", end="2026-12-16T19:30:00Z"),
                "id": "event-3",
                "channelId": "beIN1",
                "channelName": "beIN SPORTS 1",
                "sportType": "Handball",
                "categories": ["Handball"],
                "competition": None,
                "highlightType": "liveSport",
            },
        ]

        selected = build_editor_picks.validate_selection(
            json.dumps({
                "picks": [
                    {"title": "UEFA Women's Champions League: Bayern Munich vs Barcelona", "pick_ids": ["event-1"]},
                    {"title": "Bayern Munich vs Barcelona — Women's Champions League", "pick_ids": ["event-2"]},
                    {"title": "UEFA Women's Champions League: Győr vs Metz", "pick_ids": ["event-3"]},
                ]
            }),
            candidates,
        )

        self.assertEqual(selected[0]["title"], "Bayern Munich vs Barcelona")
        self.assertEqual(selected[0]["competition"], "Women's Champions League")

        self.assertEqual(selected[1]["title"], "Bayern Munich vs Barcelona — Women's Champions League")
        self.assertEqual(selected[1]["competition"], "Women's Champions League")

        self.assertEqual(selected[2]["title"], "Győr vs Metz")
        self.assertIsNone(selected[2]["competition"])

        live_shaped_pick = {
            **self.program("Bayern Munich vs Barcelona — Women's Champions League", "2026-12-16T19:45:00Z", end="2026-12-16T22:00:00Z"),
            "categories": ["Liga dos Campeões de Futebol Feminino"],
            "competition": None,
            "highlightType": "liveSport",
            "channels": [
                {"country": "BR", "channelId": "ESPN.us", "channelName": "ESPN", "sourceTitle": "Bayern de Munique x Barcelona", "startAt": "2026-12-16T19:45:00Z", "endAt": "2026-12-16T22:00:00Z"}
            ],
        }
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "editors-picks.json"
            build_editor_picks.write_output([live_shaped_pick], datetime(2026, 12, 16, 10, 0, tzinfo=timezone.utc), output)
            written = json.loads(output.read_text(encoding="utf-8"))["picks"]

        self.assertEqual(written[0]["competition"], "Women's Champions League")
        self.assertIsNone(live_shaped_pick["competition"])

    def program(self, title, start, end="2026-09-04T21:00:00Z"):
        return {
            "title": title,
            "description": "Live coverage",
            "categories": ["Sports", "Football"],
            "sportType": "Football",
            "competition": "League",
            "startAt": start,
            "endAt": end,
        }

    def write_country(self, path, country, channels):
        (path / f"premium-{country}.json").write_text(
            json.dumps({"country": country, "countryName": country, "channels": channels}),
            encoding="utf-8",
        )


if __name__ == "__main__":
    unittest.main()
