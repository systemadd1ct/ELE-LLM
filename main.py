#!/usr/bin/env python3
# Copyright (c) 2026 Michael Trejo
# SPDX-License-Identifier: MIT
"""
ELE - Multi-LLM Collaboration Platform

Usage:
    python main.py [--port PORT] [--debug]
"""
import os
import sys
import logging
import argparse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[logging.StreamHandler(sys.stdout)]
)

logger = logging.getLogger(__name__)


def main():
    parser = argparse.ArgumentParser(description='ELE - Multi-LLM Collaboration Platform')
    parser.add_argument('--port', type=int, default=int(os.environ.get("FLASK_PORT", "5007")), help='Port to run the server on (default: 5007)')
    parser.add_argument('--debug', action='store_true', help='Enable debug mode')
    parser.add_argument('--host', type=str, default='127.0.0.1', help='Host to bind to (default: 127.0.0.1)')
    
    args = parser.parse_args()
    
    print("""
    ╔══════════════════════════════════════════════════════════════╗
    ║                           ELE                                ║
    ║            Multi-LLM Collaboration Platform                  ║
    ╚══════════════════════════════════════════════════════════════╝
    """)
    
    from system.web.app import ELEWebApp
    
    app = ELEWebApp()
    app.run(host=args.host, port=args.port, debug=args.debug)


if __name__ == '__main__':
    main()