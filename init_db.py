#!/usr/bin/env python3
# Copyright (c) 2026 Michael Trejo
# SPDX-License-Identifier: MIT
"""
Database initialization script for Event Logic Engine
"""
import os
import sqlite3
from datetime import datetime

def init_database():
    """Initialize SQLite database with required tables"""
    
    # Ensure instance directory exists
    os.makedirs('instance', exist_ok=True)
    
    # Database path
    db_path = os.path.join('instance', 'database.db')
    
    # Connect to database (creates it if it doesn't exist)
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    
    # Enable foreign keys
    cursor.execute('PRAGMA foreign_keys = ON')
    
    # Create models table
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS models (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT UNIQUE NOT NULL,
        ollama_name TEXT,
        size_gb REAL,
        parameters INTEGER,
        context_window INTEGER,
        downloaded BOOLEAN DEFAULT 0,
        last_used TIMESTAMP,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    ''')
    
    # Create personas table
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS personas (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        system_prompt TEXT,
        temperature REAL DEFAULT 0.7,
        top_p REAL DEFAULT 0.9,
        context_length INTEGER DEFAULT 4096,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    ''')
    
    # Create teams table
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS teams (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        turn_order TEXT,  -- JSON array of model IDs
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    ''')
    
    # Create conversations table
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS conversations (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        title TEXT,
        problem TEXT,
        start_time TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        end_time TIMESTAMP,
        thoughts TEXT,  -- JSON array of thought objects
        archived BOOLEAN DEFAULT 0
    )
    ''')
    
    # Create thoughts table
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS thoughts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        conversation_id INTEGER,
        model_name TEXT,
        content TEXT,
        role TEXT CHECK(role IN ('user', 'assistant', 'system')),
        timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        metadata TEXT,  -- JSON metadata
        FOREIGN KEY (conversation_id) REFERENCES conversations(id) ON DELETE CASCADE
    )
    ''')
    
    # Create settings table
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS settings (
        key TEXT PRIMARY KEY,
        value TEXT,
        description TEXT,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    ''')
    
    # Insert default settings
    default_settings = [
        ('ui_theme', 'dark', 'Default UI theme (dark/light)'),
        ('auto_advance', 'false', 'Auto-advance to next turn'),
        ('stream_speed', 'medium', 'Streaming speed (slow/medium/fast)'),
        ('auto_save', 'true', 'Auto-save conversations'),
        ('max_history', '100', 'Maximum conversation history items'),
        ('default_temperature', '0.7', 'Default temperature for models'),
        ('default_top_p', '0.9', 'Default top-p for models'),
    ]
    
    cursor.executemany('''
    INSERT OR REPLACE INTO settings (key, value, description)
    VALUES (?, ?, ?)
    ''', default_settings)
    
    # Insert some default personas
    default_personas = [
        ('Analyst', 'You are a logical analyst. Break down problems systematically, consider all angles, and provide structured reasoning.', 0.3, 0.9),
        ('Creative', 'You are a creative thinker. Generate novel ideas, make unexpected connections, and think outside the box.', 0.9, 0.95),
        ('Critic', 'You are a critical reviewer. Identify flaws, weaknesses, and potential issues in reasoning or solutions.', 0.2, 0.85),
        ('Synthesizer', 'You are a synthesis expert. Combine different perspectives, find common ground, and create integrated solutions.', 0.5, 0.9),
        ('Optimizer', 'You are an optimization specialist. Look for efficiency improvements, better approaches, and refined solutions.', 0.4, 0.85),
    ]
    
    for name, prompt, temp, top_p in default_personas:
        cursor.execute('''
        INSERT OR IGNORE INTO personas (name, system_prompt, temperature, top_p)
        VALUES (?, ?, ?, ?)
        ''', (name, prompt, temp, top_p))
    
    # Create indexes for better performance
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_thoughts_conversation ON thoughts(conversation_id)')
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_thoughts_timestamp ON thoughts(timestamp)')
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_models_downloaded ON models(downloaded)')
    
    # Commit changes and close connection
    conn.commit()
    conn.close()
    
    print(f"Database initialized at {db_path}")
    print("Tables created: models, personas, teams, conversations, thoughts, settings")
    print(f"Default personas added: {len(default_personas)}")
    print(f"Default settings added: {len(default_settings)}")

if __name__ == '__main__':
    init_database()
