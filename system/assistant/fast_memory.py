# Copyright (c) 2026 Michael Trejo
# SPDX-License-Identifier: MIT
"""Durable idle-time memory indexing and extraction; foreground chat has priority."""
import logging
import threading
import time
from contextlib import contextmanager
logger = logging.getLogger(__name__)

class BackgroundMemoryWriter:
    def __init__(self, memory_getter, extractor, capacity=128):
        self.memory_getter = memory_getter
        self.extractor = extractor
        self.wake = threading.Event()
        self.stop = threading.Event()
        self.state = threading.Lock()
        self.active = 0
        self.chat_started = False
        self.last_activity = time.monotonic()
        self.idle_seconds = 45
        self.worker = threading.Thread(target=self._run, name='ele-memory-extractor', daemon=True)
        self.worker.start()

    @contextmanager
    def foreground(self):
        with self.state:
            self.active += 1
            self.chat_started = True
        try:
            yield
        finally:
            with self.state:
                self.active -= 1
                self.last_activity = time.monotonic()
            self.wake.set()

    def idle(self):
        with self.state:
            return not self.active and time.monotonic()-self.last_activity >= self.idle_seconds

    def submit(self, user_message, assistant_response, model, conversation_id='default', learn=True):
        memory = self.memory_getter()
        if memory is None:
            return False
        extraction_model = (memory.settings.extraction_model or model) if learn else ''
        memory.queue_turn(user_message, assistant_response, model, conversation_id, extraction_model)
        self.wake.set()
        return True

    def _extract(self, memory, user, answer, model, turn_id=None):
        result = self.extractor.extract_from_conversation(user_message=user, assistant_response=answer[:1200], existing_entities={}, model_name=model)
        for fact in result.get('facts', []):
            content = str(fact.get('fact', '')).strip()
            if content:
                saved = memory.remember_fact(content, entity=fact.get('entity', 'user'), attribute=fact.get('attribute', 'general'), confidence=fact.get('confidence', 0.7), _turn_id=turn_id)
                if not saved.get('success'):
                    raise RuntimeError(saved.get('error', 'Memory write failed'))

    def _run(self):
        while not self.stop.is_set():
            self.wake.wait(timeout=3)
            self.wake.clear()
            if not self.chat_started or not self.idle(): continue
            memory = self.memory_getter()
            if not memory: continue
            try:
                turn = memory.pending_turn()
                if turn and self.idle():
                    if not turn['indexed']:
                        memory.index_turn(turn)
                    elif not turn['learned'] and self.idle():
                        if memory.settings.learn_from_conversations:
                            self._extract(memory, turn['user'], turn['answer'], turn['extraction_model'] or turn['model'], turn['id'])
                        memory.mark_turn(turn['id'], 'learned')
                elif self.idle() and memory.settings.learn_from_conversations:
                    for jid, item, meta in memory.pending_extractions(limit=1):
                        if not self.idle(): break
                        try:
                            self._extract(memory, item['user'], item['assistant'], memory.settings.extraction_model or item['model'])
                            memory.finish_extraction(jid, meta)
                        except Exception as exc:
                            memory.finish_extraction(jid, meta, error=exc)
            except Exception:
                logger.exception('Idle memory work failed; durable turn retained')
                self.stop.wait(10)

    def close(self):
        self.stop.set()
        self.wake.set()
        self.worker.join(timeout=3)
