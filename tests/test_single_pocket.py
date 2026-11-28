# Copyright (c) 2026 Michael Trejo
# SPDX-License-Identifier: MIT
import importlib.util,sys,types,unittest
from pathlib import Path
from unittest.mock import Mock,patch
class PocketTests(unittest.TestCase):
 def test_single_model_for_all_voices(self):
  folder=Path(__file__).resolve().parents[1]/'services/pocket';sys.path.insert(0,str(folder));self.addCleanup(sys.path.remove,str(folder))
  spec=importlib.util.spec_from_file_location('ele_pocket_test',folder/'server.py');server=importlib.util.module_from_spec(spec);spec.loader.exec_module(server)
  model=Mock(sample_rate=24000,has_voice_cloning=True);loader=Mock(return_value=model)
  with patch.dict(sys.modules,{'pocket_tts':types.SimpleNamespace(TTSModel=types.SimpleNamespace(load_model=loader))}):
   server.load_model();self.assertTrue(server.READY.is_set());self.assertIs(server.model_for_voice('alba'),model);self.assertIs(server.model_for_voice('custom'),model);loader.assert_called_once_with(language='english_2026-10')
if __name__=='__main__':unittest.main()
