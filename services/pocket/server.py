#!/usr/bin/env python3
# Copyright (c) 2026 Michael Trejo
# SPDX-License-Identifier: MIT
"""ELE-LLM Pocket TTS local CPU service. Streams raw signed 16-bit PCM as generated.

No microphone access, browser remote transport, cloud inference, or external services
once the Pocket model/voice files have been downloaded to the local model cache.
"""
from __future__ import annotations
import json
import select
import socket
import os
import threading
import traceback
import time
from collections import OrderedDict
from pathlib import Path
from voice_library import BUILTINS, catalog, voice_source
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

PORT = int(os.environ.get('POCKET_TTS_PORT','1236'))
MODEL_LANGUAGE = 'english_2026-10'
VOICE_NAMES = ('alba','anna','azelma','jane','mary','vera','cosette','custom')
CUSTOM_VOICE = Path(__file__).resolve().parent / 'voices' / 'custom.safetensors'
READY = threading.Event()
BUSY = threading.Lock()
STATE = {'status':'loading','error':'','sample_rate':0,'model':MODEL_LANGUAGE}
MODEL = None
VOICES = OrderedDict()
VOICE_CACHE_LIMIT = 8
STATS = {"requests": 0, "last_audio_seconds": None, "last_synthesis_seconds": None, "last_speed": None}
STATS_LOCK = threading.Lock()

def model_for_voice(voice):
    return MODEL


def load_model():
    global MODEL
    try:
        # Import inside the worker: /health remains responsive during downloads.
        from pocket_tts import TTSModel
        print('[pocket] Loading local model '+MODEL_LANGUAGE, flush=True)
        model = TTSModel.load_model(language=MODEL_LANGUAGE)
        if not getattr(model, 'has_voice_cloning', True):
            raise RuntimeError('Full Pocket TTS voice-cloning weights are required')
        VOICES['alba'] = model.get_state_for_audio_prompt('alba')
        MODEL = model
        STATE.update(status='ready',sample_rate=int(model.sample_rate))
        READY.set()
        print('[pocket] Ready, sample rate '+str(model.sample_rate),flush=True)
    except Exception as exc:
        STATE.update(status='failed',error=str(exc)[:350])
        traceback.print_exc()


