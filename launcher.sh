#!/bin/bash
# Copyright (c) 2026 Michael Trejo
# SPDX-License-Identifier: MIT

# Event Logic Engine - Multi-LLM Production Launcher (MODULAR VERSION)

set -e
umask 077
cd "$(dirname "$0")"

for command in python3.11 curl lsof; do
    if ! command -v "$command" >/dev/null 2>&1; then
        echo "ERROR: $command is required. See README.md for installation prerequisites."
        exit 1
    fi
done
export FLASK_SECRET_KEY="${FLASK_SECRET_KEY:-$(python3.11 -c 'import secrets; print(secrets.token_hex(32))')}"

echo "========================================"
echo "  Event Logic Engine - Production 2.0"
echo "  Modular Multi-LLM Collaboration System"
echo "========================================"

# Check for required files
if [ ! -f "main.py" ]; then
    echo "ERROR: main.py not found. Modular version requires main.py."
    echo "Run this script from the event_logic_engine directory."
    exit 1
fi

# Check for system directory structure
if [ ! -d "system" ]; then
    echo "ERROR: system/ directory not found. This appears to be the old monolithic version."
    echo "Please ensure you have the modular structure with system/ directory."
    exit 1
fi

# Ollama is an optional inference service, not an application startup dependency.
# Never terminate an existing Ollama process or compete with its listening socket.
echo "Checking Ollama at http://localhost:11434..."
ollama_ready() {
    curl --noproxy '*' -fsS --connect-timeout 2 --max-time 3 \
        http://localhost:11434/api/tags >/dev/null 2>&1
}
if ollama_ready; then
    echo "✅ Ollama is ready!"
elif ! command -v ollama >/dev/null 2>&1; then
    echo "WARNING: Ollama is unavailable and its executable is not installed or not on PATH."
    echo "ELE will start. Install or open Ollama to use local models."
elif ! command -v lsof >/dev/null 2>&1; then
    echo "WARNING: Cannot verify port 11434 ownership; skipping automatic Ollama startup."
    echo "ELE will start. Open Ollama manually if needed."
elif lsof -nP -iTCP:11434 -sTCP:LISTEN >/dev/null 2>&1; then
    echo "WARNING: Ollama port 11434 is occupied but its API is not responding."
    echo "ELE will start without disturbing the existing listener."
else
    echo "Ollama API is not responding. Starting Ollama in background..."
    ollama serve &
    OLLAMA_PID=$!
    echo "Ollama startup requested (PID: $OLLAMA_PID). ELE will continue without waiting."
fi

# Setup main virtual environment
if [ ! -d "venv" ]; then
    echo "Creating main virtual environment..."
    python3.11 -m venv venv
fi

# Download the pinned Socket.IO client once; subsequent starts use the local asset.
SOCKET_CLIENT="system/web/static/vendor/socket.io.min.js"
if [ ! -s "$SOCKET_CLIENT" ]; then
    mkdir -p "$(dirname "$SOCKET_CLIENT")"
    if curl -fsSL --max-time 30 https://cdn.socket.io/4.5.0/socket.io.min.js -o "$SOCKET_CLIENT.tmp"; then
        mv "$SOCKET_CLIENT.tmp" "$SOCKET_CLIENT"
    else
        rm -f "$SOCKET_CLIENT.tmp"
        echo "WARNING: Socket.IO client download failed; collaboration requires it."
    fi
fi

# Activate main venv
source venv/bin/activate

# Install main requirements
if [ -f "requirements.txt" ]; then
    echo "Installing main dependencies..."
    pip install -r requirements.txt
fi

# -----------------------------------------------
# Setup SearXNG in its OWN isolated virtual environment
# -----------------------------------------------
SEARXNG_DIR="searxng"
SEARXNG_VENV="$SEARXNG_DIR/venv"

if [ -d "$SEARXNG_DIR" ]; then
    # A failed installation may leave a venv directory behind. Retry until
    # installation succeeds, and re-install if the package entry point is absent.
    SEARXNG_PYTHON="$SEARXNG_VENV/bin/python"
    SEARXNG_READY="$SEARXNG_VENV/.ele-install-complete-v2"
    if [ ! -x "$SEARXNG_PYTHON" ]; then
        echo "Creating isolated SearXNG environment..."
        python3.11 -m venv "$SEARXNG_VENV"
    fi
    if [ ! -f "$SEARXNG_READY" ] || [ ! -x "$SEARXNG_VENV/bin/searxng-run" ]; then
        echo "Installing SearXNG dependencies and package..."
        "$SEARXNG_PYTHON" -m pip install --upgrade pip setuptools wheel
        "$SEARXNG_PYTHON" -m pip install -r "$SEARXNG_DIR/requirements.txt"
        "$SEARXNG_PYTHON" -m pip install --no-build-isolation --config-settings editable_mode=compat -e "$SEARXNG_DIR"
        touch "$SEARXNG_READY"
        echo "✅ SearXNG isolated environment ready."
    else
        echo "✅ SearXNG isolated environment already exists at $SEARXNG_VENV/"
    fi
else
    echo "⚠️ Warning: searxng/ directory not found - web search will be disabled"
fi

# Pocket TTS: wait for actual model readiness, not merely an open HTTP port.
POCKET_DIR="services/pocket"
POCKET_VENV="$POCKET_DIR/venv"
POCKET_PID=""
mkdir -p logs
# Reclaim the dedicated Pocket port from stale listeners before starting.
export ELE_LLM_POCKET_PORT=1236
export POCKET_TTS_PORT="$ELE_LLM_POCKET_PORT"
if ! command -v lsof >/dev/null; then
    echo "ERROR: lsof is required to check Pocket port ownership."
    exit 1
