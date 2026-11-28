# Copyright (c) 2026 Michael Trejo
# SPDX-License-Identifier: MIT
"""
Flask Web Application for ELE Multi-LLM Platform.
Dedicated multi-model collaboration workspace.
"""
import sys
import os
import json
import logging
import threading
import time
import base64
import requests
import socket
import psutil
import subprocess
import signal
import typing
import re
import inspect
from services.pocket.voice_library import catalog, add, rename, delete, voice_source, MAX_BYTES
from typing import Dict, List, Any, Optional
from datetime import datetime
from flask import Flask, Request, render_template, request, jsonify, Response, stream_with_context
from flask_socketio import SocketIO, emit
from werkzeug.exceptions import RequestEntityTooLarge

from system.config.config_manager import ConfigManager
from system.core.engine import EventLogicEngine
from system.orchestration.collaboration import CollaborationStatus, TurnOrchestrator
from system.agents.agent import AgentStatus
from system.orchestration.generator import ThoughtGenerator
from system.web.config_routes import ConfigRoutes
from system.web.resource_manager import register_resource_routes
from system.web.mac_telemetry import snapshot as telemetry_snapshot
from system.web.deliberations import DeliberationArchive
logger = logging.getLogger(__name__)
POCKET_BASE_URL = 'http://127.0.0.1:' + str(int(os.environ.get('ELE_LLM_POCKET_PORT', '1236')))

# Vision model detection hints (local Ollama only)
VISION_HINTS = ('vision', 'llava', 'vl', 'gemma3', 'minicpm-v', 'moondream', 'pixtral', 'qwen2.5-vl', 'qwen2-vl')


def is_vision_model(name: str) -> bool:
    if not name:
        return False
    n = name.lower()
    return any(h in n for h in VISION_HINTS)


class SearXNGManager:
    """Manages Native SearXNG Process for private web search (Non-Docker)"""

    def __init__(self):
        current_dir = os.path.dirname(os.path.abspath(__file__))
        project_root = os.path.dirname(os.path.dirname(current_dir))

        self.base_dir = os.path.join(project_root, "searxng")
        self.searxng_venv = os.path.join(self.base_dir, "venv")
        self.python_bin = os.path.join(self.searxng_venv, "bin", "python3")
        self.searx_run_path = os.path.join(self.searxng_venv, "bin", "searxng-run")
        self.settings_path = os.path.join(self.base_dir, "searx", "settings.yml")

        self.process = None
        self.port = 8888
        self.is_running = False

    def start(self):
        try:
            if self.is_running:
                return True
            import socket
            with socket.socket() as probe:
                if probe.connect_ex(("127.0.0.1", self.port)) == 0:
                    logger.error("SearXNG port is occupied; existing process left untouched")
                    return False
            if not os.path.exists(self.searx_run_path):
                logger.error(f"searx-run not found at {self.searx_run_path}")
                return False
            env = os.environ.copy()
            import secrets
            env["SEARXNG_SECRET"] = secrets.token_hex(32)
            env["SEARXNG_SETTINGS_PATH"] = self.settings_path
            searxng_parent = os.path.dirname(self.base_dir)
            env['PYTHONPATH'] = searxng_parent + os.pathsep + env.get('PYTHONPATH', '')
            self.process = subprocess.Popen(
                [self.searx_run_path], cwd=self.base_dir, env=env,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
            )
            time.sleep(4)
            try:
                test_response = requests.get(
                    f"http://127.0.0.1:{self.port}/search?q=test&format=json", timeout=2
                )
                if test_response.status_code == 200:
                    self.is_running = True
                    logger.info("Native SearXNG is running")
                    return True
                logger.error(f"SearXNG returned {test_response.status_code}. "
                             "Check that search.formats includes 'json' in settings.yml.")
                return False
            except requests.exceptions.RequestException as e:
                logger.error(f"SearXNG not responding on port {self.port}: {e}")
                return False
        except Exception as e:
            logger.error(f"Failed to start Native SearXNG: {e}")
            self.is_running = False
            return False

    def stop(self):
        try:
            if self.process:
                self.process.terminate()
                self.process.wait(timeout=5)
                self.process = None
                self.is_running = False
                logger.info("Native SearXNG stopped")
                return True
        except Exception as e:
            logger.error(f"Error stopping SearXNG: {e}")
            if self.process:
                self.process.kill()
            return False
        return False

    def search(self, query, num_results=5):
        try:
            headers = {
                'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) '
                              'AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36'
            }
            response = requests.get(
                f"http://127.0.0.1:{self.port}/search",
                params={'q': query, 'format': 'json', 'categories': 'general'},
                headers=headers, timeout=10
            )
            if response.status_code == 200:
                data = response.json()
                results = data.get('results', [])
                if not results:
                    return "No live web search results found for this query."
                formatted = []
                for r in results[:num_results]:
                    title = r.get('title', 'No Title')
                    content = r.get('content', r.get('snippet', 'No snippet available'))
                    url = r.get('url', '#')
                    formatted.append(f"SOURCE: {title}\nURL: {url}\nSUMMARY: {content}")
                return "\n\n---\n\n".join(formatted)
            logger.error(f"SearXNG error {response.status_code}")
            return None
        except Exception as e:
            logger.error(f"Search execution failed: {e}")
            return None

    def get_status(self):
        return {'running': self.is_running, 'port': self.port, 'type': 'native',
                'venv_path': self.searxng_venv}


