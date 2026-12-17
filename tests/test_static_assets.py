import json
import subprocess
import unittest
from pathlib import Path


class StaticAssetsTest(unittest.TestCase):
    def test_editor_picks_render_all_events_and_distinct_channel_pills(self):
        script = r"""
process.env.TZ = 'UTC';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const app = fs.readFileSync('web/app.js', 'utf8');
const startAt = '2026-09-15T08:00:00Z', endAt = '2026-09-15T10:00:00Z';
const program = { title: 'Live event', startAt, endAt };
const channels = ['one', 'two'].map(id => ({ id, name: id, programs: [program] }));
const pick = { title: 'Live United vs Live City', highlightType: 'liveSport', sportType: 'Tennis', startAt, channels: ['one', 'two', 'alias'].map(channelId => ({
  country: 'US', channelId, sourceTitle: program.title, startAt, endAt
})) };
const context = {
  state: { now: new Date('2026-09-14T19:00:00Z'), editorPicks: Array(20).fill(pick),
    countryDataByCode: new Map([['US', { country: 'US', channels, duplicateChannelAliases: { alias: 'one' } }]]) },
  els: { editorPicks: {}, editorPicksList: {} },
  normalizeSearchText: value => String(value || '').toLowerCase(),
  channelKey: (country, id) => `${country}:${id}`,
  isOverlappingDuplicate: () => false,
  isPreviewTheme: () => false,
  escapeHtml: value => value, formatTime: value => value, flagEmoji: value => value,
  formatGridTickTime: value => value,
};
vm.createContext(context);
vm.runInContext(app.slice(app.indexOf('const SPORT_BUCKETS ='), app.indexOf('function isLiveSportsProgram(')), context);
vm.runInContext(app.slice(app.indexOf('function resolvedEditorPicks()'), app.indexOf('function setLiveSportsOpen(')), context);
assert.equal(vm.runInContext("detectSportBucket({ sportType: 'Football', competition: 'Premier League', categories: ['Cricket'] }).emoji", context), '🏏');
assert.equal(vm.runInContext("detectSportBucket({ title: 'UFC Fight Night', sportType: 'Combat sports' }).emoji", context), '🥊');
for (const [title, emoji] of [
  ['NFL: Detroit Lions at Buffalo Bills', '🏈'],
  ['AFL Preliminary Final: Sydney Swans vs Fremantle', '🏉'],
  ['Arena Football League', '🏈'],
  ['Premier League: Arsenal vs Chelsea', '⚽'],
]) {
  context.footballProgram = { title, sportType: 'Football', categories: ['Sport'] };
  assert.equal(vm.runInContext('detectSportBucket(footballProgram).emoji', context), emoji);
}
assert.equal(vm.runInContext("detectSportBucket({ title: 'NFL documentary', categories: ['Documentary'] })", context), null);
vm.runInContext('renderEditorPicks()', context);
const html = context.els.editorPicksList.innerHTML;
assert.equal((html.match(/class="editor-pick-result"/g) || []).length, 20);
assert.equal((html.match(/class="editor-pick-watch event-title"/g) || []).length, 20);
assert.ok(html.includes('data-channel-key="US:one" data-program-index="0"'));
assert.equal((html.match(/Catch it live on/g) || []).length, 20);
context.state.editorPicks = [
  { ...pick, title: 'Late United vs Late City', startAt: '2026-09-15T08:00:00Z' },
  { ...pick, title: 'Series premiere', highlightType: 'freshProgramme', categories: ['Series'] },
  { ...pick, title: 'Early Town vs Rovers', sportType: 'Soccer', startAt: '2026-09-15T07:30:00Z' },
];
vm.runInContext('renderEditorPicks()', context);
const sportsHtml = context.els.editorPicksList.innerHTML;
assert.equal((sportsHtml.match(/class="editor-pick-result"/g) || []).length, 2);
assert.ok(!sportsHtml.includes('Series premiere'));
assert.ok(sportsHtml.indexOf('Early Town') < sportsHtml.indexOf('Late United'));
assert.ok(sportsHtml.includes('>Tomorrow<'));
assert.ok(sportsHtml.includes('2 matches'));
assert.ok(sportsHtml.includes('>Early Town</span>'));
assert.ok(sportsHtml.includes('>LU</span>') || sportsHtml.includes('editor-pick-crest'));
context.state.editorPicks = ['Bundesliga', 'Ligue 1', 'Serie A', 'La Liga', 'Premier League', '2. Bundesliga', 'LaLiga Hypermotion', 'Ligue 2', 'Serie B', 'EFL Championship'].map(title => ({ ...pick, title, competition: title }));
assert.deepEqual(Array.from(vm.runInContext('resolvedEditorPicks().map(row => row.pick.title)', context)), ['Premier League', 'La Liga', 'Serie A', 'Ligue 1', 'Bundesliga']);
assert.equal(vm.runInContext("editorPickLeagueRank({ title: 'Caribbean Premier League', categories: ['Cricket'], competition: 'Premier League' })", context), 5);
assert.equal(vm.runInContext("editorPickLeagueRank({ title: 'Argentine Primera División', competition: 'Premier League', description: 'The premier league in Argentina' })", context), 5);
const many = ['US', 'FR', 'DE'].flatMap(country => Array.from({length: 4}, (_, i) => ({ country, channelId: country + i, sourceTitle: program.title, startAt, endAt })));
context.state.countryDataByCode = new Map(['US', 'FR', 'DE'].map(country => [country, {country, channels: many.filter(c => c.country === country).map(c => ({id: c.channelId, name: c.channelId, programs: [program]}))}]));
context.state.editorPicks = [{ ...pick, channels: many }];
vm.runInContext('renderEditorPicks()', context);
const manyHtml = context.els.editorPicksList.innerHTML;
assert.equal((manyHtml.match(/class="editor-pick-watch event-title"/g) || []).length, 1);
assert.ok(manyHtml.includes('+8 more'));
for (const country of ['US', 'FR', 'DE']) assert.ok(!manyHtml.includes(`data-channel-key="${country}:${country}3"`));
assert.ok(sportsHtml.includes('editor-pick-crest'));
assert.ok(fs.readFileSync('web/index.html', 'utf8').includes("<h2 id=\"guide-title\" class=\"guide-title\">Today's Editors Picks in Sports</h2>"));
context.state.now = new Date(endAt);
vm.runInContext('renderEditorPicks()', context);
assert.equal(context.els.editorPicks.hidden, false);
assert.ok(context.els.editorPicksList.innerHTML.includes('No upcoming editor’s picks'));
"""
        subprocess.run(["node", "-e", script], cwd=Path(__file__).resolve().parents[1], check=True)

    def test_editor_picks_grid_covers_window_and_list_shows_only_later(self):
        script = r"""
process.env.TZ = 'UTC';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const app = fs.readFileSync('web/app.js', 'utf8');
const liveProgram = { title: 'Live event', startAt: '2026-09-14T18:00:00Z', endAt: '2026-09-14T20:00:00Z' };
const farProgram = { title: 'Live event', startAt: '2026-09-15T08:00:00Z', endAt: '2026-09-15T10:00:00Z' };
const channels = [{ id: 'one', name: 'one', programs: [liveProgram, farProgram] }];
const airing = (program) => ({ country: 'US', channelId: 'one', sourceTitle: program.title, startAt: program.startAt, endAt: program.endAt });
const live = { title: 'Live event', highlightType: 'liveSport', sportType: 'Tennis', startAt: liveProgram.startAt, endAt: liveProgram.endAt, channels: [airing(liveProgram)] };
const far = { title: 'Far event', highlightType: 'liveSport', sportType: 'Tennis', startAt: farProgram.startAt, endAt: farProgram.endAt, channels: [airing(farProgram)] };
const context = {
  state: { now: new Date('2026-09-14T19:00:00Z'), editorPicks: [live, far],
    countryDataByCode: new Map([['US', { country: 'US', channels, duplicateChannelAliases: {} }]]) },
  els: { editorPicks: {}, editorPicksList: {} },
  normalizeSearchText: value => String(value || '').toLowerCase(),
  channelKey: (country, id) => `${country}:${id}`,
  isOverlappingDuplicate: () => false,
  isPreviewTheme: () => false,
  escapeHtml: value => String(value ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;'),
  formatTime: value => new Date(value).toISOString(),
  formatGridTickTime: value => new Date(value).toISOString(),
  flagEmoji: value => value,
};
vm.createContext(context);
vm.runInContext(app.slice(app.indexOf('const SPORT_BUCKETS ='), app.indexOf('function isLiveSportsProgram(')), context);
vm.runInContext(app.slice(app.indexOf('function resolvedEditorPicks()'), app.indexOf('function setLiveSportsOpen(')), context);
vm.runInContext('renderEditorPicks()', context);
const html = context.els.editorPicksList.innerHTML;
assert.ok(html.includes('Now and soon'));
assert.ok(!html.includes('Next 12 hours'));
assert.ok(!html.includes('Blocks positioned'));
assert.ok(!html.includes('more in the list below'));
// Grid holds the live event; the list holds only the far event, with no now marker.
assert.equal((html.match(/editor-pick-grid-block /g) || []).length, 1);
assert.equal((html.match(/class="editor-pick-result"/g) || []).length, 1);
assert.ok(html.includes('>Far event</span>'));
assert.ok(!html.includes('event-now-indicator'));
assert.ok(html.includes('editor-pick-grid-now'));
// Tick labels are times only, never dates.
for (const tick of html.match(/editor-pick-grid-tick"[^>]*>([^<]+)</g) || []) assert.ok(!tick.includes(','));
// Everything inside the grid: the list says so instead of going blank.
context.state.editorPicks = [live];
vm.runInContext('renderEditorPicks()', context);
const gridOnly = context.els.editorPicksList.innerHTML;
assert.equal((gridOnly.match(/editor-pick-grid-block /g) || []).length, 1);
assert.equal((gridOnly.match(/class="editor-pick-result"/g) || []).length, 0);
assert.ok(gridOnly.includes('Everything upcoming is in the grid above.'));
"""
        subprocess.run(["node", "-e", script], cwd=Path(__file__).resolve().parents[1], check=True)

    def test_editor_pick_team_logos_fall_back_to_monograms(self):
        script = r"""
process.env.TZ = 'UTC';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const app = fs.readFileSync('web/app.js', 'utf8');
const context = {
  state: { teamLogos: { 'nottingham forest': 'https://example.com/n.png', 'leeds': 'https://example.com/l.png' } },
  escapeHtml: value => String(value ?? ''),
};
vm.createContext(context);
vm.runInContext(app.slice(app.indexOf('const EDITOR_PICK_CREST_COLORS'), app.indexOf('function renderEditorPicks')), context);
const logo = vm.runInContext('editorPickCrest("Nottingham Forest")', context);
assert.ok(logo.includes('<img class="editor-pick-crest-logo"'));
assert.ok(logo.includes('https://example.com/n.png'));
assert.ok(logo.includes('onerror='));
assert.ok(!logo.includes('background:'));
const mono = vm.runInContext('editorPickCrest("Nowhere FC")', context);
assert.ok(!mono.includes('<img'));
assert.ok(mono.includes('>N</span>') || mono.includes('NF</span>'));
assert.equal(vm.runInContext('teamLogoUrl("  NOTTINGHAM forest!! ")', context), 'https://example.com/n.png');
assert.equal(vm.runInContext('teamLogoUrl("Leeds United")', context), 'https://example.com/l.png');
const monoBg = vm.runInContext('editorPickCrest("Nowhere FC")', context);
assert.ok(monoBg.includes('background:'));
"""
        subprocess.run(["node", "-e", script], cwd=Path(__file__).resolve().parents[1], check=True)

    def test_times_on_other_local_dates_include_the_date(self):
        subprocess.run(['node', '-e', r"""
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
process.env.TZ = 'America/Toronto';
const app = fs.readFileSync('web/app.js', 'utf8');
const context = {state: {now: new Date('2026-09-19T17:53:00Z')}};
vm.createContext(context);
vm.runInContext(app.slice(app.indexOf('function formatTime('), app.indexOf('function formatCurrentTime(')), context);
const format = value => { context.value = value; return vm.runInContext('formatTime(value)', context); };
const expected = (value, otherDay) => new Intl.DateTimeFormat(undefined, {
  ...(otherDay ? {month: 'short', day: 'numeric'} : {}), hour: 'numeric', minute: '2-digit',
}).format(new Date(value));
for (const [value, otherDay] of [
  ['2026-09-19T16:20:00Z', false],
  ['2026-09-20T12:50:00Z', true], // Live picks: tomorrow's 8:50 AM is below Now.
  ['2026-09-20T01:00:00Z', false], // UTC tomorrow is still today locally.
  ['2026-09-19T01:00:00Z', true],
]) assert.equal(format(value), expected(value, otherDay));
context.state.now = new Date('2026-09-20T04:00:00Z');
assert.equal(format('2026-09-20T12:50:00Z'), expected('2026-09-20T12:50:00Z', false));
assert.equal(format('2026-09-19T16:20:00Z'), expected('2026-09-19T16:20:00Z', true));
"""], cwd=Path(__file__).resolve().parents[1], check=True)

    def test_event_time_marker_tracks_now_and_handles_empty_lists(self):
        subprocess.run(['node', '-e', r"""
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const app = fs.readFileSync('web/app.js', 'utf8');
const context = {state: {now: new Date('2026-09-18T18:00:00Z')},
  formatTime: value => value.toISOString(), escapeHtml: value => value};
vm.createContext(context);
vm.runInContext(app.slice(app.indexOf('function renderTimedEvents('), app.indexOf('function renderEditorPicks(')), context);
const render = starts => {
  context.events = starts.map(hour => ({start: `2026-09-18T${hour}:00:00Z`, title: `Event ${hour}`}));
  return vm.runInContext('renderTimedEvents(events, e => e.start, e => `<article>${e.title}</article>`, "No events")', context);
};
let html = render(['17', '18', '19']);
assert.equal((html.match(/class="event-now-indicator"/g) || []).length, 1);
assert.ok(html.indexOf('Event 18') < html.indexOf('Now ·'));
assert.ok(html.indexOf('Now ·') < html.indexOf('Event 19'));
assert.ok(render(['19']).indexOf('Now ·') < render(['19']).indexOf('Event 19'));
html = render(['19', '17', '18']);
assert.ok(html.indexOf('Event 18') < html.indexOf('Now ·'));
assert.ok(html.indexOf('Now ·') < html.indexOf('Event 19'));
context.state.now = new Date('2026-09-18T19:01:00Z');
html = render(['17', '18', '19']);
assert.ok(html.indexOf('Now ·') > html.indexOf('Event 19'));
assert.ok(html.includes('datetime="2026-09-18T19:01:00.000Z"'));
html = render([]);
assert.ok(html.includes('Now ·'));
assert.ok(html.includes('No events'));
"""], cwd=Path(__file__).resolve().parents[1], check=True)

    def test_mobile_sidebar_dismisses_only_on_noninteractive_outside_clicks(self):
        script = r"""
process.env.TZ = 'UTC';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const app = fs.readFileSync('web/app.js', 'utf8');
let click, mobile = true, inside = false, interactive = false;
const context = {
  document: { addEventListener: (type, handler) => { click = handler; } },
  state: { mobileView: 'picker' },
  els: { channelPicker: { contains: () => inside } },
  isMobileLayout: () => mobile,
  setMobileView: view => { context.state.mobileView = view; },
};
vm.createContext(context);
vm.runInContext(app.slice(app.indexOf('document.addEventListener("click"'), app.indexOf('els.clearSelection.addEventListener("click"')), context);
assert.equal(typeof click, 'function');
const event = { target: { closest: () => interactive } };
for (const scenario of [
  [true, false, false, 'guide'],
  [true, true, false, 'picker'],
  [true, false, true, 'picker'],
  [false, false, false, 'picker'],
]) {
  [mobile, inside, interactive] = scenario;
  context.state.mobileView = 'picker';
  click(event);
  assert.equal(context.state.mobileView, scenario[3]);
}
"""
        subprocess.run(["node", "-e", script], cwd=Path(__file__).resolve().parents[1], check=True)

    def test_editor_picks_trim_uefa_champions_league_prefix_in_grid_teams(self):
        script = r"""
process.env.TZ = 'UTC';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const app = fs.readFileSync('web/app.js', 'utf8');
const startAt = '2026-09-15T19:00:00Z', endAt = '2026-09-15T21:00:00Z';
const program = { title: 'UEFA Champions League 26/27 - Barcelona x Man. City', startAt, endAt };
const channels = [{ id: 'dazn1', name: 'DAZN 1', programs: [program] }];
const basePick = {
  highlightType: 'liveSport',
  sportType: 'Football',
  competition: 'Champions League',
  startAt,
  endAt,
  channels: [{ country: 'PT', channelId: 'dazn1', sourceTitle: program.title, startAt, endAt }],
};
const context = {
  state: {
    now: new Date('2026-09-14T12:00:00Z'),
    editorPicks: [],
    countryDataByCode: new Map([['PT', { country: 'PT', channels, duplicateChannelAliases: {} }]]),
  },
  els: { editorPicks: {}, editorPicksList: {} },
  normalizeSearchText: value => String(value || '').toLowerCase(),
  channelKey: (country, id) => `${country}:${id}`,
  isOverlappingDuplicate: () => false,
  isPreviewTheme: () => false,
  escapeHtml: value => String(value ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;'),
  formatTime: value => new Date(value).toISOString(),
  formatGridTickTime: value => new Date(value).toISOString(),
  flagEmoji: value => value,
};
vm.createContext(context);
vm.runInContext(app.slice(app.indexOf('const SPORT_BUCKETS ='), app.indexOf('function isLiveSportsProgram(')), context);
vm.runInContext(app.slice(app.indexOf('function resolvedEditorPicks()'), app.indexOf('function setLiveSportsOpen(')), context);
for (const title of ['UEFA Champions League: Barcelona vs Manchester City', 'Barcelona vs Manchester City']) {
  const pick = { ...basePick, title };
  assert.equal(vm.runInContext(`pickDisplayTitle(${JSON.stringify(pick)})`, context), 'Barcelona vs Manchester City');
  assert.deepEqual(
    JSON.parse(vm.runInContext(`JSON.stringify(editorPickTeams(${JSON.stringify(pick)}))`, context)),
    { home: 'Barcelona', away: 'Manchester City' }
  );
  context.state.editorPicks = [pick];
  vm.runInContext('renderEditorPicks()', context);
  const html = context.els.editorPicksList.innerHTML;
  assert.ok(html.includes('Champions League</span>'));
  assert.ok(html.includes('>Barcelona</span>'));
  assert.ok(html.includes('>Manchester City</span>'));
  assert.ok(!html.includes('>UEFA Champions League: Barcelona</span>'));
}
"""
        subprocess.run(["node", "-e", script], cwd=Path(__file__).resolve().parents[1], check=True)

    def test_editor_picks_expire_without_reload(self):
        app = (Path(__file__).resolve().parents[1] / "web" / "app.js").read_text(encoding="utf-8")

        self.assertIn("new Date(channel.programs[index].endAt).getTime() > state.now.getTime()", app)
        self.assertIn("renderEditorPicks();", app[app.index("window.setInterval"):])

    def test_editor_picks_split_at_matchups_and_resolve_nhl_nfl_nba_logos(self):
        script = r"""
process.env.TZ = 'UTC';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const app = fs.readFileSync('web/app.js', 'utf8');
const teamLogos = JSON.parse(fs.readFileSync('web/data/team-logos.json', 'utf8'));
const startAt = '2026-09-15T19:00:00Z', endAt = '2026-09-15T22:00:00Z';
const program = { title: 'Live game', startAt, endAt };
const channels = [{ id: 'espn', name: 'ESPN', programs: [program] }];
const makePick = (overrides) => ({
  highlightType: 'liveSport',
  startAt,
  endAt,
  channels: [{ country: 'US', channelId: 'espn', sourceTitle: program.title, startAt, endAt }],
  ...overrides,
});
const context = {
  state: {
    now: new Date('2026-09-14T12:00:00Z'),
    teamLogos,
    editorPicks: [],
    countryDataByCode: new Map([['US', { country: 'US', channels, duplicateChannelAliases: {} }]]),
  },
  els: { editorPicks: {}, editorPicksList: {} },
  normalizeSearchText: value => String(value || '').toLowerCase(),
  channelKey: (country, id) => `${country}:${id}`,
  isOverlappingDuplicate: () => false,
  isPreviewTheme: () => false,
  escapeHtml: value => String(value ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;'),
  formatTime: value => new Date(value).toISOString(),
  formatGridTickTime: value => new Date(value).toISOString(),
  flagEmoji: value => value,
};
vm.createContext(context);
vm.runInContext(app.slice(app.indexOf('const SPORT_BUCKETS ='), app.indexOf('function isLiveSportsProgram(')), context);
vm.runInContext(app.slice(app.indexOf('function resolvedEditorPicks()'), app.indexOf('function setLiveSportsOpen(')), context);

const matchups = [
  [makePick({ title: 'Vancouver Canucks at Los Angeles Kings — NHL', competition: 'NHL', sportType: 'Hockey' }), 'Vancouver Canucks', 'Los Angeles Kings', 'images/team-logos/nhl/vancouver-canucks.png', 'images/team-logos/nhl/los-angeles-kings.png'],
  [makePick({ title: 'Chicago Bears at Miami Dolphins — NFL', competition: 'NFL', sportType: 'American Football' }), 'Chicago Bears', 'Miami Dolphins', 'chicago-bears_small_circle_badge.png', 'miami-dolphins_small_circle_badge.png'],
  [makePick({ title: 'Toronto Raptors at Oklahoma City Thunder — NBA', competition: 'NBA', sportType: 'Basketball' }), 'Toronto Raptors', 'Oklahoma City Thunder', 'toronto-raptors_small_circle_badge.png', 'oklahoma-city-thunder_small_circle_badge.png'],
  [makePick({ title: 'Philadelphia 76ers @ Orlando Magic — NBA', competition: 'NBA', sportType: 'Basketball' }), 'Philadelphia 76ers', 'Orlando Magic', 'philadelphia-76ers_small_circle_badge.png', 'orlando-magic_small_circle_badge.png'],
];

for (const [pick, home, away, homeLogo, awayLogo] of matchups) {
  assert.deepEqual(
    JSON.parse(vm.runInContext(`JSON.stringify(editorPickTeams(${JSON.stringify(pick)}))`, context)),
    { home, away }
  );
  context.state.editorPicks = [pick];
  vm.runInContext('renderEditorPicks()', context);
  const html = context.els.editorPicksList.innerHTML;
  assert.equal((html.match(/class="editor-pick-team"/g) || []).length, 2, pick.title);
  assert.equal((html.match(/class="editor-pick-crest-logo"/g) || []).length, 2, pick.title);
  assert.ok(html.includes(`>${home}</span>`), pick.title);
  assert.ok(html.includes(`>${away}</span>`), pick.title);
  assert.ok(html.includes(homeLogo), pick.title);
  assert.ok(html.includes(awayLogo), pick.title);
}

for (const nonMatchup of [
  makePick({ title: 'UFC Fight Night at O2 Arena', competition: 'UFC', sportType: 'Combat sports' }),
  makePick({ title: 'PGA Tour: Championship at Augusta', sportType: 'Golf' }),
]) {
  assert.equal(vm.runInContext(`editorPickTeams(${JSON.stringify(nonMatchup)})`, context), null);
  context.state.editorPicks = [nonMatchup];
  vm.runInContext('renderEditorPicks()', context);
  const html = context.els.editorPicksList.innerHTML;
  assert.equal((html.match(/class="editor-pick-team"/g) || []).length, 1, nonMatchup.title);
  assert.ok(!html.includes('editor-pick-crest-logo'), nonMatchup.title);
}
"""
        subprocess.run(["node", "-e", script], cwd=Path(__file__).resolve().parents[1], check=True)

    def test_team_logos_catalog_covers_nhl_nfl_nba_and_aliases(self):
        root = Path(__file__).resolve().parents[1]
        logos = json.loads((root / "web" / "data" / "team-logos.json").read_text(encoding="utf-8"))

        nhl_teams = [
            "anaheim ducks", "boston bruins", "buffalo sabres", "calgary flames",
            "carolina hurricanes", "chicago blackhawks", "colorado avalanche",
            "columbus blue jackets", "dallas stars", "detroit red wings",
            "edmonton oilers", "florida panthers", "los angeles kings",
            "minnesota wild", "montreal canadiens", "nashville predators",
            "new jersey devils", "new york islanders", "new york rangers",
            "ottawa senators", "philadelphia flyers", "pittsburgh penguins",
            "san jose sharks", "seattle kraken", "st louis blues",
            "tampa bay lightning", "toronto maple leafs", "utah mammoth",
            "vancouver canucks", "vegas golden knights", "washington capitals",
            "winnipeg jets",
        ]
        nfl_teams = [
            "arizona cardinals", "atlanta falcons", "baltimore ravens", "buffalo bills",
            "carolina panthers", "chicago bears", "cincinnati bengals", "cleveland browns",
            "dallas cowboys", "denver broncos", "detroit lions", "green bay packers",
            "houston texans", "indianapolis colts", "jacksonville jaguars", "kansas city chiefs",
            "las vegas raiders", "los angeles chargers", "los angeles rams", "miami dolphins",
            "minnesota vikings", "new england patriots", "new orleans saints", "new york giants",
            "new york jets", "philadelphia eagles", "pittsburgh steelers", "san francisco 49ers",
            "seattle seahawks", "tampa bay buccaneers", "tennessee titans", "washington commanders",
        ]
        nba_teams = [
            "atlanta hawks", "boston celtics", "brooklyn nets", "charlotte hornets",
            "chicago bulls", "cleveland cavaliers", "dallas mavericks", "denver nuggets",
            "detroit pistons", "golden state warriors", "houston rockets", "indiana pacers",
            "la clippers", "los angeles lakers", "memphis grizzlies", "miami heat",
            "milwaukee bucks", "minnesota timberwolves", "new orleans pelicans", "new york knicks",
            "oklahoma city thunder", "orlando magic", "philadelphia 76ers", "phoenix suns",
            "portland trail blazers", "sacramento kings", "san antonio spurs", "toronto raptors",
            "utah jazz", "washington wizards",
        ]

        for team in nhl_teams:
            self.assertIn(team, logos)
            rel_path = logos[team]
            self.assertTrue(rel_path.startswith("images/team-logos/nhl/"), team)
            self.assertTrue((root / "web" / rel_path).is_file(), rel_path)

        for team in nfl_teams + nba_teams:
            self.assertIn(team, logos)
            self.assertTrue(logos[team].endswith("_small_circle_badge.png"), team)

        for alias in ("los angeles clippers", "utah hockey club", "inter milan", "bayern munich"):
            self.assertIn(alias, logos)

    def test_index_html_description_and_footer_copy(self):
        html = (Path(__file__).resolve().parents[1] / "web" / "index.html").read_text(encoding="utf-8")
        self.assertIn(
            '<p class="sidebar-description">Find what\'s on TV now. Pick a live event or a channel from the countries listed in the sidebar.</p>',
            html,
        )
        self.assertNotIn("This is a simple app to find what's on TV.", html)
        self.assertIn(
            '<a href="https://github.com/pmusaraj/whatson" target="_blank" rel="noreferrer">GitHub</a></footer>',
            html,
        )
        self.assertNotIn("for questions, issues, and requests.", html)

    def test_editor_picks_render_womens_champions_league_badge_and_teams(self):
        script = r"""
process.env.TZ = 'UTC';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const app = fs.readFileSync('web/app.js', 'utf8');
const startAt = '2026-12-16T19:45:00Z', endAt = '2026-12-16T22:00:00Z';
const program = { title: 'Bayern de Munique x Barcelona', startAt, endAt };
const channels = [{ id: 'ESPN.us', name: 'ESPN', programs: [program] }];
const makePick = (overrides) => ({
  highlightType: 'liveSport',
  sportType: 'Football',
  startAt,
  endAt,
  channels: [{ country: 'BR', channelId: 'ESPN.us', sourceTitle: program.title, startAt, endAt }],
  ...overrides,
});
const context = {
  state: {
    now: new Date('2026-12-15T12:00:00Z'),
    editorPicks: [],
    countryDataByCode: new Map([['BR', { country: 'BR', channels, duplicateChannelAliases: {} }]]),
  },
  els: { editorPicks: {}, editorPicksList: {} },
  normalizeSearchText: value => String(value || '').toLowerCase(),
  channelKey: (country, id) => `${country}:${id}`,
  isOverlappingDuplicate: () => false,
  isPreviewTheme: () => false,
  escapeHtml: value => String(value ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;'),
  formatTime: value => new Date(value).toISOString(),
  formatGridTickTime: value => new Date(value).toISOString(),
  flagEmoji: value => value,
};
vm.createContext(context);
vm.runInContext(app.slice(app.indexOf('const SPORT_BUCKETS ='), app.indexOf('function isLiveSportsProgram(')), context);
vm.runInContext(app.slice(app.indexOf('function resolvedEditorPicks()'), app.indexOf('function setLiveSportsOpen(')), context);

const cases = [
  makePick({ title: "Bayern Munich vs Barcelona — Women's Champions League", competition: null, categories: ['Liga dos Campeões de Futebol Feminino'] }),
  makePick({ title: "UEFA Women's Champions League: Bayern Munich vs Barcelona", competition: "Women's Champions League", categories: ['Football'] }),
  makePick({ title: "Bayern Munich vs Barcelona — Women\u2019s Champions League", competition: "Women's Champions League", categories: [] }),
  makePick({ title: 'Bayern Munich vs Barcelona', competition: null, categories: ['Liga dos Campeões de Futebol Feminino'] }),
];

for (const pick of cases) {
  assert.deepEqual(
    JSON.parse(vm.runInContext(`JSON.stringify(pickLeague(${JSON.stringify(pick)}))`, context)),
    { label: "Women's Champions League", cls: 'ucl' }
  );
  assert.equal(vm.runInContext(`pickDisplayTitle(${JSON.stringify(pick)})`, context), 'Bayern Munich vs Barcelona');
  assert.deepEqual(
    JSON.parse(vm.runInContext(`JSON.stringify(editorPickTeams(${JSON.stringify(pick)}))`, context)),
    { home: 'Bayern Munich', away: 'Barcelona' }
  );
  context.state.editorPicks = [pick];
  vm.runInContext('renderEditorPicks()', context);
  const html = context.els.editorPicksList.innerHTML;
  assert.ok(html.includes(">Women's Champions League</span>"), pick.title);
  assert.ok(!html.includes('>Champions League</span>'), pick.title);
  assert.ok(html.includes(">Women's Champions League</span>") || html.includes("Women's Champions League"), pick.title);
  assert.ok(html.includes('league-ucl'), pick.title);
}

// Verify grid block header also shows Women's Champions League when pick falls inside the grid window.
context.state.now = new Date('2026-12-16T18:00:00Z');
context.state.editorPicks = [cases[0]];
vm.runInContext('renderEditorPicks()', context);
const gridHtml = context.els.editorPicksList.innerHTML;
assert.ok(gridHtml.includes('<span class="editor-pick-grid-block-league">Women\'s Champions League</span>'));
assert.ok(!gridHtml.includes('<span class="editor-pick-grid-block-league">Champions League</span>'));
"""
        subprocess.run(["node", "-e", script], cwd=Path(__file__).resolve().parents[1], check=True)

    def test_support_html_includes_test_public_feed_link(self):
        html = (Path(__file__).resolve().parents[1] / "web" / "support" / "index.html").read_text(encoding="utf-8")
        self.assertIn('href="https://raw.githubusercontent.com/pmusaraj/whatson/main/data/public-tv.m3u"', html)
        self.assertIn('href="https://github.com/pmusaraj/whatson/blob/main/data/public-tv.m3u"', html)
        self.assertIn("for testing purposes", html.lower())


if __name__ == "__main__":
    unittest.main()