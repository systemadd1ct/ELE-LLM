# Copyright (c) 2026 Michael Trejo
# SPDX-License-Identifier: MIT
"""Offline regression tests using a fake Chroma API; no models or network needed."""
import sys, types, tempfile, unittest, threading, time
from pathlib import Path
from unittest.mock import Mock
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
if 'chromadb' not in sys.modules:
    chroma = types.ModuleType('chromadb')
    chroma.EmbeddingFunction = object
    sys.modules['chromadb'] = chroma
from system.assistant.assistant_manager import AssistantMemoryManager, AssistantSettings
from system.assistant.fast_memory import BackgroundMemoryWriter

class Collection:
    def __init__(self): self.rows = {}; self.queries = []
    def count(self): return len(self.rows)
    def upsert(self, ids, documents, metadatas, embeddings=None):
        for i,d,m in zip(ids,documents,metadatas): self.rows[i] = (d,m)
    def get(self, where=None, ids=None, include=None):
        selected = [(i,d,m) for i,(d,m) in self.rows.items() if (ids is None or i in ids) and (not where or all(m.get(k)==v for k,v in where.items()))]
        return {'ids':[i for i,d,m in selected], 'documents':[d for i,d,m in selected], 'metadatas':[m for i,d,m in selected]}
    def query(self, query_embeddings, n_results, include):
        self.queries.append(query_embeddings)
        r=self.get(); return {k:[v[:n_results]] for k,v in r.items()} | {'distances':[[0.1]*min(n_results,self.count())]}
    def delete(self, ids):
        for i in ids: self.rows.pop(i,None)

class FastAssistantTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        m=self.mem=AssistantMemoryManager.__new__(AssistantMemoryManager)
        m._lock=threading.RLock(); m._outbox_path=str(Path(self.tmp.name)/'queue.sqlite3'); m.settings=AssistantSettings()
        m.conversations_collection=Collection(); m.facts_collection=Collection(); m.sessions_collection=Collection(); m.summaries_collection=Collection(); m.jobs_collection=Collection()
        m.embedding_fn=Mock(return_value=[[0.2,0.3],[0.3,0.4]]); m.embedding_fn.query_vector.return_value=[0.2,0.3]
        m._facts_cache={'f':{'id':'f','fact':'Project Orion uses Python'}}
        with m._outbox() as db:
            db.execute('CREATE TABLE turns (id TEXT PRIMARY KEY,cid TEXT,user TEXT,answer TEXT,model TEXT,extraction_model TEXT,stamp TEXT,indexed INTEGER DEFAULT 0,learned INTEGER DEFAULT 0)')
    def test_fast_lookup_no_model(self):
        self.assertEqual(self.mem.fast_search('Explain Python')['results']['facts'][0]['id'],'f')
        self.mem.embedding_fn.assert_not_called(); self.mem.embedding_fn.query_vector.assert_not_called()
    def test_semantic_one_vector(self):
        m=self.mem
        for c in (m.facts_collection,m.conversations_collection): c.upsert(['id'],['test'],[{}])
        self.assertTrue(m.search_memory('recall')['success'])
        m.embedding_fn.query_vector.assert_called_once_with('recall')
        self.assertEqual(m.facts_collection.queries,m.conversations_collection.queries)
    def test_durable_turn_visible_then_indexed_once(self):
        m=self.mem; m.queue_turn('hello','hi','small','chat')
        self.assertEqual(len(m.recent_conversation(conversation_id='chat')),2)
        self.assertEqual(m.list_conversations()[0]['title'],'hello')
        m.embedding_fn.assert_not_called()
        turn=m.pending_turn(); m.index_turn(turn); m.index_turn(turn)
        self.assertIsNone(m.pending_turn())
        self.assertEqual([x['content'] for x in m.recent_conversation(conversation_id='chat')],['[user]: hello','[assistant]: hi'])
        self.assertEqual(m.conversations_collection.count(),2)
    def test_delete_pending(self):
        m=self.mem; m.queue_turn('secret','reply','small','chat'); turn=m.pending_turn(); m.delete_conversation('chat'); m.index_turn(turn)
        self.assertEqual(m.recent_conversation(conversation_id='chat'),[])
    def test_foreground_defers_worker(self):
        worker=BackgroundMemoryWriter(lambda:None,Mock()); self.addCleanup(worker.close)
        worker.last_activity=time.monotonic()-100
        self.assertTrue(worker.idle())
        with worker.foreground(): self.assertFalse(worker.idle())
        self.assertFalse(worker.idle())

if __name__=='__main__': unittest.main()