class ELERequest(Request):
    @Request.max_content_length.getter
    def max_content_length(self):
        # Scope the larger multipart allowance to voice imports only.
        if self.method == 'POST' and self.path == '/api/tts/voices':
            return MAX_BYTES + 65536
        return super().max_content_length


class ELEWebApp:
    """Web application for multi-LLM collaboration."""

    def __init__(self):
        self.config_manager = ConfigManager()
        self.engine = EventLogicEngine(self.config_manager)
        self.searxng = SearXNGManager()

        template_dir = os.path.join(os.path.dirname(__file__), 'templates')
        self.app = Flask(__name__, template_folder=template_dir)
        self.app.request_class = ELERequest
        self.app.config['SECRET_KEY'] = self.config_manager.get_flask_secret()

        # Larger request body for image uploads
        self.app.config['MAX_CONTENT_LENGTH'] = 16 * 1024 * 1024  # 16 MB

        self.socketio = SocketIO(self.app, async_mode='threading')

        self.orchestrator = TurnOrchestrator(
            self.engine, self.socketio, embedding_model=self.engine.embedding_model
        )
        self.engine.orchestrator = self.orchestrator
        self.orchestrator.archive = DeliberationArchive(os.path.join(os.path.dirname(__file__), "..", "collaboration_archive.sqlite3"))
        self.search_lock = threading.Lock()

        self.hil_mode = False
        self.hil_frequency = 'turn'
        self.waiting_for_human = False
        self.round_complete = False

        self.register_routes()
        register_resource_routes(self.app)
        self.register_speech_routes()
        ConfigRoutes(self.app, self.config_manager, self.engine)
        self.register_socketio_events()

        self._start_resource_emitter()
        logger.info("ELE collective intelligence workspace initialized")

    def _start_resource_emitter(self):
        def emit_loop():
            start_time = time.time()
            # Prime the non-blocking CPU counter
            psutil.cpu_percent(interval=None)
            while True:
                try:
                    cloud_providers = self.config_manager.get_configured_providers()
                    mem = psutil.virtual_memory().percent
                    self.socketio.emit('resource_update', {
                        'cpu': psutil.cpu_percent(interval=None),
                        'memory': mem,
                        'gpu': telemetry_snapshot()['gpu'],
                        'uptime': f"{int(time.time() - start_time)}s",
                        'loaded_models': len(self.engine._loaded_models),
                        'cloud_providers': cloud_providers,
                        'cloud_enabled': len(cloud_providers) > 0,
                        'max_rounds': self.engine.max_rounds,
                        'completion_detection': self.engine.completion_detection_enabled,
                        'searxng_running': self.searxng.is_running
                    })
                except Exception as e:
                    logger.debug(f"Resource emit error: {e}")
                time.sleep(2)

        threading.Thread(target=emit_loop, daemon=True).start()

    # ---------------- Core routes ----------------

    def register_routes(self):
        @self.app.route('/')
        def index():
            return render_template('full.html')

        @self.app.route('/page/<page_name>')
        def get_page(page_name):
            valid_pages = [
                'dashboard', 'collaboration', 'models', 'config',
                'api-keys', 'settings', 'logs', 'analytics', 'health'
            ]
            if page_name in valid_pages:
                return render_template(f'pages/{page_name}.html')
            return jsonify({'error': 'Page not found'}), 404

        @self.app.route('/api/models', methods=['GET'])
        def get_models():
            try:
                all_models = self.engine.get_all_models()
                models = []
                for m in all_models:
                    is_cloud = m.get('is_cloud', False)
                    if is_cloud:
                        models.append({
                            'name': m['name'],
                            'display_name': m.get('display_name', m['name']),
                            'provider': m.get('provider', 'cloud'),
                            'parameters': 'Cloud',
                            'size_gb': 0,
                            'context_window': m.get('context_window', 128000),
                            'is_cloud': True,
                            'supports_vision': m.get('supports_vision', False),
                            'details': {'family': m.get('provider', 'Cloud').title(),
                                        'parameter_size': 'Cloud API'}
                        })
                    else:
                        models.append({
                            'name': m['name'],
                            'display_name': m.get('display_name', m['name']),
                            'provider': 'ollama',
                            'parameters': self._estimate_parameters(m.get('size', 0)),
                            'size_gb': round(m.get('size', 0) / (1024**3), 2),
                            'context_window': m.get('context_window', 4096),
                            'is_cloud': False,
                            'supports_vision': is_vision_model(m['name']),
                            'details': m.get('details', {})
                        })

                local_count = sum(1 for m in models if not m['is_cloud'])
                cloud_count = sum(1 for m in models if m['is_cloud'])
                mem = psutil.virtual_memory().percent
                return jsonify({
                    'models': models,
                    'system': {
                        'cpu_percent': psutil.cpu_percent(interval=None),
                        'memory_percent': mem,
                        'gpu_percent': telemetry_snapshot()['gpu'],
                        'uptime': int(time.time() - psutil.Process().create_time())
                    },
                    'count': len(models),
                    'local_count': local_count,
                    'cloud_count': cloud_count,
                    'max_agents': self.engine.max_agents,
                    'cloud_providers': self.config_manager.get_configured_providers(),
                    'searxng': self.searxng.get_status()
                })
            except Exception as e:
                logger.error(f"Error getting models: {e}")
                return jsonify({'error': str(e)}), 500

        @self.app.route('/api/collaboration/status', methods=['GET'])
        def get_collaboration_status():
            return jsonify(self.engine.get_collaboration_summary())

        @self.app.route('/api/deliberations', methods=['GET'])
        def list_deliberations():
            try:
                rows = self.orchestrator.archive.list()
                return jsonify({'deliberations': rows})
            except Exception:
                logger.exception('Cannot read deliberation archive')
                return jsonify({'error': 'Discussion archive unavailable. See server logs.'}), 503

        @self.app.route('/api/deliberations/<session_id>', methods=['GET'])
        def get_deliberation(session_id):
            with self.engine.collaboration_lock:
                active = self.engine.active_collaboration
                if active and active.id == session_id and active.status in (CollaborationStatus.RUNNING, CollaborationStatus.WAITING_FOR_HUMAN):
                    return jsonify({'error': 'This deliberation is live. Its transcript is available after the discussion finishes.'}), 409
                try:
                    row = self.orchestrator.archive.get(session_id)
                    return jsonify(row) if row else (jsonify({'error': 'Deliberation not found'}), 404)
                except Exception:
                    logger.exception('Cannot read saved deliberation')
                    return jsonify({'error': 'Discussion archive unavailable. See server logs.'}), 503

        @self.app.route('/api/deliberations', methods=['DELETE'])
        @self.app.route('/api/deliberations/<session_id>', methods=['DELETE'])
        def delete_deliberation(session_id=None):
            with self.engine.collaboration_lock:
                active = self.engine.active_collaboration
                protected = active.id if active and active.status in (CollaborationStatus.RUNNING, CollaborationStatus.WAITING_FOR_HUMAN) else None
                if session_id is not None and session_id == protected:
                    return jsonify({'error': 'An active deliberation cannot be deleted. Stop or finish it first.'}), 409
                try:
                    deleted = self.orchestrator.archive.delete(session_id, protected)
                    if session_id is not None and not deleted:
                        return jsonify({'error': 'Deliberation not found'}), 404
                    return jsonify({'deleted': deleted, 'count': len(deleted)})
                except Exception:
                    logger.exception('Cannot delete deliberation archive')
                    return jsonify({'error': 'Could not delete discussions. See server logs.'}), 503

        @self.app.route('/api/collaboration/research', methods=['POST'])
        def collaboration_research():
            data = request.get_json(silent=True) or {}
            query = data.get('query')
            if not isinstance(query, str) or not query.strip():
                return jsonify({'error': 'Enter a search query.'}), 400
            with self.search_lock:
                if not self.searxng.is_running and not self.searxng.start():
                    return jsonify({'error': 'SearXNG is not available. Check the local service and its JSON search configuration.'}), 503
            result = self.searxng.search(query.strip())
            if not result:
                return jsonify({'error': 'Search failed. Check the SearXNG service.'}), 503
            return jsonify({'query': query.strip(), 'evidence': result})

        @self.app.route('/api/cloud/refresh', methods=['POST'])
        def refresh_cloud_client():
            try:
                self.engine.refresh_cloud_client()
                return jsonify({
                    'status': 'success',
                    'message': 'Cloud client refreshed',
                    'providers': self.config_manager.get_configured_providers()
                })
            except Exception as e:
                logger.error(f"Error refreshing cloud client: {e}")
                return jsonify({'error': str(e)}), 500

    # ---------------- Shared voice routes ----------------

    def register_speech_routes(self):

        @self.app.route('/api/tts/voices', methods=['GET','POST'])
        def pocket_voices():
            if request.method == 'GET': return jsonify({'voices':catalog()})
            try:
                if request.content_length and request.content_length > MAX_BYTES + 65536: return jsonify({'error':'Voice file too large'}), 413
                f=request.files.get('voice')
                if not f or not f.filename.lower().endswith('.safetensors'): return jsonify({'error':'Choose a .safetensors voice state'}),400
                v=add(f.stream.read(MAX_BYTES+1),request.form.get('name','').strip() or os.path.splitext(os.path.basename(f.filename))[0][:80])
                return jsonify({'id':v,'voices':catalog()}),201
            except RequestEntityTooLarge: return jsonify({'error':'Voice file too large (64 MiB maximum)'}),413
            except (ValueError,TypeError,KeyError) as exc: return jsonify({'error':str(exc)}),400

        @self.app.route('/api/tts/voices/<voice>/name', methods=['POST'])
        def pocket_voice_rename(voice):
            try:
                rename(voice,(request.get_json(silent=True) or {}).get('name'))
                return jsonify({'voices':catalog()})
            except ValueError as exc: return jsonify({'error':str(exc)}),400

        @self.app.route('/api/tts/voices/<voice>', methods=['DELETE'])
        def pocket_voice_delete(voice):
            with self.engine.collaboration_lock:
                active = self.engine.active_collaboration
                if active and active.status in (CollaborationStatus.RUNNING, CollaborationStatus.WAITING_FOR_HUMAN):
                    return jsonify({'error':'Finish or stop the discussion before deleting voices.'}),409
                try:
                    delete(voice)
                    return jsonify({'voices':catalog()})
                except ValueError as exc: return jsonify({'error':str(exc)}),400
                except OSError:
                    logger.exception('Cannot delete custom voice')
                    return jsonify({'error':'Could not delete voice. Check server logs.'}),500

        @self.app.route('/api/tts/status')
        def pocket_status():
            try:
                r = requests.get(POCKET_BASE_URL + '/health/ready', timeout=2)
                data = r.json()
                return jsonify(data if data.get('service') == 'ELE-LLM Pocket TTS Local' else {'ready': False})
            except Exception as exc:
                return jsonify({'ready': False, 'error': str(exc)})

        @self.app.route('/api/tts/stream', methods=['POST'])
        def pocket_stream():
            data = request.get_json(silent=True) or {}
            text, voice = data.get('text', ''), data.get('voice', 'alba')
            if not isinstance(text, str) or not 1 <= len(text.strip()) <= 650:
                return jsonify({'error': 'Invalid speech text or voice'}), 400
            try: voice_source(voice)
            except ValueError: return jsonify({'error':'Unknown voice'}),400
            try:
                upstream = requests.post(POCKET_BASE_URL + '/v1/audio/pcm', json={'text': text, 'voice': voice, 'buffered': data.get('buffered') is True}, stream=True, timeout=(3,120))
                if not upstream.ok:
                    try:
                        detail = upstream.json().get('error', 'Pocket service not ready')
                    except ValueError:
                        detail = 'Pocket service not ready'
                    finally:
                        upstream.close()
                    return jsonify({'error': detail}), 503
                rate = upstream.headers.get('X-Sample-Rate', '')
                if upstream.headers.get('X-Audio-Format') != 'pcm_s16le' or not rate.isdigit() or not 8000 <= int(rate) <= 96000:
                    upstream.close()
                    return jsonify({'error': 'Invalid PCM stream'}), 502
            except requests.RequestException as exc:
                return jsonify({'error': str(exc)}), 503
            def generate():
                try:
                    yield from upstream.iter_content(chunk_size=4096)
                finally:
                    upstream.close()
            headers={'X-Audio-Format':'pcm_s16le','X-Sample-Rate':rate,'Cache-Control':'no-store, no-transform','X-Accel-Buffering':'no'}
            if upstream.headers.get('Content-Length','').isdigit():
                headers['Content-Length']=upstream.headers['Content-Length']
            return Response(generate(), mimetype='application/octet-stream', headers=headers)

    def _estimate_parameters(self, size_bytes: Optional[int]) -> str:
        if size_bytes is None or size_bytes == 0:
            return 'Pending'
        size_gb = size_bytes / (1024**3)
        estimated_params = int((size_gb / 2) * 1000)
        if estimated_params < 1000:
            return f"{estimated_params}M"
        return f"{estimated_params/1000:.1f}B"

    def register_socketio_events(self):
        @self.socketio.on('connect')
        def handle_connect():
            emit('connection_established', {
                'status': 'connected',
                'cloud_enabled': len(self.config_manager.get_configured_providers()) > 0,
                'max_rounds': self.engine.max_rounds,
                'searxng': self.searxng.get_status()
            })

        @self.socketio.on('disconnect')
        def handle_collaboration_disconnect(*_args):
            with self.engine.collaboration_lock:
                collab = self.engine.active_collaboration
                if (not collab or request.sid != collab.owner_sid or
                        collab.status not in (CollaborationStatus.RUNNING, CollaborationStatus.WAITING_FOR_HUMAN)):
                    return
                collab.cancelled.set()
                if collab.playback_timer:
                    collab.playback_timer.cancel()
                collab.pending_playback = ''
                collab.status = CollaborationStatus.STOPPED
                self.orchestrator.archive_snapshot(collab)
                self.engine.is_generating = False
                self.engine.generation_stop_flag = True

        @self.socketio.on('start_collaboration_checkbox')
        def handle_start(data):
            problem = str(data.get('problem', '')).strip()
            selected_models = data.get('selected_models', [])
            if (not problem or not isinstance(selected_models, list) or not selected_models
                    or not all(isinstance(m, str) and m for m in selected_models)):
                emit('collaboration_error', {'error': 'Enter an objective and select at least one model.'})
                return
            try:
                rounds = max(1, min(20, int(data.get('discussion_rounds', 3))))
            except (ValueError, TypeError):
                rounds = 3
            def bounded_setting(key, default, lower, upper):
                try:
                    return max(lower, min(upper, int(data.get(key, default))))
                except (TypeError, ValueError, OverflowError):
                    return default
            generation_budget = bounded_setting('generation_budget', 16384, 1, 128000)
            inactivity_timeout = bounded_setting('inactivity_timeout', 300, 30, 1800)
            turn_timeout = bounded_setting('turn_timeout', 900, 60, 7200)
            with self.engine.collaboration_lock:
                existing = self.engine.active_collaboration
                if existing and existing.status in (CollaborationStatus.RUNNING, CollaborationStatus.WAITING_FOR_HUMAN):
                    emit('collaboration_error', {'error': 'A collaboration is already running. Stop it first.'})
                    return
                self.hil_mode = bool(data.get('hil_mode', False))
                self.hil_frequency = 'round' if data.get('hil_frequency') == 'round' else 'turn'
                try:
                    collaboration = self.engine.create_collaboration_from_checkboxes(
                        problem, selected_models, hil_mode=self.hil_mode, hil_frequency=self.hil_frequency,
                        discussion_rounds=rounds, team_lead_model=data.get('team_lead_model'),
                        system_prompt=str(data.get('system_prompt') or ''),
                        generation_budget=generation_budget, inactivity_timeout=inactivity_timeout,
                        turn_timeout=turn_timeout)
                    collaboration.pace_by_playback = True
                    collaboration.owner_sid = request.sid
                    collaboration.status = CollaborationStatus.RUNNING
                    self.orchestrator.store_problem(problem)
                except Exception as exc:
                    logger.exception('Unable to start collaboration')
                    emit('collaboration_error', {'error': str(exc)[:300]})
                    return
                self.socketio.emit('collaboration_update', {
                    'status': 'started', 'collaboration_id': collaboration.id,
                    'agents': [{'id': a.id, 'role': a.config.role, 'model': a.name} for a in collaboration.agents],
                    'team_lead_id': collaboration.team_lead_id,
                    'team_lead_name': collaboration.team_lead_name,
                    'discussion_rounds': collaboration.discussion_rounds
                }, to=collaboration.owner_sid)
                self.start_next_turn()

        @self.socketio.on('collaboration_turn_presented')
        def handle_turn_presented(data):
            with self.engine.collaboration_lock:
                collab = self.engine.active_collaboration
                if not collab or request.sid != collab.owner_sid or data.get('collaboration_id') != collab.id:
                    return
                self.finish_presented_turn(collab, data.get('message_id'))

        @self.socketio.on('human_response')
        def handle_human(data):
            response = str(data.get('response', '')).strip()
            with self.engine.collaboration_lock:
                collab = self.engine.active_collaboration
                if (not response or not collab or request.sid != collab.owner_sid or data.get('collaboration_id') != collab.id
                        or collab.status not in (CollaborationStatus.RUNNING, CollaborationStatus.WAITING_FOR_HUMAN)):
                    return
                self.orchestrator.process_thought(None, response, collab.total_turns + 1, is_human=True)
                if self.orchestrator.resume_after_human():
                    self.start_next_turn()

        @self.socketio.on('conclude_collaboration')
        def handle_conclude(data=None):
            with self.engine.collaboration_lock:
                collab = self.engine.active_collaboration
                if (not collab or request.sid != collab.owner_sid or collab.phase == 'synthesis' or collab.cancelled.is_set()
                        or collab.status not in (CollaborationStatus.RUNNING, CollaborationStatus.WAITING_FOR_HUMAN)
                        or (data or {}).get('collaboration_id') != collab.id):
                    return
                collab.conclude_requested = True
                collab.completion_reason = 'Conclusion requested by user'
                if not collab.worker_active and not collab.pending_playback:
                    self.orchestrator.request_synthesis(collab.completion_reason)
                    self.start_next_turn()

        @self.socketio.on('stop_collaboration')
        @self.socketio.on('stop_collaboration_checkbox')
        @self.socketio.on('stop_generation')
        def handle_stop(data=None):
            with self.engine.collaboration_lock:
                collab = self.engine.active_collaboration
                requested = (data or {}).get('collaboration_id')
                if not collab or request.sid != collab.owner_sid or (requested and requested != collab.id):
                    return
                collab.cancelled.set()
                if collab.playback_timer:
                    collab.playback_timer.cancel()
                collab.pending_playback = ''
                self.engine.generation_stop_flag = True
                collab.status = CollaborationStatus.STOPPED
                self.orchestrator.archive_snapshot(collab)
                self.engine.is_generating = False
                self.socketio.emit('collaboration_update', {'status': 'stopped', 'collaboration_id': collab.id})
                self._perform_full_cleanup()

    def _perform_full_cleanup(self):
        self.engine.stop_and_cleanup()
        # engine.stop_and_cleanup already purges collaboration memory.
        self.waiting_for_human = False

    def await_turn_presentation(self, collab, message_id):
        # Called under collaboration_lock BEFORE publishing the final text event.
        collab.pending_playback = message_id
        def expire():
            with self.engine.collaboration_lock:
                if (self.engine.active_collaboration is not collab or
                        collab.pending_playback != message_id or collab.cancelled.is_set()):
                    return
                # Never silently start another speaker when the browser is gone.
                collab.pending_playback = ''
                collab.cancelled.set()
                collab.status = CollaborationStatus.STOPPED
                collab.completion_reason = 'Playback acknowledgement missing'
                self.orchestrator.archive_snapshot(collab)
                self.engine.is_generating = False
                self.socketio.emit('collaboration_update', {'collaboration_id': collab.id,
                    'status': 'stopped', 'reason': 'Discussion stopped: playback acknowledgement missing.'})
        collab.playback_timer = threading.Timer(900, expire)
        collab.playback_timer.daemon = True
        collab.playback_timer.start()

    def finish_presented_turn(self, collab, message_id):
        # Duplicate, stale, out-of-order acknowledgements are harmless.
        if (not message_id or collab.pending_playback != message_id or
                collab.cancelled.is_set() or collab.status != CollaborationStatus.RUNNING):
            return False
        collab.pending_playback = ''
        if collab.playback_timer:
            collab.playback_timer.cancel()
            collab.playback_timer = None
        if self.orchestrator.advance_turn():
            self.start_next_turn()
        return True

    def start_next_turn(self):
        with self.engine.collaboration_lock:
            collab = self.engine.active_collaboration
            if (not collab or collab.cancelled.is_set() or self.engine.generation_stop_flag
                    or collab.status != CollaborationStatus.RUNNING or collab.worker_active or collab.pending_playback):
                return
            agent = self.engine.get_current_agent()
            if not agent:
                return
            message_id = f'{collab.id}:{collab.total_turns+1}'
            collab.worker_active = True
            self.engine.is_generating = True
            agent.status = AgentStatus.THINKING
            self.socketio.emit('turn_change', {
                'collaboration_id':collab.id, 'message_id':message_id, 'agent_id':agent.id,
                'agent': agent.config.role, 'model': agent.name,
                'turn': collab.total_turns + 1, 'round': collab.round_count+1,
                'phase':collab.phase, 'is_team_lead': agent.id == collab.team_lead_id
            })
            def run():
                ThoughtGenerator(self.engine, self.orchestrator, self.socketio, self).generate_thought_for_agent(agent, collab, message_id)
            threading.Thread(target=run, daemon=True).start()

    def run(self, host='127.0.0.1', port=None, debug=False):
        if port is None:
            port = self.config_manager.get_flask_port()
        self.socketio.run(self.app, debug=debug, port=port, host=host, allow_unsafe_werkzeug=True)


if __name__ == '__main__':
    ELEWebApp().run()