class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    server_version = 'ELE-LLM/Pocket-Stream'
    def log_message(self,fmt,*args):
        if '/health' not in str(args):super().log_message(fmt,*args)
    def respond(self,data,code=200):
        body=json.dumps(data,ensure_ascii=False).encode('utf8')
        self.send_response(code)
        self.send_header('Content-Type','application/json; charset=utf-8')
        self.send_header('Cache-Control','no-store')
        self.send_header('Content-Length',str(len(body)))
        self.end_headers();self.wfile.write(body)
    def do_GET(self):
        if urlsplit(self.path).path in ('/','/health','/health/ready'):
            return self.respond({'service':'ELE-LLM Pocket TTS Local','status':STATE['status'],
               'ready':READY.is_set(),'sample_rate':STATE['sample_rate'],
               'model':STATE['model'],'custom_model':'english_2026-10','custom_model_ready':READY.is_set(),'voices':[v['id'] for v in catalog()],'error':STATE['error'], 'busy':BUSY.locked(), 'model_instances':int(MODEL is not None), 'speech_metrics':dict(STATS)})
        self.respond({'error':'Not found'},404)
    def do_POST(self):
        if urlsplit(self.path).path!='/v1/audio/pcm':return self.respond({'error':'Not found'},404)
        if not READY.is_set():return self.respond({'error':'Pocket TTS not ready: '+STATE['status']},503)
        try:
            length=int(self.headers.get('Content-Length','0'))
            if length<2 or length>8192:return self.respond({'error':'Invalid request size'},413)
            params=json.loads(self.rfile.read(length))
            text=str(params.get('text','')).strip()
            voice=str(params.get('voice','alba'))
            buffered=params.get('buffered') is True
            if not text or len(text)>650:return self.respond({'error':'Text must be 1–650 characters'},400)
            try: source=voice_source(voice)
            except ValueError: return self.respond({'error':'Unsupported voice'},400)
        except (ValueError,TypeError,UnicodeError) as exc:return self.respond({'error':'Malformed request: '+str(exc)[:100]},400)
        # Serialize model use to avoid concurrent mutable inference/cache state.
        if not BUSY.acquire(timeout=12):
            return self.respond({'error':'Pocket is busy. Try again after the active speech request.'},503)
        try:
            try:
                model = model_for_voice(voice)
                if voice not in VOICES:
                    VOICES[voice] = model.get_state_for_audio_prompt(source)
                VOICES.move_to_end(voice)
                while len(VOICES)>VOICE_CACHE_LIMIT:
                    VOICES.popitem(last=False)
            except Exception as exc:
                traceback.print_exc();return self.respond({'error':'Voice load failed: '+str(exc)[:150]},503)
            stop=threading.Event()
            stream=None
            elapsed=0.0
            sample_count=0
            def pcm_chunks():
                import numpy as np
                for chunk in model.generate_audio_stream(VOICES[voice],text,stop=stop,copy_state=True):
                    pcm=(np.clip(chunk.detach().cpu().numpy().reshape(-1),-1,1)*32767).astype('<i2').tobytes()
                    if pcm: yield pcm
            try:
                stream=pcm_chunks()
                started=time.perf_counter()
                first=next(stream,None)
                elapsed+=time.perf_counter()-started
                sample_count=len(first)//2 if first else 0
                if not first: raise RuntimeError('Pocket generated no samples')
            except Exception as exc:
                stop.set(); traceback.print_exc()
                if stream is not None: stream.close()
                return self.respond({'error':'Pocket synthesis failed: '+str(exc)[:350]},503)
            if buffered:
                # A complete segment has an explicit byte length. A synthesis failure
                # cannot masquerade as a clean end of an HTTP PCM stream.
                try:
                    chunks=[first]; limit=int(model.sample_rate)*2*90; size=len(first)
                    started_segment=time.monotonic()
                    while True:
                        if time.monotonic()-started_segment>90:
                            raise RuntimeError('Pocket segment exceeded synthesis time limit')
                        if select.select([self.connection],[],[],0)[0] and not self.connection.recv(1,socket.MSG_PEEK):
                            return
                        started=time.perf_counter();pcm=next(stream,None);elapsed+=time.perf_counter()-started
                        if pcm is None: break
                        size+=len(pcm)
                        if size>limit: raise RuntimeError('Pocket segment exceeded PCM size limit')
                        chunks.append(pcm)
                    body=b''.join(chunks);seconds=len(body)/2/int(model.sample_rate)
                    with STATS_LOCK:
                        STATS.update(requests=STATS['requests']+1,last_audio_seconds=round(seconds,3),last_synthesis_seconds=round(elapsed,3),last_speed=round(seconds/max(.001,elapsed),3))
                except (BrokenPipeError,ConnectionResetError): return
                except Exception as exc:
                    traceback.print_exc();return self.respond({'error':'Pocket segment failed: '+str(exc)[:250]},503)
                finally:
                    stop.set();stream.close()
                try:
                    self.send_response(200)
                    self.send_header('Content-Type','application/octet-stream')
                    self.send_header('X-Audio-Format','pcm_s16le')
                    self.send_header('X-Sample-Rate',str(model.sample_rate))
                    self.send_header('Content-Length',str(len(body)))
                    self.send_header('Cache-Control','no-store, no-transform')
                    self.send_header('Connection','close')
                    self.end_headers();self.close_connection=True;self.connection.settimeout(25)
                    self.wfile.write(body);self.wfile.flush()
                except (BrokenPipeError,ConnectionResetError): pass
                return
            try:
                self.send_response(200)
                self.send_header('Content-Type','application/octet-stream')
                self.send_header('X-Audio-Format','pcm_s16le')
                self.send_header('X-Sample-Rate',str(model.sample_rate))
                self.send_header('Cache-Control','no-store, no-transform')
                self.send_header('Connection','close')
                self.end_headers();self.close_connection=True
                self.connection.settimeout(25)
                self.wfile.write(first); self.wfile.flush()
                while True:
                    started=time.perf_counter()
                    pcm=next(stream,None)
                    elapsed+=time.perf_counter()-started
                    if pcm is None: break
                    sample_count+=len(pcm)//2
                    self.wfile.write(pcm); self.wfile.flush()
                seconds=sample_count/int(model.sample_rate)
                with STATS_LOCK:
                    STATS.update(requests=STATS['requests']+1, last_audio_seconds=round(seconds,3),
                        last_synthesis_seconds=round(elapsed,3),last_speed=round(seconds/max(.001,elapsed),3))
            except (BrokenPipeError,ConnectionResetError):
                pass
            except Exception:
                traceback.print_exc()
            finally:
                stop.set(); stream.close()
        finally:
            BUSY.release()



if __name__=='__main__':
    print(f'[pocket] Starting ELE-LLM local stream server at 127.0.0.1:{PORT}',flush=True)
    server=ThreadingHTTPServer(('127.0.0.1',PORT),Handler)
    threading.Thread(target=load_model,daemon=True,name='pocket-model-init').start()
    server.daemon_threads=True
    server.serve_forever(poll_interval=.3)
