# Copyright (c) 2026 Michael Trejo
# SPDX-License-Identifier: MIT
"""Offline regressions for collaboration state and bounded local streams."""
import sys
import types
import threading
import unittest
from unittest.mock import Mock, patch
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
try:
    import chromadb
except ImportError:
    sys.modules['chromadb'] = types.ModuleType('chromadb')
    sys.modules['chromadb'].EmbeddingFunction = object
try:
    import ollama
except ImportError:
    sys.modules['ollama'] = types.ModuleType('ollama')
from system.orchestration.guardrails import safe_prefix, similar_contribution
from system.orchestration.collaboration import Collaboration, CollaborationStatus, TurnOrchestrator
from system.orchestration.generator import ThoughtGenerator
from system.agents.agent import Agent, AgentConfig

PASSAGE = 'Choose a specific hardware platform and validate performance using a reproducible benchmark before committing to a production deployment that exceeds the available memory budget.'

class CollaborationTests(unittest.TestCase):
    def setUp(self):
        self.a=Agent('a','gemma4:e2b-mlx',AgentConfig(role='gemma4:e2b-mlx',max_tokens=128000))
        self.b=Agent('b','llama3.2',AgentConfig(role='llama3.2'))
        self.c=Collaboration('session','Design a solution',[self.a,self.b],['a','b'],'b','llama3.2',status=CollaborationStatus.RUNNING,discussion_rounds=1)
        self.engine=types.SimpleNamespace(active_collaboration=self.c,generation_stop_flag=False,collaboration_lock=threading.RLock(),is_generating=True,is_cloud_model=lambda _:False,check_completion_markers=lambda *_:False)
        self.socket=Mock()
        self.o=TurnOrchestrator.__new__(TurnOrchestrator);self.o.engine=self.engine;self.o.socketio=self.socket;self.o.memory=Mock();self.o.idea_manager=Mock()
    def test_repeated_passage_and_spoofed_speaker(self):
        self.assertEqual(safe_prefix(PASSAGE+'\n\n'+PASSAGE,['gemma4'])[1],'Repeated passage detected')
        raw=PASSAGE+'\n\n**gemma4**: I agree and will repeat the discussion.'
        accepted,reason=safe_prefix(raw,['gemma4'])
        self.assertEqual(accepted.strip(),PASSAGE);self.assertEqual(reason,'Simulated speaker boundary')
        self.assertEqual(safe_prefix('Gemma4 is useful for a constrained workload.',['gemma4'])[1],None)
    def test_duplicate_comparison(self):
        self.assertTrue(similar_contribution(PASSAGE+' '+PASSAGE,PASSAGE+' '+PASSAGE+' One addition.'))
        self.assertFalse(similar_contribution(PASSAGE,'Use an ARM board and a USB microphone.'))
    def test_round_limit_forces_one_synthesis(self):
        self.assertTrue(self.o.advance_turn());self.assertEqual(self.c.current_turn_index,1)
        self.assertTrue(self.o.advance_turn());self.assertEqual(self.c.phase,'synthesis')
        self.assertFalse(self.o.advance_turn());self.assertEqual(self.c.status,CollaborationStatus.COMPLETED)
    def test_hil_advances_before_pausing(self):
        self.c.hil_mode=True
        self.assertFalse(self.o.advance_turn());self.assertEqual(self.c.current_turn_index,1)
        self.assertTrue(self.o.resume_after_human());self.assertEqual(self.c.current_turn_index,1)
        self.assertFalse(self.o.advance_turn());self.assertEqual(self.c.round_count,1)
        self.assertTrue(self.o.resume_after_human());self.assertEqual(self.c.phase,'synthesis')
    def test_conclude(self):
        self.c.conclude_requested=True
        self.assertTrue(self.o.advance_turn());self.assertEqual(self.c.phase,'synthesis')
    def test_local_generation_respects_configured_tokens_and_cancels(self):
        gen=ThoughtGenerator(self.engine,self.o,self.socket)
        closed=[]
        def stream():
            try:
                yield {'response':PASSAGE}
                self.c.cancelled.set()
                yield {'response':'Must never appear'}
            finally:closed.append(True)
        client=Mock();client.generate.return_value=stream()
        with patch('system.orchestration.generator.ollama.Client',create=True,return_value=client):
            text,reason=gen._generate(self.c,self.a,'session:1')
        self.assertEqual(text,'');self.assertEqual(reason,'Cancelled');self.assertTrue(closed)
        self.assertEqual(client.generate.call_args.kwargs['options']['num_predict'],128000)
    def test_authoritative_final_and_id(self):
        gen=ThoughtGenerator(self.engine,self.o,self.socket)
        client=Mock();client.generate.return_value=iter([{'response':PASSAGE},{'response':'\n**llama3.2**: fake speaker'}])
        with patch('system.orchestration.generator.ollama.Client',create=True,return_value=client):
            gen.generate_thought_for_agent(self.a,self.c,'session:1')
        done=[call.args[1] for call in self.socket.emit.call_args_list if call.args[0]=='thought_chunk' and call.args[1].get('done')]
        self.assertEqual(len(done),1);self.assertEqual(done[0]['agent_id'],'a');self.assertEqual(done[0]['message_id'],'session:1');self.assertEqual(done[0]['content'],PASSAGE)
        self.assertEqual(self.c.thoughts[0].content,PASSAGE)
    def test_stale_worker_ignored(self):
        gen=ThoughtGenerator(self.engine,self.o,self.socket)
        self.engine.active_collaboration=None
        gen.generate_thought_for_agent(self.a,self.c,'session:1')
        self.socket.emit.assert_not_called();self.assertEqual(self.c.thoughts,[])

if __name__=='__main__':unittest.main()
