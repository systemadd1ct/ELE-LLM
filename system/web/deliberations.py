# Copyright (c) 2026 Michael Trejo
# SPDX-License-Identifier: MIT
"""Durable local archive. Independent of transient vector memory and browser playback."""
import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path


class DeliberationArchive:
    def __init__(self, path):
        self.path = str(path)

    def _connect(self):
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.path, timeout=5)
        db.execute('''CREATE TABLE IF NOT EXISTS deliberations (
            id TEXT PRIMARY KEY, title TEXT NOT NULL, updated TEXT NOT NULL,
            created TEXT NOT NULL, status TEXT NOT NULL, payload TEXT NOT NULL)''')
        db.execute("CREATE TABLE IF NOT EXISTS deleted_deliberations (id TEXT PRIMARY KEY)")
        return db

    def save(self, collab):
        models = {a.id: a.name for a in collab.agents}
        participants = [{'id': a.id, 'model': a.name, 'role': a.config.role,
                         'lead': a.id == collab.team_lead_id} for a in collab.agents]
        turns = [{'agent_id': t.agent_id, 'speaker': models.get(t.agent_id, t.agent_name),
                  'content': t.content, 'timestamp': t.timestamp, 'turn': t.turn_number,
                  'human': t.agent_id == 'human'} for t in collab.thoughts]
        title = ' '.join(collab.problem.split())
        updated = datetime.now(timezone.utc).isoformat()
        payload = {'id': collab.id, 'title': title, 'objective': collab.problem,
                   'created': collab.created_at, 'updated': updated,
                   'status': collab.status.value, 'participants': participants,
                   'turns': turns, 'reason': collab.completion_reason,
                   'rounds': collab.round_count, 'total_turns': collab.total_turns}
        with closing(self._connect()) as db, db:
            db.execute('''INSERT INTO deliberations SELECT ?, ?, ?, ?, ?, ?
                WHERE NOT EXISTS (SELECT 1 FROM deleted_deliberations WHERE id=?)
                ON CONFLICT(id) DO UPDATE SET title=excluded.title, updated=excluded.updated,
                status=excluded.status, payload=excluded.payload''',
                (collab.id, title, updated, collab.created_at, collab.status.value,
                 json.dumps(payload, ensure_ascii=False), collab.id))

    def list(self):
        with closing(self._connect()) as db:
            rows = db.execute('SELECT id,title,created,updated,status FROM deliberations ORDER BY updated DESC').fetchall()
        return [dict(zip(('id','title','created','updated','status'), row)) for row in rows]

    def get(self, session_id):
        with closing(self._connect()) as db:
            row = db.execute('SELECT payload FROM deliberations WHERE id=?', (session_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def delete(self, session_id=None, protected_id=None):
        """Delete archived records atomically; stale snapshots cannot resurrect them."""
        with closing(self._connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            conditions, params = [], []
            if session_id is not None:
                conditions.append('id = ?')
                params.append(session_id)
            if protected_id is not None:
                conditions.append('id != ?')
                params.append(protected_id)
            where = ' WHERE ' + ' AND '.join(conditions) if conditions else ''
            ids = [row[0] for row in db.execute('SELECT id FROM deliberations' + where, params)]
            db.execute('INSERT OR IGNORE INTO deleted_deliberations SELECT id FROM deliberations' + where, params)
            db.execute('DELETE FROM deliberations' + where, params)
            return ids
