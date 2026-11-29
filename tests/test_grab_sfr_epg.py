import unittest
from xml.etree import ElementTree as ET
from scripts.grab_sfr_epg import build_guide, xmltv_time


class SfrGuideTest(unittest.TestCase):
    def test_channels_stay_separate_and_repeated_events_are_deduplicated(self):
        channels = ET.fromstring('<channels><channel site_id="1" xmltv_id="TF1.fr">TF1</channel><channel site_id="2" xmltv_id="France2.fr">France 2</channel></channels>')
        def listing(title):
            return [dict(title=title, startDate=1789488000000, endDate=1789491600000,
                         longSynopsis='News & culture', genre='News')]
        day = {'1': listing('One'), '2': listing('Two'), '3': listing('Unselected')}
        root = build_guide(channels, [day, day]).getroot()
        programmes = root.findall('programme')
        self.assertEqual([(p.get('channel'), p.findtext('title')) for p in programmes], [('France2.fr', 'Two'), ('TF1.fr', 'One')])
        self.assertEqual(programmes[0].get('stop'), '20260915170000 +0000')
        self.assertEqual(programmes[0].findtext('desc'), 'News & culture')
        self.assertEqual(programmes[0].findtext('category'), 'News')

    def test_empty_results_cannot_replace_a_snapshot(self):
        with self.assertRaises(ValueError):
            build_guide(ET.fromstring('<channels/>'), [{}])

    def test_offsets_convert_to_utc(self):
        self.assertEqual(xmltv_time('2026-09-15T23:00:00+02:00'), xmltv_time(1789506000000))

    def test_live_flags_replays_and_synopsis_matchup_extraction(self):
        channels = ET.fromstring(
            '<channels>'
            '<channel site_id="4210" xmltv_id="Ligue1Plus1.fr">LIGUE 1+</channel>'
            '<channel site_id="3501" xmltv_id="CanalPlusFoot.fr">CANAL+ FOOT</channel>'
            '<channel site_id="2" xmltv_id="13emeRue.fr">13eme rue</channel>'
            '</channels>'
        )
        segment = {
            '4210': [
                {
                    'title': "Football : Ligue 1 McDonald's",
                    'startDate': 1795950000000,
                    'endDate': 1795957200000,
                    'longSynopsis': "Match de la Journée 12 opposant AJ Auxerre et Olympique de Marseille.",
                    'genre': 'Football',
                    'isLive': True,
                },
                {
                    'title': 'Le Club',
                    'startDate': 1795957200000,
                    'endDate': 1795960800000,
                    'longSynopsis': 'Debrief studio',
                    'genre': 'Magazine sportif',
                    'isLive': False,
                },
            ],
            '3501': [
                {
                    'title': 'Football : Premier League',
                    'startDate': 1795920000000,
                    'endDate': 1795927200000,
                    'longSynopsis': 'Diffusion Premier League',
                    'genre': 'Football',
                    'isLive': False,
                },
            ],
            '2': [
                {
                    'title': 'Drame',
                    'startDate': 1795920000000,
                    'endDate': 1795927200000,
                    'longSynopsis': 'Un choix entre la vie et l amour.',
                    'genre': 'Téléfilm dramatique',
                    'isLive': False,
                },
            ],
        }
        root = build_guide(channels, [segment]).getroot()
        by_channel = {}
        for prog in root.findall('programme'):
            by_channel.setdefault(prog.attrib['channel'], []).append(prog)

        ligue1_live, ligue1_mag = by_channel['Ligue1Plus1.fr']
        self.assertIsNotNone(ligue1_live.find('live'))
        self.assertIsNone(ligue1_live.find('previously-shown'))
        self.assertEqual(ligue1_live.findtext('sub-title'), 'AJ Auxerre / Olympique de Marseille')

        self.assertIsNone(ligue1_mag.find('live'))
        self.assertIsNone(ligue1_mag.find('previously-shown'))

        pl_replay = by_channel['CanalPlusFoot.fr'][0]
        self.assertIsNone(pl_replay.find('live'))
        self.assertIsNotNone(pl_replay.find('previously-shown'))

        non_sport = by_channel['13emeRue.fr'][0]
        self.assertIsNone(non_sport.find('sub-title'))
        self.assertIsNone(non_sport.find('previously-shown'))
