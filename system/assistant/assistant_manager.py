# Copyright (c) 2026 Michael Trejo
# SPDX-License-Identifier: MIT
"""Persistent ChromaDB memory for ELE's personal assistant."""
import json
import logging
import os
import uuid
import hashlib
import threading
import sqlite3
import re
from functools import lru_cache
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from typing import Any, Callable, Dict, Optional

import chromadb
import requests
from chromadb import EmbeddingFunction

logger = logging.getLogger(__name__)

@dataclass
class AssistantSettings:
    default_model: str = "qwen2.5:7b"
    temperature: float = 0.2
    max_tokens: int = 2048
    memory_enabled: bool = True
    context_window_size: int = 12
    personality: str = "Professional"
    learn_from_conversations: bool = True
    extraction_model: str = ""
    speech_enabled: bool = True
    wake_word_enabled: bool = False
    typing_delay: int = 20
    voice: str = "alba"
    think: bool = False
    memory_mode: str = "auto"

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, data):
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})

class OllamaEF(EmbeddingFunction):
    def __init__(self, model_name, base_url="http://localhost:11434"):
        self.model_name = model_name
        self.base_url = base_url.rstrip('/')

    def name(self):
        return "ele_ollama_" + self.model_name.replace(':', '_').replace('/', '_')

    def __call__(self, input):
        if not input:
            return []
        response = requests.post(f"{self.base_url}/api/embed", json={"model": self.model_name, "input": list(input)}, timeout=(2, 15))
        response.raise_for_status()
        embeddings = response.json().get("embeddings")
        if not embeddings or len(embeddings) != len(input) or any(not vector or not any(vector) for vector in embeddings):
            raise RuntimeError("Ollama returned missing or invalid embeddings; check that the embedding model is installed")
        return embeddings

    @lru_cache(maxsize=128)
    def query_vector(self, query):
        return self([query])[0]

    def embed_query(self, input):
        return self.__call__(input)

