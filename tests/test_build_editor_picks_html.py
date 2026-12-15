import importlib.util
import unittest
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("picks_html", ROOT / "scripts/build_editor_picks_html.py")
assert spec is not None and spec.loader is not None
picks_html = importlib.util.module_from_spec(spec)
spec.loader.exec_module(picks_html)


class EditorPicksHtmlTest(unittest.TestCase):
    def test_html_is_current_sorted_escaped_and_rebuilt_without_duplicates(self):
        now = datetime(2026, 9, 14, 12, tzinfo=timezone.utc)
        pick = {
            "title": "Late United vs Late City <event>", "highlightType": "liveSport",
            "startAt": "2026-09-14T16:00:00Z",
            "channels": [{"channelName": "Sports & TV", "endAt": "2026-09-14T18:00:00Z"}],
        }
        picks = [pick, {**pick, "title": "Early Town vs Rovers", "startAt": "2026-09-14T15:00:00+02:00"},
                 {**pick, "title": "Series", "highlightType": "freshProgramme"},
                 {**pick, "title": "Expired", "channels": [{"endAt": now.isoformat()}]}]
        template = (ROOT / "web/index.html").read_text()
        result = picks_html.build_html(template, picks, now)
        self.assertLess(result.index('Early Town'), result.index('Late United'))
        self.assertIn("Late City &lt;event&gt;", result)
        self.assertIn(">LU<", result)
        self.assertIn('>13:00</div>', result)
        self.assertNotIn("Sep 14", result)
        self.assertNotIn(">Series<", result)
        self.assertNotIn("Expired", result)
        self.assertEqual(result.count('class="editor-pick-result"'), 2)
        self.assertIn("Tonight", result)
        self.assertIn("2 matches", result)
        self.assertIn("<section id=\"editor-picks\" class=\"editor-picks\" aria-label=\"Editor's Picks\">", result)
        self.assertNotIn('<summary>', result)
        self.assertEqual(picks_html.build_html(result, picks, now), result)
        channels = [{"country": country, "channelName": f"{country}{i}", "endAt": "2026-09-14T18:00:00Z"}
                    for country in ["US", "FR", "DE"] for i in range(4)]
        ranked = picks_html.render_picks([{**pick, "title": f"{league} United vs {league} City",
                                           "competition": league, "channels": channels}
                                          for league in ["Bundesliga", "Ligue 1", "Serie A", "La Liga", "Premier League", "LaLiga Hypermotion"]], now)
        self.assertLess(ranked.index("Premier League City"), ranked.index("La Liga City"))
        self.assertLess(ranked.index("Serie A City"), ranked.index("Ligue 1 City"))
        self.assertNotIn("Hypermotion", ranked)
        self.assertEqual(ranked.count('class="editor-pick-watch"'), 5)
        self.assertEqual(ranked.count('+8 more'), 5)
        self.assertNotIn("US3", ranked)
        empty = picks_html.build_html(result, [], now)
        self.assertNotIn('class="editor-pick-result"', empty)
        self.assertIn("aria-label=\"Editor's Picks\" hidden", empty)

    def test_trims_uefa_champions_league_prefix_in_grid_teams(self):
        now = datetime(2026, 9, 14, 12, tzinfo=timezone.utc)
        for title in ("UEFA Champions League: Barcelona vs Manchester City", "Barcelona vs Manchester City"):
            with self.subTest(title=title):
                html = picks_html.render_picks([{
                    "title": title,
                    "competition": "Champions League",
                    "highlightType": "liveSport",
                    "startAt": "2026-09-14T19:00:00Z",
                    "channels": [{"country": "PT", "channelName": "DAZN 1", "endAt": "2026-09-14T21:00:00Z"}],
                }], now)
                self.assertIn("Champions League</span>", html)
                self.assertIn(">Barcelona</span>", html)
                self.assertIn(">Manchester City</span>", html)
                self.assertNotIn("UEFA Champions League: Barcelona", html)

    def test_splits_at_matchups_and_resolves_nhl_nfl_nba_logos(self):
        now = datetime(2026, 9, 14, 12, tzinfo=timezone.utc)
        cases = [
            ("Vancouver Canucks at Los Angeles Kings — NHL", "NHL", "Hockey", "Vancouver Canucks", "Los Angeles Kings", "images/team-logos/nhl/vancouver-canucks.png", "images/team-logos/nhl/los-angeles-kings.png"),
            ("Chicago Bears at Miami Dolphins — NFL", "NFL", "American Football", "Chicago Bears", "Miami Dolphins", "chicago-bears_small_circle_badge.png", "miami-dolphins_small_circle_badge.png"),
            ("Toronto Raptors at Oklahoma City Thunder — NBA", "NBA", "Basketball", "Toronto Raptors", "Oklahoma City Thunder", "toronto-raptors_small_circle_badge.png", "oklahoma-city-thunder_small_circle_badge.png"),
            ("Philadelphia 76ers @ Orlando Magic — NBA", "NBA", "Basketball", "Philadelphia 76ers", "Orlando Magic", "philadelphia-76ers_small_circle_badge.png", "orlando-magic_small_circle_badge.png"),
            ("NHL Hockey: Boston Bruins at Carolina Hurricanes", "NHL", "Hockey", "Boston Bruins", "Carolina Hurricanes", "images/team-logos/nhl/boston-bruins.png", "images/team-logos/nhl/carolina-hurricanes.png"),
        ]
        for title, comp, sport, home, away, home_logo, away_logo in cases:
            with self.subTest(title=title):
                pick = {
                    "title": title,
                    "competition": comp,
                    "sportType": sport,
                    "highlightType": "liveSport",
                    "startAt": "2026-09-14T19:00:00Z",
                    "channels": [{"country": "US", "channelName": "ESPN", "endAt": "2026-09-14T22:00:00Z"}],
                }
                self.assertEqual(picks_html.split_teams(pick), (home, away))
                html = picks_html.render_picks([pick], now)
                self.assertEqual(html.count('class="editor-pick-team"'), 2)
                self.assertEqual(html.count('class="editor-pick-crest-logo"'), 2)
                self.assertIn(f">{home}</span>", html)
                self.assertIn(f">{away}</span>", html)
                self.assertIn(home_logo, html)
                self.assertIn(away_logo, html)

        for title, comp, sport in [
            ("UFC Fight Night at O2 Arena", "UFC", "Combat sports"),
            ("PGA Tour: Championship at Augusta", None, "Golf"),
        ]:
            with self.subTest(non_matchup=title):
                pick = {
                    "title": title,
                    "competition": comp,
                    "sportType": sport,
                    "highlightType": "liveSport",
                    "startAt": "2026-09-14T19:00:00Z",
                    "channels": [{"country": "US", "channelName": "ESPN", "endAt": "2026-09-14T22:00:00Z"}],
                }
                self.assertIsNone(picks_html.split_teams(pick))
                html = picks_html.render_picks([pick], now)
                self.assertEqual(html.count('class="editor-pick-team"'), 1)
                self.assertNotIn("editor-pick-crest-logo", html)

    def test_renders_womens_champions_league_badge_and_strips_suffix_and_prefix(self):
        now = datetime(2026, 12, 16, 12, tzinfo=timezone.utc)
        cases = [
            {
                "title": "Bayern Munich vs Barcelona — Women's Champions League",
                "competition": None,
                "categories": ["Liga dos Campeões de Futebol Feminino"],
            },
            {
                "title": "UEFA Women's Champions League: Bayern Munich vs Barcelona",
                "competition": "Women's Champions League",
                "categories": ["Football"],
            },
            {
                "title": "Bayern Munich vs Barcelona — Women\u2019s Champions League",
                "competition": "Women's Champions League",
                "categories": [],
            },
            {
                "title": "Bayern Munich vs Barcelona",
                "competition": None,
                "categories": ["Liga dos Campeões de Futebol Feminino"],
            },
        ]
        for case in cases:
            with self.subTest(title=case["title"]):
                pick = {
                    **case,
                    "sportType": "Football",
                    "highlightType": "liveSport",
                    "startAt": "2026-12-16T19:45:00Z",
                    "channels": [{"country": "BR", "channelName": "ESPN", "endAt": "2026-12-16T22:00:00Z"}],
                }
                self.assertEqual(picks_html.pick_league(pick), ("Women's Champions League", "ucl"))
                self.assertEqual(picks_html.display_title(pick), "Bayern Munich vs Barcelona")
                self.assertEqual(picks_html.split_teams(pick), ("Bayern Munich", "Barcelona"))
                html = picks_html.render_picks([pick], now)
                self.assertIn(">Women&#x27;s Champions League</span>", html)
                self.assertNotIn(">Champions League</span>", html)
                self.assertIn(">Bayern Munich</span>", html)
                self.assertIn(">Barcelona</span>", html)
