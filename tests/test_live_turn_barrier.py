# Copyright (c) 2026 Michael Trejo
# SPDX-License-Identifier: MIT
"""Exercise the real web turn gate without starting Flask or downloading models."""
import ast
import threading
from pathlib import Path
from unittest.mock import Mock, patch
import test_collaboration_guardrails as fixtures
from system.orchestration.generator import ThoughtGenerator
from system.orchestration.collaboration import CollaborationStatus
PASSAGE = fixtures.PASSAGE
from system.orchestration.guardrails import safe_prefix, report_opening
from system.agents.agent import AgentStatus
from types import SimpleNamespace
import unittest

class LiveTurnTests(unittest.TestCase):
    def setUp(self):
        f=fixtures.CollaborationTests();f.setUp();self.f=f
        self.c=f.c;self.c.pace_by_playback=True;self.c.owner_sid='browser'
        source=Path('system/web/app.py').read_text();tree=ast.parse(source)
        cls=next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name=='ELEWebApp')
        methods=[n for n in cls.body if isinstance(n,ast.FunctionDef) and n.name in ('await_turn_presentation','finish_presented_turn','start_next_turn','register_socketio_events')]
        node=ast.Module(body=[ast.ClassDef(name='Gate',bases=[],keywords=[],body=methods,decorator_list=[])],type_ignores=[])
        self.request=SimpleNamespace(sid='browser')
        ns={'threading':threading,'CollaborationStatus':CollaborationStatus,'AgentStatus':AgentStatus,'ThoughtGenerator':ThoughtGenerator,'request':self.request};exec(compile(ast.fix_missing_locations(node),'app.py','exec'),ns)
        self.web=ns['Gate']();self.web.engine=f.engine;self.web.orchestrator=f.o;self.web.socketio=f.socket;self.web.start_next_turn=Mock()
    def tearDown(self):
        if self.c.playback_timer:self.c.playback_timer.cancel()
    def test_generation_waits_for_audio_and_ack_only_once(self):
        g=ThoughtGenerator(self.f.engine,self.f.o,self.f.socket,self.web)
        with patch.object(g,'_generate',return_value=(PASSAGE,None)):
            g.generate_thought_for_agent(self.f.a,self.c,'session:1')
        self.assertEqual(self.c.pending_playback,'session:1');self.assertEqual(self.c.total_turns,0)
        self.assertEqual(self.c.current_turn_index,0);self.web.start_next_turn.assert_not_called()
        self.assertFalse(self.web.finish_presented_turn(self.c,'session:2'))
        self.assertTrue(self.web.finish_presented_turn(self.c,'session:1'))
        self.assertFalse(self.web.finish_presented_turn(self.c,'session:1'))
        self.assertEqual(self.c.current_turn_index,1);self.web.start_next_turn.assert_called_once()
        prompt,system=g._prompt(self.c,self.f.b)
        self.assertIn(PASSAGE,prompt);self.assertIn('Respond to the preceding speaker',system);self.assertIn('No speaker labels, headings, bullet points',system)
    def test_cancelled_does_not_advance(self):
        self.web.await_turn_presentation(self.c,'session:1');self.c.cancelled.set()
        self.assertFalse(self.web.finish_presented_turn(self.c,'session:1'));self.web.start_next_turn.assert_not_called()
    def test_final_turn_waits_for_narration(self):
        self.c.phase='synthesis';self.web.await_turn_presentation(self.c,'session:9')
        self.assertEqual(self.c.status,CollaborationStatus.RUNNING)
        self.assertTrue(self.web.finish_presented_turn(self.c,'session:9'))
        self.assertEqual(self.c.status,CollaborationStatus.COMPLETED);self.web.start_next_turn.assert_not_called()
    def test_opening_self_label_not_a_fake_turn(self):
        self.assertEqual(safe_prefix('\n**llama3.2**: I disagree.',['llama3.2','gemma4'],own_names=['llama3.2']),('I disagree.',None))
        self.assertEqual(safe_prefix('**gemma4**: Fake.',['llama3.2','gemma4'],own_names=['llama3.2'])[1],'Simulated speaker boundary')
    def test_empty_speaker_guard_retries_once(self):
        g=ThoughtGenerator(self.f.engine,self.f.o,self.f.socket,self.web)
        with patch.object(g,'_generate',side_effect=[('', 'Simulated speaker boundary'),('I disagree with that assumption.',None)]) as gen:
            g.generate_thought_for_agent(self.f.a,self.c,'session:1')
        self.assertEqual(gen.call_count,2);self.assertEqual(self.c.thoughts[-1].content,'I disagree with that assumption.')

    def test_human_guidance_is_visible_on_next_turn(self):
        g=ThoughtGenerator(self.f.engine,self.f.o,self.f.socket,self.web)
        self.web.await_turn_presentation(self.c,'session:1')
        self.f.o.process_thought(None,'Focus on practical risks.',1,is_human=True)
        self.web.start_next_turn.assert_not_called()
        self.assertTrue(self.web.finish_presented_turn(self.c,'session:1'))
        prompt,_=g._prompt(self.c,self.f.b)
        self.assertIn('Focus on practical risks.',prompt)
    def test_indexing_error_does_not_erase_context(self):
        self.f.o.memory.store_thought.side_effect=RuntimeError('Index unavailable')
        self.f.o.process_thought(self.f.a,'Concrete proposal.',1)
        self.assertIn('Concrete proposal.',self.f.o.get_progressive_context(self.f.b))
    def test_missing_ack_stops_instead_of_starting_next(self):
        with patch('threading.Timer') as timer:
            self.web.await_turn_presentation(self.c,'session:1')
            callback=timer.call_args.args[1]
            callback()
        self.assertTrue(self.c.cancelled.is_set())
        self.assertEqual(self.c.status,CollaborationStatus.STOPPED)
        self.assertFalse(self.web.finish_presented_turn(self.c,'session:1'))
        self.web.start_next_turn.assert_not_called()
    def test_full_discussion_and_final_synthesis_are_paced(self):
        g=ThoughtGenerator(self.f.engine,self.f.o,self.f.socket,self.web)
        for agent, ident, text in [(self.f.a,'session:1','A useful answer.'),(self.f.b,'session:2','I disagree on one point.'),(self.f.b,'session:3','Here is the final conclusion.')]:
            before=self.web.start_next_turn.call_count
            with patch.object(g,'_generate',return_value=(text,None)):
                g.generate_thought_for_agent(agent,self.c,ident)
            self.assertEqual(self.web.start_next_turn.call_count,before)
            self.assertEqual(self.c.pending_playback,ident)
            self.assertTrue(self.web.finish_presented_turn(self.c,ident))
        self.assertEqual(self.c.status,CollaborationStatus.COMPLETED)
        self.assertEqual(self.web.start_next_turn.call_count,2)
        self.assertEqual([t.content for t in self.c.thoughts],['A useful answer.','I disagree on one point.','Here is the final conclusion.'])

    def test_report_opening_is_detected_before_audio(self):
        self.assertTrue(report_opening('**Analysis of Objective: Have we lost control?**'))
        self.assertTrue(report_opening('1. First, I will define the problem.'))
        self.assertFalse(report_opening('I disagree with that definition of control.'))
        g=ThoughtGenerator(self.f.engine,self.f.o,self.f.socket,self.web)
        client=Mock();client.generate.side_effect=[iter([{'response':'**Analysis of Objective: A long outline.'}]),iter([{'response':'I think the evidence points to a more nuanced conclusion.'}])]
        with patch('system.orchestration.generator.ollama.Client',create=True,return_value=client):
            g.generate_thought_for_agent(self.f.a,self.c,'session:1')
        self.assertEqual(client.generate.call_count,2)
        self.assertEqual(self.c.thoughts[-1].content,'I think the evidence points to a more nuanced conclusion.')
        chunks=[c.args[1].get('chunk','') for c in self.f.socket.emit.call_args_list if c.args[0]=='thought_chunk']
        self.assertNotIn('Analysis of Objective',''.join(chunks))
    def test_control_marker_not_spoken(self):
        g=ThoughtGenerator(self.f.engine,self.f.o,self.f.socket,self.web)
        client=Mock();client.generate.return_value=iter([{'response':'We have enough evidence. [CONSENSUS_REACHED]'}])
        with patch('system.orchestration.generator.ollama.Client',create=True,return_value=client):
            content,reason=g._generate(self.c,self.f.b,'session:1')
        self.assertIn('[CONSENSUS_REACHED]',content)
        chunks=[c.args[1].get('chunk','') for c in self.f.socket.emit.call_args_list if c.args[0]=='thought_chunk']
        self.assertEqual(''.join(chunks).strip(),'We have enough evidence.')
    def test_real_start_next_turn_cannot_bypass_playback(self):
        self.f.engine.get_current_agent=lambda: self.f.a if self.c.current_turn_index==0 else self.f.b
        self.web.await_turn_presentation(self.c,'session:1')
        with patch('threading.Thread') as thread:
            type(self.web).start_next_turn(self.web)
            thread.assert_not_called()
            del self.web.start_next_turn
            self.assertTrue(self.web.finish_presented_turn(self.c,'session:1'))
            thread.assert_called_once()
        events=[c.args[1] for c in self.f.socket.emit.call_args_list if c.args[0]=='turn_change']
        self.assertEqual(len(events),1)
        self.assertEqual(events[0]['agent_id'],self.f.b.id)
        self.assertEqual(events[0]['message_id'],'session:2')
    def test_socket_owner_and_conclude_while_speaking(self):
        handlers={}
        def register(event):
            def decorator(fn): handlers[event]=fn; return fn
            return decorator
        self.web.socketio.on.side_effect=register
        self.web.register_socketio_events()
        self.web.await_turn_presentation(self.c,'session:1')
        self.request.sid='other-browser'
        handlers['collaboration_turn_presented']({'collaboration_id':self.c.id,'message_id':'session:1'})
        self.assertEqual(self.c.pending_playback,'session:1')
        self.request.sid='browser'
        handlers['conclude_collaboration']({'collaboration_id':self.c.id})
        self.assertTrue(self.c.conclude_requested)
        self.assertEqual(self.c.phase,'discussion')
        self.web.start_next_turn.assert_not_called()
        handlers['collaboration_turn_presented']({'collaboration_id':self.c.id,'message_id':'session:1'})
        self.assertEqual(self.c.phase,'synthesis')
        self.web.start_next_turn.assert_called_once()
