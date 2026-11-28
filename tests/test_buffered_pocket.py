# Copyright (c) 2026 Michael Trejo
# SPDX-License-Identifier: MIT
"""HTTP-level segment integrity tests using a fake model, no downloaded weights."""
import importlib.util, sys, threading, unittest, urllib.request, urllib.error, json
from pathlib import Path
from unittest.mock import Mock
import numpy as np

class BufferedPocketTests(unittest.TestCase):
    def setUp(self):
        folder=Path(__file__).resolve().parents[1]/'services/pocket'
        sys.path.insert(0,str(folder));self.addCleanup(sys.path.remove,str(folder))
        spec=importlib.util.spec_from_file_location('ele_buffered_pocket',folder/'server.py')
        self.module=importlib.util.module_from_spec(spec);spec.loader.exec_module(self.module)
        self.model=Mock(sample_rate=24000);self.module.MODEL=self.model;self.module.READY.set()
        self.module.VOICES['alba']=object()
        self.http=self.module.ThreadingHTTPServer(('127.0.0.1',0),self.module.Handler)
        threading.Thread(target=self.http.serve_forever,daemon=True).start()
        self.addCleanup(self.http.server_close);self.addCleanup(self.http.shutdown)
    def request(self):
        return urllib.request.urlopen(urllib.request.Request(f'http://127.0.0.1:{self.http.server_port}/v1/audio/pcm',data=json.dumps({'voice':'alba','text':'Test speech','buffered':True}).encode(),headers={'Content-Type':'application/json'}),timeout=5)
    def chunk(self):
        v=Mock();v.detach.return_value.cpu.return_value.numpy.return_value=np.ones(240,dtype=np.float32)*.1;return v
    def test_success_has_exact_length_and_releases_lock(self):
        self.model.generate_audio_stream.return_value=iter([self.chunk(),self.chunk()])
        with self.request() as response:
            data=response.read();self.assertEqual(int(response.headers['Content-Length']),960);self.assertEqual(len(data),960)
        self.assertEqual(self.module.STATS['requests'],1);self.assertFalse(self.module.BUSY.locked())
    def test_mid_segment_exception_is_error_not_partial_audio(self):
        def fail():
            yield self.chunk()
            raise RuntimeError('synthetic synthesis failure')
        self.model.generate_audio_stream.return_value=fail()
        with self.assertRaises(urllib.error.HTTPError) as result: self.request()
        self.assertEqual(result.exception.code,503)
        self.assertIn('synthetic synthesis failure',result.exception.read().decode())
        self.assertFalse(self.module.BUSY.locked())
