# Copyright (c) 2026 Michael Trejo
# SPDX-License-Identifier: MIT
"""Regression tests for model selection without preloading (offline)."""
import ast
import sys
import tempfile
import threading
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
try:
    import chromadb
except ImportError:
    sys.modules['chromadb'] = types.ModuleType('chromadb')
    sys.modules['chromadb'].EmbeddingFunction = object
from system.memory import memory_manager
from system.assistant.fast_memory import BackgroundMemoryWriter

class LazyModelsTests(unittest.TestCase):
    def test_embedding_model_loads_only_when_used(self):
        factory = Mock()
        factory.return_value.encode.return_value = [[0.1, 0.2]]
        with tempfile.TemporaryDirectory() as folder, patch.object(memory_manager, 'SentenceTransformer', factory), patch.object(memory_manager.chromadb, 'PersistentClient', create=True):
            manager = memory_manager.MemoryManager(folder, 'test-model')
            factory.assert_not_called()
            self.assertEqual(manager.embedding_fn(['hello']), [[0.1, 0.2]])
            factory.assert_called_once_with('test-model')
            manager.embedding_fn(['again'])
            factory.assert_called_once()

    def test_memory_worker_does_not_process_old_jobs_on_launch(self):
        getter = Mock()
        writer = BackgroundMemoryWriter(getter, Mock())
        self.addCleanup(writer.close)
        writer.last_activity -= 100
        # Drive the actual worker loop synchronously for one iteration.
        writer.close()
        writer.stop = Mock()
        writer.stop.is_set.side_effect = [False, True]
        writer.wake = Mock()
        writer._run()
        getter.assert_not_called()
        with writer.foreground():
            self.assertTrue(writer.chat_started)

    def test_standalone_assistant_is_not_registered(self):
        source=(ROOT/'system/web/app.py').read_text()
        self.assertNotIn("/api/assistant/",source)
        self.assertNotIn('self._init_assistant()',source)
        self.assertFalse((ROOT/'system/web/static/js/assistant.js').exists())
        self.assertNotIn('pages/assistant.html',(ROOT/'system/web/templates/full.html').read_text())

if __name__ == '__main__':
    unittest.main()
