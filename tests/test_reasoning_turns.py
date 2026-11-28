# Copyright (c) 2026 Michael Trejo
# SPDX-License-Identifier: MIT
"""Offline regressions using Ollama-shaped packets and the actual turn barrier."""
import unittest
from unittest.mock import Mock, patch
import test_collaboration_guardrails as fixtures
import test_live_turn_barrier as gate_fixtures
from system.orchestration.generator import ThoughtGenerator
from system.core.engine import EventLogicEngine
from system.agents.agent import Agent, AgentConfig


class ReasoningTurnTests(unittest.TestCase):
    def setUp(self):
        gate = gate_fixtures.LiveTurnTests()
        gate.setUp()
        self.addCleanup(gate.tearDown)
        self.f, self.c, self.web = gate.f, gate.c, gate.web
        self.g = ThoughtGenerator(self.f.engine, self.f.o, self.f.socket, self.web)
        self.client = Mock()
        patcher = patch('system.orchestration.generator.ollama.Client', create=True, return_value=self.client)
        self.factory = patcher.start()
        self.addCleanup(patcher.stop)

    def packets(self, *attempts):
        self.client.generate.side_effect = [iter(a) for a in attempts]

    def events(self):
        return [x.args[1] for x in self.f.socket.emit.call_args_list if x.args[0] == 'thought_chunk']

    def finish(self, model=None):
        self.g.generate_thought_for_agent(model or self.f.a, self.c, 'session:1')
        return [e for e in self.events() if e.get('done')][-1]

    def test_reasoning_heavy_model_speaks_only_final_answer(self):
        self.f.a.config.max_tokens = 16384
        self.packets([{'thinking': 'private reasoning ' * 1000, 'response': ''},
                      {'response': 'I disagree with the premise.'},
                      {'done': True, 'done_reason': 'stop', 'eval_count': 3000}])
        final = self.finish()
        self.assertEqual(final['content'], 'I disagree with the premise.')
        self.assertEqual(final['reason'], '')
        self.assertTrue(any(e.get('reasoning') for e in self.events()))
        self.assertNotIn('private reasoning', str(self.events()))
        self.assertEqual(self.client.generate.call_args.kwargs['options']['num_predict'], 16384)
        self.assertEqual(self.c.pending_playback, 'session:1')
        self.web.start_next_turn.assert_not_called()
        self.assertTrue(self.web.finish_presented_turn(self.c, 'session:1'))
        self.web.start_next_turn.assert_called_once()

    def test_budget_exhaustion_retries_once_then_speaks(self):
        self.packets([{'thinking': 'private', 'response': ''}, {'done': True, 'done_reason': 'length', 'eval_count': 16384}],
                     [{'thinking': 'more private'}, {'response': 'My view is different.'}, {'done': True, 'done_reason': 'stop'}])
        final = self.finish()
        self.assertEqual(final['content'], 'My view is different.')
        self.assertEqual(self.client.generate.call_count, 2)
        self.assertTrue(any(e.get('retrying') for e in self.events()))
        self.assertEqual(len([e for e in self.events() if e.get('done')]), 1)
        self.web.start_next_turn.assert_not_called()

    def test_persistent_reasoning_only_has_specific_diagnostic(self):
        packets = [{'thinking': 'private'}, {'done': True, 'done_reason': 'length', 'eval_count': 123}]
        self.packets(packets, packets)
        final = self.finish()
        self.assertEqual(final['content'], '')
        self.assertIn('Reasoning exhausted', final['reason'])
        self.assertIn('123 tokens', final['reason'])
        self.assertIn('one retry attempted', final['reason'])
        self.assertEqual(self.client.generate.call_count, 2)
        self.assertFalse(any(e.get('chunk') for e in self.events()))

    def test_empty_stream_has_specific_diagnostic(self):
        self.packets([], [])
        final = self.finish()
        self.assertIn('empty response stream', final['reason'])
        self.assertEqual(self.client.generate.call_count, 2)

    def test_reasoning_only_stop_not_mislabeled_budget_exhaustion(self):
        self.packets([{'thinking': 'private'}, {'done_reason': 'stop', 'done': True}],
                     [{'thinking': 'private'}, {'done_reason': 'stop', 'done': True}])
        self.assertIn('reasoning but no spoken answer', self.finish()['reason'])

    def test_partial_answer_at_budget_limit_is_not_retried(self):
        self.packets([{'response': 'A useful partial answer.'}, {'done': True, 'done_reason': 'length'}])
        final = self.finish()
        self.assertEqual(final['content'], 'A useful partial answer.')
        self.assertIn('partial answer retained', final['reason'])
        self.assertEqual(self.client.generate.call_count, 1)

    def test_synthesis_uses_same_configured_budget(self):
        self.c.phase = 'synthesis'
        self.f.b.config.max_tokens = 24576
        self.packets([{'thinking': 'private'}, {'response': 'My final conclusion.'}, {'done': True, 'done_reason': 'stop'}])
        final = self.finish(self.f.b)
        self.assertTrue(final['final'])
        self.assertEqual(self.client.generate.call_args.kwargs['options']['num_predict'], 24576)
        self.assertEqual(self.c.pending_playback, 'session:1')

    def test_network_timeout_reports_configured_value_without_retry(self):
        self.c.inactivity_timeout = 90
        self.client.generate.side_effect = TimeoutError('timed out')
        final = self.finish()
        self.assertIn('90 seconds of inactivity', final['reason'])
        self.factory.assert_called_once_with(timeout=90.0)
        self.assertEqual(self.client.generate.call_count, 1)

    def test_cancel_during_reasoning_closes_stream(self):
        closed = []
        def stream():
            try:
                yield {'thinking': 'private'}
                self.c.cancelled.set()
                yield {'thinking': 'must not continue'}
            finally:
                closed.append(True)
        self.client.generate.return_value = stream()
        self.assertEqual(self.g._generate(self.c, self.f.a, 'session:1'), ('', 'Cancelled'))
        self.assertEqual(closed, [True])
        self.assertFalse(any(e.get('chunk') for e in self.events()))

    def test_three_models_get_distinct_spoken_turns_after_reasoning(self):
        # Match the reported combination. Use real generation processing and
        # turn advancement, but substitute recorded-shaped inference packets.
        self.f.b.name = 'llama3.2:3b'
        third = Agent('c', 'gemma4:e4b-mlx', AgentConfig(role='gemma4:e4b-mlx', max_tokens=16384))
        self.c.agents.append(third)
        self.c.turn_order = ['a', 'b', 'c']
        self.c.team_lead_id = 'c'
        self.c.team_lead_name = third.name
        self.packets([{'thinking':'first reasoning' * 500}, {'response':'First concrete contribution.'}, {'done_reason':'stop'}],
                     [{'response':'I would challenge that first point.'}, {'done_reason':'stop'}],
                     [{'thinking':'lead reasoning' * 500}, {'response':'We can reconcile both views.'}, {'done_reason':'stop'}])
        for i, agent in enumerate(self.c.agents):
            ident = f'session:{i+1}'
            self.g.generate_thought_for_agent(agent, self.c, ident)
            self.assertEqual(self.c.pending_playback, ident)
            self.assertEqual(self.web.start_next_turn.call_count, i)
            self.assertTrue(self.web.finish_presented_turn(self.c, ident))
        finals = [e for e in self.events() if e.get('done')]
        self.assertEqual([e['model'] for e in finals], ['gemma4:e2b-mlx','llama3.2:3b','gemma4:e4b-mlx'])
        self.assertTrue(all(e['content'] and not e['reason'] for e in finals))
        prompts = [call.kwargs['prompt'] for call in self.client.generate.call_args_list]
        self.assertIn('First concrete contribution.', prompts[1])
        self.assertIn('I would challenge that first point.', prompts[2])

    def test_engine_applies_budget_and_timeout_to_local_agents(self):
        engine = EventLogicEngine.__new__(EventLogicEngine)
        engine.active_collaboration = None
        engine.max_agents = 10
        engine.max_rounds = 20
        engine._loaded_models = set()
        engine.config_manager = Mock()
        engine.config_manager.get_collaborative_team_prompt.return_value = ''
        engine.is_cloud_model = lambda model: False
        collab = engine.create_collaboration_from_checkboxes('Discuss', ['gemma4:e2b-mlx', 'llama3.2:3b', 'gemma4:e4b-mlx'],
            generation_budget=32768, inactivity_timeout=450, turn_timeout=1800)
        self.assertEqual([a.config.max_tokens for a in collab.agents], [32768]*3)
        self.assertEqual(collab.inactivity_timeout, 450)
        self.assertEqual(collab.turn_timeout, 1800)

if __name__ == '__main__':
    unittest.main()
