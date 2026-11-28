# Copyright (c) 2026 Michael Trejo
# SPDX-License-Identifier: MIT
"""Memory Manager for ELE Multi-LLM Platform.
Uses ChromaDB with embeddings for semantic retrieval.
"""
import chromadb
import uuid
import time
import logging
import gc
import os
import threading
from typing import List, Dict, Any, Optional
from datetime import datetime

# For embeddings
try:
    from sentence_transformers import SentenceTransformer
except ImportError:
    SentenceTransformer = None

logger = logging.getLogger(__name__)

class MemoryManager:
    """Manages persistent memory using ChromaDB with semantic search."""

    CONVERSATION_COLLECTION = "ele_conversation"
    IDEAS_COLLECTION = "ele_ideas"

    def __init__(self, persist_directory: str = "./system/memory", embedding_model: Optional[str] = None):
        self.persist_directory = persist_directory
        self.session_id = str(uuid.uuid4())
        self.embedding_model_name = embedding_model
        self.embedding_model = None

        os.makedirs(self.persist_directory, exist_ok=True)

        self._embedding_lock = threading.Lock()
        if not embedding_model or SentenceTransformer is None:
            logger.warning("No embedding model configured; semantic search disabled.")

        self.embedding_fn = self._create_embedding_function()

        try:
            db_path = os.path.abspath(os.path.join(self.persist_directory, "chroma_db"))
            self.client = chromadb.PersistentClient(path=db_path)
            logger.info(f"ChromaDB client initialized at: {db_path}")
        except Exception as e:
            logger.error(f"Failed to initialize ChromaDB: {e}")
            raise
            
        try:
            self.conversation_collection = self.client.get_or_create_collection(
                name=self.CONVERSATION_COLLECTION,
                embedding_function=self.embedding_fn
            )
            self.ideas_collection = self.client.get_or_create_collection(
                name=self.IDEAS_COLLECTION,
                embedding_function=self.embedding_fn
            )
        except Exception as e:
            logger.error(f"Failed to create collections: {e}")
            raise

    def _get_embedding_model(self):
        """Load only when a conversation actually needs an embedding."""
        with self._embedding_lock:
            if self.embedding_model is None:
                self.embedding_model = SentenceTransformer(self.embedding_model_name)
                logger.info(f"Loaded embedding model: {self.embedding_model_name}")
            return self.embedding_model

    def _create_embedding_function(self):
        """Create a ChromaDB-compatible embedding function class."""
        if not self.embedding_model_name or SentenceTransformer is None:
            return None
        
        class CustomEmbeddingFunction:
            def __init__(self, model_getter, model_name):
                self.model_getter = model_getter
                self._model_name = model_name or "custom_st"
            
            def __call__(self, input):
                """Generate embeddings for the input texts (used for adding documents)."""
                model = self.model_getter()
                try:
                    embeddings = model.encode(input)
                    if hasattr(embeddings, 'tolist'):
                        return embeddings.tolist()
                    return embeddings
                except Exception as e:
                    logger.error(f"Embedding function error: {e}")
                    return [[0.0] * 384 for _ in input]
            
            def embed_query(self, query=None, input=None):
                """
                Generate embedding for a single query string.
                Handles cases where ChromaDB passes the query as 'input' or 'query'.
                """
                # Use whichever argument was provided
                text_to_embed = query if query is not None else input
                if text_to_embed is None:
                    return []
                return self.__call__([text_to_embed])[0]
            
            def name(self) -> str:
                # Required for ChromaDB 0.5.17+
                return f"custom_{self._model_name.replace(':', '_').replace('/', '_')}"
        
        return CustomEmbeddingFunction(self._get_embedding_model, self.embedding_model_name)

    def store_thought(self, turn_number: int, agent_name: str, role: str, content: str,
                      metadata: Dict[str, Any]) -> bool:
        try:
            thought_id = f"thought_{turn_number}_{agent_name.replace(' ', '_')}_{int(time.time())}"
            doc = f"[TURN {turn_number}] {role}: {content}"
            full_metadata = {
                "turn_number": turn_number,
                "agent_name": agent_name,
                "role": role,
                "timestamp": datetime.now().isoformat(),
                "session_id": self.session_id,
                **metadata
            }
            self.conversation_collection.add(
                documents=[doc],
                metadatas=[full_metadata],
                ids=[thought_id]
            )
            return True
        except Exception as e:
            logger.error(f"Failed to store thought: {e}")
            return False

    def find_relevant(self, query: str, n_results: int = 5,
                      filter_dict: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
        try:
            if not self.embedding_fn: return []
            collection_count = self.conversation_collection.count()
            if collection_count == 0: return []
            
            actual_n = min(n_results, collection_count)
            # Fix: ChromaDB doesn't allow empty dicts in 'where'
            safe_where = filter_dict if filter_dict and len(filter_dict) > 0 else None
            
            results = self.conversation_collection.query(
                query_texts=[query],
                n_results=actual_n,
                where=safe_where
            )
            if not results or not results['documents'] or not results['documents'][0]:
                return []
            formatted = []
            for i, doc in enumerate(results['documents'][0]):
                formatted.append({
                    'content': doc,
                    'metadata': results['metadatas'][0][i] if results['metadatas'] else {},
                    'distance': results['distances'][0][i] if results['distances'] else None
                })
            return formatted
        except Exception as e:
            logger.error(f"Error in semantic search: {e}")
            return []

    def get_idea_summary(self) -> str:
        try:
            results = self.ideas_collection.get()
            if not results or not results['documents']:
                return "No active ideas yet."
            summary_parts = ["Active ideas:"]
            docs = results['documents'][-5:]
            metas = results['metadatas'][-5:] if results['metadatas'] else []
            for i, doc in enumerate(docs):
                meta = metas[i] if i < len(metas) else {}
                if meta.get('status') != 'pruned':
                    summary_parts.append(f"• {doc[:100]}...")
            return "\n".join(summary_parts)
        except Exception:
            return "No active ideas yet."

    def purge_session(self) -> bool:
        try:
            for coll_name in [self.CONVERSATION_COLLECTION, self.IDEAS_COLLECTION]:
                try: self.client.delete_collection(coll_name)
                except: pass
            self.conversation_collection = self.client.get_or_create_collection(
                name=self.CONVERSATION_COLLECTION, embedding_function=self.embedding_fn)
            self.ideas_collection = self.client.get_or_create_collection(
                name=self.IDEAS_COLLECTION, embedding_function=self.embedding_fn)
            self.session_id = str(uuid.uuid4())
            gc.collect()
            return True
        except Exception as e:
            logger.error(f"Purge failed: {e}")
            return False