class AssistantMemoryManager:
    def __init__(self, persist_directory="./assistant_memory", embedding_model="nomic-embed-text-v2-moe:latest", generation_func: Optional[Callable] = None):
        self.persist_directory = os.path.abspath(persist_directory)
        os.makedirs(self.persist_directory, exist_ok=True)
        self.settings_file = os.path.join(self.persist_directory, "assistant_settings.json")
        self.settings = self._load_settings()
        self.embedding_model_name = embedding_model
        self.generation_func = generation_func
        self.embedding_fn = OllamaEF(embedding_model)
        self.client = chromadb.PersistentClient(path=self.persist_directory)
        self._lock = threading.RLock()
        self._init_collections()
        self._outbox_path = os.path.join(self.persist_directory, 'turn_outbox.sqlite3')
        with self._outbox() as db:
            db.execute('CREATE TABLE IF NOT EXISTS turns (id TEXT PRIMARY KEY, cid TEXT, user TEXT, answer TEXT, model TEXT, extraction_model TEXT, stamp TEXT, indexed INTEGER DEFAULT 0, learned INTEGER DEFAULT 0)')
            db.execute('CREATE INDEX IF NOT EXISTS turns_cid ON turns(cid, stamp)')
        self._facts_cache = {}
        self._load_all_to_cache()
        logger.info("Assistant ChromaDB persisted at %s", self.persist_directory)

    def _init_collections(self):
        self.conversations_collection = self.client.get_or_create_collection("assistant_conversations", embedding_function=self.embedding_fn)
        self.sessions_collection = self.client.get_or_create_collection("assistant_sessions")
        self.entities_collection = self.client.get_or_create_collection("assistant_entities", embedding_function=self.embedding_fn)
        self.facts_collection = self.client.get_or_create_collection("assistant_facts", embedding_function=self.embedding_fn)
        self.relationships_collection = self.client.get_or_create_collection("assistant_relationships", embedding_function=self.embedding_fn)
        self.jobs_collection = self.client.get_or_create_collection("assistant_memory_jobs", embedding_function=self.embedding_fn)
        self.summaries_collection = self.client.get_or_create_collection("assistant_summaries", embedding_function=self.embedding_fn)

    def _load_settings(self):
        try:
            with open(self.settings_file) as f:
                return AssistantSettings.from_dict(json.load(f))
        except (FileNotFoundError, ValueError, TypeError):
            return AssistantSettings()

    def get_settings(self):
        return self.settings.to_dict()

    def update_settings(self, **kwargs):
        for k, v in kwargs.items():
            if hasattr(self.settings, k):
                setattr(self.settings, k, v)
        with open(self.settings_file, "w") as f:
            json.dump(self.settings.to_dict(), f, indent=2)
        return self.settings

    def _load_all_to_cache(self):
        self._facts_cache.clear()
        result = self.facts_collection.get(include=["metadatas", "documents"])
        for fid, meta, doc in zip(result["ids"], result.get("metadatas") or [], result.get("documents") or []):
            self._facts_cache[fid] = {**(meta or {}), "fact": doc, "id": fid}

    def _generate_hyde_query(self, query):
        # Original user wording is more reliable for autobiographical questions.
        return query

    def _search_collection(self, collection, vector, limit, kind):
        count = collection.count()
        if not count:
            return []
        result = collection.query(query_embeddings=[vector], n_results=min(limit, count), include=["documents", "metadatas", "distances"])
        items = []
        for idx, doc in enumerate(result["documents"][0]):
            meta = (result.get("metadatas") or [[]])[0][idx] or {}
            if kind == "facts" and meta.get("superseded", False):
                continue
            distance = (result.get("distances") or [[]])[0][idx]
            items.append({"id": result["ids"][0][idx], "distance": distance, "metadata": meta, **({"fact": doc} if kind == "facts" else {"content": doc})})
        return items

    def search_memory(self, query: str, max_results=5):
        try:
            if not (self.facts_collection.count() or self.conversations_collection.count()):
                return {"success": True, "results": {"facts": [], "conversations": []}}
            vector = self.embedding_fn.query_vector(query)
            return {"success": True, "results": {
                "facts": self._search_collection(self.facts_collection, vector, max_results, "facts"),
                "conversations": self._search_collection(self.conversations_collection, vector, max_results, "conversations")}}
        except Exception as exc:
            logger.exception("ChromaDB memory search failed")
            return {"success": False, "error": str(exc), "results": {"facts": [], "conversations": []}}

    def _outbox(self):
        # Short SQLite transaction; never calls an embedding model.
        from contextlib import contextmanager
        @contextmanager
        def connection():
            db = sqlite3.connect(self._outbox_path, timeout=5)
            db.row_factory = sqlite3.Row
            try:
                with db:
                    yield db
            finally:
                db.close()
        return connection()

    def queue_turn(self, user, answer, model, cid, extraction_model=''):
        with self._outbox() as db:
            db.execute('INSERT INTO turns VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?)',
                       (uuid.uuid4().hex, cid, user, answer, model, extraction_model,
                        datetime.now(timezone.utc).isoformat(), int(not extraction_model)))

    def pending_turn(self):
        with self._outbox() as db:
            row = db.execute('SELECT * FROM turns WHERE indexed=0 OR learned=0 ORDER BY indexed, stamp LIMIT 1').fetchone()
            return dict(row) if row else None

    def turn_exists(self, turn_id):
        with self._outbox() as db:
            return db.execute('SELECT 1 FROM turns WHERE id=?', (turn_id,)).fetchone() is not None

    def mark_turn(self, turn_id, column):
        if column not in ('indexed', 'learned'):
            raise ValueError(column)
        with self._outbox() as db:
            db.execute(f'UPDATE turns SET {column}=1 WHERE id=?', (turn_id,))
            db.execute('DELETE FROM turns WHERE indexed=1 AND learned=1')

    def index_turn(self, turn):
        cid, stamp = turn['cid'], turn['stamp']
        docs = [f"[user]: {turn['user']}", f"[assistant]: {turn['answer']}"]
        vectors = self.embedding_fn(docs)
        with self._lock:
            with self._outbox() as db:
                if not db.execute('SELECT 1 FROM turns WHERE id=?', (turn['id'],)).fetchone():
                    return
            self.conversations_collection.upsert(ids=[turn['id']+'_u',turn['id']+'_a'], documents=docs,
                embeddings=vectors, metadatas=[{'role':role,'conversation_id':cid,'timestamp':stamp,'model':turn['model']} for role in ('user','assistant')])
            self.mark_turn(turn['id'], 'indexed')

    def fast_search(self, query, max_results=3):
        # No model call for ordinary chat; explicit recall can use semantic retrieval.
        words = set(re.findall(r"[\w']+", query.casefold())) - {'what','which','when','where','that','this','with','have','about','could','would','should','please','tell','your','from','there','their','some','does','were','will','just','know'}
        words = {w for w in words if len(w)>2}
        with self._lock:
            facts = list(self._facts_cache.values())
        scored = []
        for f in facts:
            if f.get('superseded'): continue
            overlap = len(words & set(re.findall(r"[\w']+", f['fact'].casefold())))
            if overlap: scored.append((overlap, f['id'], f))
        scored.sort(key=lambda x:(x[0],x[1]), reverse=True)
        return {'success': True, 'results': {'facts':[x[2] for x in scored[:max_results]], 'conversations':[]}}

    def remember_fact(self, fact: str, entity="user", attribute="general", _turn_id=None, **kwargs):
        """Persist deduplicated facts and supersede changed values for the same attribute."""
        fact = str(fact).strip()
        if not fact:
            return {"success": False, "error": "Empty fact"}
        entity, attribute = str(entity), str(attribute)
        normalized = ' '.join(fact.casefold().split())
        fingerprint = hashlib.sha256(f'{entity}|{attribute}|{normalized}'.encode()).hexdigest()
        fid = 'fact_' + fingerprint
        if fid in self._facts_cache:
            return {"success": True, "fact_id": fid, "duplicate": True}
        try:
            vector = self.embedding_fn([fact])[0]
        except Exception as exc:
            return {"success": False, "error": str(exc)}
        with self._lock:
            if _turn_id and not self.turn_exists(_turn_id):
                return {"success": True, "skipped": True}
            if fid in self._facts_cache:
                return {"success": True, "fact_id": fid, "duplicate": True}
            meta = {"entity": entity, "attribute": attribute, "superseded": False,
                    "timestamp": datetime.now(timezone.utc).isoformat()}
            for key, value in kwargs.items():
                if isinstance(value, (str, int, float, bool)) and value is not None:
                    meta[key] = value
            try:
                # A general attribute may contain many unrelated facts; only supersede
                # specific entity/attribute pairs, never the catch-all 'general'.
                if attribute != 'general':
                    for old_id, old in list(self._facts_cache.items()):
                        if old.get('entity') == entity and old.get('attribute') == attribute and not old.get('superseded'):
                            changed = {k: v for k, v in old.items() if k not in ('id', 'fact')}
                            changed['superseded'] = True
                            self.facts_collection.update(ids=[old_id], metadatas=[changed])
                            self._facts_cache[old_id]['superseded'] = True
                self.facts_collection.upsert(ids=[fid], documents=[fact], embeddings=[vector], metadatas=[meta])
                self._facts_cache[fid] = {**meta, "fact": fact, "id": fid}
                return {"success": True, "fact_id": fid}
            except Exception as exc:
                logger.exception('Could not persist fact')
                return {"success": False, "error": str(exc)}

    def enqueue_extraction(self, user_message, assistant_response, model, conversation_id='default'):
        """Durable work item: ChromaDB is the job queue and source of truth."""
        jid = 'job_' + uuid.uuid4().hex
        payload = json.dumps({'user': user_message, 'assistant': assistant_response[:1200],
                              'model': model, 'conversation_id': conversation_id})
        self.jobs_collection.add(ids=[jid], documents=[payload], metadatas=[
            {'status': 'pending', 'attempts': 0, 'created': datetime.now(timezone.utc).isoformat()}])
        return jid

    def pending_extractions(self, limit=20):
        rows = self.jobs_collection.get(where={"status": {"$in": ["pending", "processing"]}}, include=['documents', 'metadatas'])
        items = [(i, json.loads(d), m or {}) for i, d, m in zip(rows['ids'], rows.get('documents') or [], rows.get('metadatas') or [])
                 if (m or {}).get('status') in ('pending', 'processing') and int((m or {}).get('attempts', 0)) < 5]
        items.sort(key=lambda x: x[2].get('created', ''))
        return items[:limit]

    def finish_extraction(self, job_id, meta, error=None):
        meta = dict(meta)
        meta['attempts'] = int(meta.get('attempts', 0)) + 1
        meta['status'] = 'failed' if error and meta['attempts'] >= 5 else ('pending' if error else 'done')
        if error:
            meta['last_error'] = str(error)[:400]
        self.jobs_collection.update(ids=[job_id], metadatas=[meta])

    def list_conversations(self, limit=200, query='', include_archived=False):
        with self._lock:
            return self._list_conversations(limit, query, include_archived)

    def _list_conversations(self, limit=200, query='', include_archived=False):
        sessions = {}
        rows = self.sessions_collection.get(include=['metadatas'])
        for meta in rows.get('metadatas') or []:
            if meta:
                sessions[meta['conversation_id']] = dict(meta)
        messages = self.conversations_collection.get(include=['metadatas','documents'])
        for doc, meta in zip(messages.get('documents') or [], messages.get('metadatas') or []):
            if not meta: continue
            cid = meta.get('conversation_id', 'default')
            if cid not in sessions:
                sessions[cid] = {'conversation_id':cid, 'title':'New chat', 'archived':False, 'updated_at':''}
            entry = sessions[cid]
            entry['updated_at'] = max(entry.get('updated_at',''), meta.get('timestamp',''))
            if entry.get('title') == 'New chat' and meta.get('role') == 'user':
                entry['title'] = doc.removeprefix('[user]: ').strip()[:80] or 'New chat'
        with self._outbox() as db:
            pending = db.execute('SELECT * FROM turns WHERE indexed=0 ORDER BY stamp').fetchall()
        for t in pending:
            entry = sessions.setdefault(t['cid'], {'conversation_id':t['cid'],'title':'New chat','archived':False,'updated_at':''})
            entry['updated_at'] = max(entry.get('updated_at',''), t['stamp'])
            if entry.get('title') == 'New chat': entry['title'] = t['user'][:80] or 'New chat'
        result = [v for v in sessions.values() if (include_archived or not v.get('archived')) and (not query or query.lower() in v.get('title','').lower())]
        return sorted(result, key=lambda x:(bool(x.get('pinned')),x.get('updated_at','')), reverse=True)[:limit]

    def _session_id(self, conversation_id):
        return "session_" + hashlib.sha256(conversation_id.encode()).hexdigest()

    def create_conversation(self, conversation_id=None, title="New chat"):
        conversation_id = str(conversation_id or uuid.uuid4().hex)
        now = datetime.now(timezone.utc).isoformat()
        self.sessions_collection.upsert(ids=[self._session_id(conversation_id)], documents=[title], embeddings=[[1.0]+[0.0]*383], metadatas=[{"conversation_id": conversation_id, "title": title[:160], "created_at": now, "updated_at": now, "archived": False}])
        return {"conversation_id": conversation_id, "title": title[:160]}

    def update_conversation(self, conversation_id, title=None, archived=None, pinned=None, project=None):
        rows = self.sessions_collection.get(ids=[self._session_id(conversation_id)], include=['metadatas','documents'])
        if not rows['ids']:
            self.create_conversation(conversation_id)
            rows = self.sessions_collection.get(ids=[self._session_id(conversation_id)], include=['metadatas','documents'])
        meta = dict(rows['metadatas'][0])
        if title is not None:
            meta['title'] = str(title).strip()[:160] or 'New chat'
        if archived is not None:
            meta['archived'] = bool(archived)
        if pinned is not None:
            meta['pinned'] = bool(pinned)
        if project is not None:
            meta['project'] = str(project).strip()[:80]
        meta['updated_at'] = datetime.now(timezone.utc).isoformat()
        self.sessions_collection.upsert(ids=[self._session_id(conversation_id)], documents=[meta['title']], embeddings=[[1.0]+[0.0]*383], metadatas=[meta])
        return {'success': True, **meta}

    def save_summary(self, conversation_id, summary):
        self.summaries_collection.upsert(ids=['summary_' + hashlib.sha256(conversation_id.encode()).hexdigest()],
            documents=[summary], metadatas=[{'conversation_id': conversation_id,
            'timestamp': datetime.now(timezone.utc).isoformat()}])

    def get_summary(self, conversation_id):
        rows = self.summaries_collection.get(where={'conversation_id': conversation_id}, include=['documents'])
        return (rows.get('documents') or [''])[0]

    def store_message(self, role, content, model=None, conversation_id="default"):
        mid = "msg_" + uuid.uuid4().hex
        if not self.sessions_collection.get(ids=[self._session_id(str(conversation_id))])["ids"]:
            self.create_conversation(str(conversation_id))
        meta = {"role": str(role), "conversation_id": str(conversation_id), "timestamp": datetime.now(timezone.utc).isoformat()}
        if model:
            meta["model"] = str(model)
        try:
            self.conversations_collection.add(ids=[mid], documents=[f"[{role}]: {content}"], metadatas=[meta])
            return {"success": True, "message_id": mid}
        except Exception as exc:
            logger.exception("Could not persist message")
            return {"success": False, "error": str(exc)}

    def recent_conversation(self, limit=20, conversation_id="default"):
        if limit <= 0: return []
        # Read both stores under the same lock as the index commit.
        with self._lock:
            result = self.conversations_collection.get(where={"conversation_id": conversation_id}, include=["documents", "metadatas"])
            rows = list(zip(result.get("documents") or [], result.get("metadatas") or []))
            with self._outbox() as db:
                pending = db.execute('SELECT * FROM turns WHERE cid=? AND indexed=0 ORDER BY stamp', (conversation_id,)).fetchall()
            for t in pending:
                for role, key in [('user','user'),('assistant','answer')]:
                    rows.append((f'[{role}]: {t[key]}', {'role':role,'timestamp':t['stamp'],'conversation_id':conversation_id,'model':t['model']}))
        rows.sort(key=lambda row: ((row[1] or {}).get("timestamp", ""), (row[1] or {}).get('role') == 'assistant'))
        return [{"content": doc, "metadata": meta} for doc, meta in rows[-limit:]]

    def delete_fact(self, fact_id):
        """Delete a personal fact from persistent ChromaDB and invalidate cache."""
        with self._lock:
            found = self.facts_collection.get(ids=[fact_id])
            if not found['ids']:
                return {'success': False, 'error': 'Fact not found'}
            self.facts_collection.delete(ids=[fact_id])
            self._facts_cache.pop(fact_id, None)
            return {'success': True}

    def correct_fact(self, fact_id, replacement):
        """Preserve provenance while superseding an inaccurate fact."""
        old = self.facts_collection.get(ids=[fact_id], include=['metadatas'])
        if not old['ids']:
            return {'success': False, 'error': 'Fact not found'}
        meta = (old['metadatas'] or [{}])[0] or {}
        result = self.remember_fact(replacement, entity=meta.get('entity', 'user'),
                                    attribute=meta.get('attribute', 'general'),
                                    corrected_from=fact_id)
        if result.get('success'):
            old_meta = dict(meta)
            old_meta['superseded'] = True
            old_meta['superseded_by'] = result['fact_id']
            self.facts_collection.update(ids=[fact_id], metadatas=[old_meta])
            if fact_id in self._facts_cache:
                self._facts_cache[fact_id].update(old_meta)
        return result

    def delete_conversation(self, conversation_id):
        """Remove a session's messages and summary from ChromaDB."""
        with self._lock:
            with self._outbox() as db:
                db.execute('DELETE FROM turns WHERE cid=?', (conversation_id,))
            rows = self.conversations_collection.get(where={'conversation_id': conversation_id})
            if rows['ids']:
                self.conversations_collection.delete(ids=rows['ids'])
            summaries = self.summaries_collection.get(where={'conversation_id': conversation_id})
            if summaries['ids']:
                self.summaries_collection.delete(ids=summaries['ids'])
            session_id = self._session_id(conversation_id)
            if self.sessions_collection.get(ids=[session_id])['ids']:
                self.sessions_collection.delete(ids=[session_id])
            return {'success': True, 'deleted_messages': len(rows['ids'])}

    def memory_health(self):
        """Read-only diagnostic without invoking embedding generation."""
        with self._outbox() as db:
            pending = db.execute('SELECT COUNT(*) FROM turns').fetchone()[0]
        return {'pending_turns': pending, 'database_path': self.persist_directory,
                'collections': {name: collection.count() for name, collection in (
                    ('facts', self.facts_collection), ('conversations', self.conversations_collection),
                    ('jobs', self.jobs_collection), ('summaries', self.summaries_collection))},
                'embedding_model': self.embedding_model_name}

    def search_memory_hybrid(self, query, max_results=5):
        """Combine Chroma semantic matches with literal lexical matches; deduplicate IDs."""
        result = self.search_memory(query, max_results=max_results)
        if not result.get('success'):
            return result
        tokens = {token for token in query.casefold().split() if len(token) > 3}
        if not tokens:
            return result
        for kind, collection in (('facts', self.facts_collection), ('conversations', self.conversations_collection)):
            seen = {r['id'] for r in result['results'][kind]}
            rows = collection.get(include=['documents', 'metadatas'])
            scored = []
            for fid, doc, meta in zip(rows['ids'], rows.get('documents') or [], rows.get('metadatas') or []):
                if fid in seen or (kind == 'facts' and (meta or {}).get('superseded')):
                    continue
                words = set(str(doc).casefold().split())
                overlap = len(tokens & words)
                if overlap:
                    scored.append((overlap, fid, doc, meta or {}))
            scored.sort(reverse=True)
            for overlap, fid, doc, meta in scored[:max_results]:
                result['results'][kind].append({'id': fid, 'distance': None,
                    'metadata': meta, 'lexical_matches': overlap,
                    **({'fact': doc} if kind == 'facts' else {'content': doc})})
            result['results'][kind] = result['results'][kind][:max_results]
        return result

    def close(self):
        # Unindexed turns are durable in SQLite and resume next startup.
        pass