fi
# Always restart the dedicated Pocket service so it runs this installation's code.
# Only signal listeners owned by the current user; never use sudo.
pocket_listeners() {
    lsof -nP -t -iTCP:"$ELE_LLM_POCKET_PORT" -sTCP:LISTEN 2>/dev/null | sort -u
}
reclaim_pocket_port() {
    local pids pid owner attempt signal
    pids="$(pocket_listeners)"
    [ -n "$pids" ] || return 0
    echo "Reclaiming Pocket TTS port $ELE_LLM_POCKET_PORT..."
    for signal in TERM KILL; do
        pids="$(pocket_listeners)"
        [ -n "$pids" ] || return 0
        # Validate every listener before signaling any of them.
        for pid in $pids; do
            case "$pid" in ''|*[!0-9]*) echo "ERROR: Invalid listener PID"; return 1 ;; esac
            if [ "$pid" -le 1 ] || [ "$pid" -eq "$$" ]; then
                echo "ERROR: Refusing to terminate protected PID $pid"
                return 1
            fi
            owner="$(ps -p "$pid" -o uid= 2>/dev/null | tr -d '[:space:]')"
            if [ "$owner" != "$(id -u)" ]; then
                echo "ERROR: Pocket listener PID $pid is not owned by this user (or has exited)."
                return 1
            fi
        done
        for pid in $pids; do
            # Recheck that this PID still owns the listening socket.
            if pocket_listeners | grep -Fxq "$pid"; then
                owner="$(ps -p "$pid" -o uid= 2>/dev/null | tr -d '[:space:]')"
                if [ "$owner" != "$(id -u)" ]; then return 1; fi
                echo "Stopping Pocket port listener PID $pid ($signal)"
                kill -s "$signal" "$pid" 2>/dev/null || true
            fi
        done
        for ((attempt=0;attempt<10;attempt++)); do
            if [ -z "$(pocket_listeners)" ]; then
                echo "Pocket port $ELE_LLM_POCKET_PORT released."
                return 0
            fi
            sleep 1
        done
    done
    echo "ERROR: Pocket port $ELE_LLM_POCKET_PORT remains occupied; refusing to start a duplicate service."
    return 1
}
reclaim_pocket_port || exit 1
echo "ELE LLM Pocket port: $ELE_LLM_POCKET_PORT"
pocket_health() { curl --noproxy '*' -fsS --max-time 2 "http://127.0.0.1:$ELE_LLM_POCKET_PORT/health" 2>/dev/null || true; }
health=""
if [ ! -x "$POCKET_VENV/bin/python" ]; then
    python3.11 -m venv "$POCKET_VENV"
fi
if "$POCKET_VENV/bin/python" -m pip install -r "$POCKET_DIR/requirements.txt"; then
    reclaim_pocket_port || exit 1
    "$POCKET_VENV/bin/python" "$POCKET_DIR/server.py" > logs/pocket.log 2>&1 &
    POCKET_PID=$!
    trap 'if [ -n "$POCKET_PID" ]; then kill "$POCKET_PID" 2>/dev/null || true; fi' EXIT
else
    echo "Pocket installation failed; see pip error above."
fi
if [ -n "$POCKET_PID" ] || [[ "$health" == *"ELE-LLM Pocket TTS Local"* ]]; then
    echo "Waiting for Pocket TTS model and voice to be ready..."
    for ((i=0;i<300;i++)); do
        health="$(pocket_health)"
        if [[ "$health" == *'"ready": true'* && "$health" == *"ELE-LLM Pocket TTS Local"* ]]; then
            echo "Pocket TTS ready."
            break
        fi
        if [[ "$health" == *'"status": "failed"'* ]]; then
            echo "Pocket model failed: $health"
            break
        fi
        if [ -n "$POCKET_PID" ] && ! kill -0 "$POCKET_PID" 2>/dev/null; then
            echo "Pocket service exited. See logs/pocket.log."
            break
        fi
        sleep 1
    done
fi
if [[ "$health" != *'"ready": true'* || "$health" != *"ELE-LLM Pocket TTS Local"* ]]; then
    echo "WARNING: Pocket not ready. Health: $health"
    [ ! -f logs/pocket.log ] || tail -n 20 logs/pocket.log
    echo "Chat will remain available; Pocket diagnostics: http://127.0.0.1:$ELE_LLM_POCKET_PORT/health"
fi

# Find available port for main app
PORT=5007
while lsof -ti:$PORT &> /dev/null; do
    PORT=$((PORT+1))
done

echo ""
echo "🚀 Starting Event Logic Engine v2.0 (Modular)"
echo "📊 Dashboard: http://localhost:$PORT"
echo "🤖 Maximum agents: 10"
echo "🏗️  Architecture: Modular System"
if [ -d "$SEARXNG_VENV" ]; then
    echo "🔍 SearXNG: Isolated environment ready (will start on demand)"
else
    echo "🔍 SearXNG: Not configured (web search disabled)"
fi

echo "⏸️  Press Ctrl+C to stop"
echo ""

# Try to open browser
if [ "${ELE_NO_BROWSER:-0}" != 1 ]; then
    if command -v open >/dev/null 2>&1 && [ "$(uname -s)" = Darwin ]; then
        (sleep 2; open "http://localhost:$PORT" 2>/dev/null || true) &
    elif command -v xdg-open >/dev/null 2>&1; then
        (sleep 2; xdg-open "http://localhost:$PORT" 2>/dev/null || true) &
    fi
fi

# Run the modular app
FLASK_PORT=$PORT python3 main.py
