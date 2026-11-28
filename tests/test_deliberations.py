# Copyright (c) 2026 Michael Trejo
# SPDX-License-Identifier: MIT
"""Durable archive tests without inference or Flask dependencies."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
import importlib.util
spec = importlib.util.spec_from_file_location("deliberations", Path(__file__).resolve().parents[1] / "system/web/deliberations.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
DeliberationArchive = module.DeliberationArchive

class ArchiveTests(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory();self.addCleanup(folder.cleanup)
        self.path=Path(folder.name)/'archive.sqlite3';self.archive=DeliberationArchive(self.path)
        self.collab=NS(id='alpha',problem='Explore collective reasoning.',created_at='2026-11-27T12:00:00',status=NS(value='running'),agents=[NS(id='a',name='gemma4:e4b-mlx',config=NS(role='Lead')),NS(id='b',name='llama3.2:3b',config=NS(role='Analyst'))],team_lead_id='a',thoughts=[],completion_reason='',round_count=0,total_turns=0)
    def test_persists_full_contributions_and_human_guidance(self):
        self.archive.save(self.collab)
        long='Reasoning in context — ' * 1500
        self.collab.thoughts=[NS(agent_id='a',agent_name='Lead',content=long,timestamp='now',turn_number=1),NS(agent_id='human',agent_name='Human',content='Verify the result.',timestamp='later',turn_number=2)]
        self.archive.save(self.collab)
        restored=DeliberationArchive(self.path).get('alpha')
        self.assertEqual(restored['turns'][0]['content'],long)
        self.assertEqual(restored['turns'][0]['speaker'],'gemma4:e4b-mlx')
        self.assertTrue(restored['turns'][1]['human'])
        self.assertEqual(len(self.archive.list()),1)
    def test_terminal_state_survives_restart(self):
        self.archive.save(self.collab)
        self.collab.status=NS(value='completed');self.collab.completion_reason='Synthesis completed';self.collab.total_turns=5
        self.archive.save(self.collab)
        row=DeliberationArchive(self.path).get('alpha')
        self.assertEqual(row['status'],'completed');self.assertEqual(row['total_turns'],5)
        self.assertEqual(row['reason'],'Synthesis completed')
        self.assertEqual(self.archive.list()[0]['status'],'completed')
    def test_sessions_independent_and_query_parameterized(self):
        self.archive.save(self.collab)
        self.collab.id='beta';self.collab.problem='Another objective';self.archive.save(self.collab)
        self.assertEqual(len(self.archive.list()),2)
        self.assertEqual(self.archive.get('alpha')['objective'],'Explore collective reasoning.')
        self.assertIsNone(self.archive.get("' OR 1=1 --"))
    def test_stop_preserves_prior_turns(self):
        self.collab.thoughts=[NS(agent_id='b',agent_name='Analyst',content='A concrete finding.',timestamp='now',turn_number=1)]
        self.archive.save(self.collab);self.collab.status=NS(value='stopped');self.archive.save(self.collab)
        self.assertEqual(self.archive.get('alpha')['turns'][0]['content'],'A concrete finding.')
        self.assertEqual(self.archive.get('alpha')['status'],'stopped')

    def test_delete_one_and_prevent_resurrection(self):
        self.archive.save(self.collab)
        self.collab.id='beta';self.archive.save(self.collab)
        self.assertEqual(self.archive.delete('alpha'), ['alpha'])
        self.assertIsNone(self.archive.get('alpha'))
        self.assertIsNotNone(self.archive.get('beta'))
        self.collab.id='alpha';DeliberationArchive(self.path).save(self.collab)
        self.assertIsNone(self.archive.get('alpha'))
        self.assertEqual(self.archive.delete('alpha'), [])

    def test_delete_all_preserves_active_and_allows_new_sessions(self):
        self.archive.save(self.collab)
        self.collab.id='live';self.archive.save(self.collab)
        self.collab.id='interrupted';self.archive.save(self.collab)
        self.assertEqual(self.archive.delete('live', 'live'), [])
        self.assertEqual(set(self.archive.delete(protected_id='live')), {'alpha','interrupted'})
        self.assertEqual([r['id'] for r in self.archive.list()], ['live'])
        self.collab.id='new';self.archive.save(self.collab)
        self.assertEqual(set(self.archive.delete()), {'live','new'})
        self.assertEqual(self.archive.list(), [])

if __name__=='__main__':unittest.main()