def initialize_assistant_memory(persist_directory, embedding_model, generation_func=None):
    return AssistantMemoryManager(persist_directory, embedding_model, generation_func)

def get_assistant_memory(manager):
    if not manager:
        return {"error": "Null"}
    return {"facts": list(manager._facts_cache.values()), "settings": manager.get_settings()}

# Compatibility methods used by the existing assistant HTTP API.
def _statistics(self):
    return {"facts": self.facts_collection.count(), "conversations": self.conversations_collection.count(), "entities": self.entities_collection.count(), "relationships": self.relationships_collection.count(), "pending_jobs": len(self.pending_extractions())}

def _all_facts(self, limit=100, category=None):
    data = self.facts_collection.get(include=["documents", "metadatas"])
    rows = [{"id": fid, "fact": doc, **(meta or {})} for fid, doc, meta in zip(data['ids'], data.get('documents') or [], data.get('metadatas') or []) if not (meta or {}).get('superseded', False)]
    if category:
        rows = [row for row in rows if row.get('category') == category or row.get('attribute') == category]
    return sorted(rows, key=lambda row: row.get('timestamp', ''), reverse=True)[:limit]

def _recent_context(self, n_messages=50):
    return self.recent_conversation(limit=n_messages)

def _clear_history(self):
    with self._lock:
        with self._outbox() as db:
            db.execute('DELETE FROM turns')
        for collection in (self.conversations_collection, self.jobs_collection):
            ids = collection.get()['ids']
            if ids: collection.delete(ids=ids)

def _clear_all(self):
    with self._lock:
        _clear_history(self)
        for collection in (self.facts_collection, self.entities_collection, self.relationships_collection):
            ids = collection.get()['ids']
            if ids: collection.delete(ids=ids)
        self._facts_cache.clear()

AssistantMemoryManager.get_statistics = _statistics
AssistantMemoryManager.get_user_facts = lambda self, category=None: _all_facts(self, category=category)
AssistantMemoryManager.get_all_facts = _all_facts
AssistantMemoryManager.get_recent_context = _recent_context
AssistantMemoryManager.clear_conversation_history = _clear_history
AssistantMemoryManager.clear_all_memory = _clear_all
