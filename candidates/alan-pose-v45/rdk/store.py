"""Isolated candidate database; never points at the production scene database."""
import json
import os
from pathlib import Path
import sqlite3
import threading
import uuid
from contextlib import contextmanager, closing

SCHEMA = '''
CREATE TABLE IF NOT EXISTS profiles(id INTEGER PRIMARY KEY, name TEXT NOT NULL, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS appearances(id INTEGER PRIMARY KEY, profile_id INTEGER NOT NULL REFERENCES profiles(id) ON DELETE CASCADE, feature TEXT NOT NULL, extractor TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS identity_feedback(id INTEGER PRIMARY KEY, profile_id INTEGER REFERENCES profiles(id) ON DELETE SET NULL, feature TEXT NOT NULL, extractor TEXT NOT NULL, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS action_versions(id INTEGER PRIMARY KEY, created REAL NOT NULL, reason TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS action_samples(id INTEGER PRIMARY KEY, label TEXT NOT NULL, frames TEXT NOT NULL, features TEXT NOT NULL, quality REAL NOT NULL, created REAL NOT NULL, model_version TEXT NOT NULL, valid INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS version_samples(version INTEGER NOT NULL REFERENCES action_versions(id), sample_id INTEGER NOT NULL REFERENCES action_samples(id), PRIMARY KEY(version,sample_id));
CREATE TABLE IF NOT EXISTS action_feedback(id INTEGER PRIMARY KEY, label TEXT NOT NULL, features TEXT NOT NULL, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
'''

class Store:
    def __init__(self, path):
        self.path = str(path)
        self.lock = threading.RLock()
        self.db = sqlite3.connect(self.path, timeout=5, check_same_thread=False, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute('PRAGMA foreign_keys=ON')
        self.db.execute('PRAGMA journal_mode=WAL')
        page_size = self.db.execute('PRAGMA page_size').fetchone()[0]
        self.db.execute('PRAGMA max_page_count='+str(128*1024*1024//page_size))
        self.db.execute('PRAGMA journal_size_limit=4194304')
        self.db.executescript(SCHEMA)
        # Additive, transactional migration: V4.5 data and row IDs stay intact.
        with self.transaction() as db:
            additions = {
                'appearances': [('created', 'REAL NOT NULL DEFAULT 0'), ('quality', 'REAL NOT NULL DEFAULT 1'),
                                ('provenance', "TEXT NOT NULL DEFAULT 'v45'"), ('metadata', "TEXT NOT NULL DEFAULT '{}'" )],
                'action_feedback': [('frames', "TEXT NOT NULL DEFAULT '[]'"), ('model_version', "TEXT NOT NULL DEFAULT 'unknown'"),
                                    ('duration', 'REAL NOT NULL DEFAULT 0')],
            }
            for table, columns in additions.items():
                existing = {r[1] for r in db.execute('PRAGMA table_info('+table+')')}
                for name, definition in columns:
                    if name not in existing:
                        db.execute('ALTER TABLE '+table+' ADD COLUMN '+name+' '+definition)
            db.execute('CREATE INDEX IF NOT EXISTS appearances_profile ON appearances(profile_id,extractor)')
            db.execute('CREATE INDEX IF NOT EXISTS action_feedback_label_time ON action_feedback(label,created)')
            maximum=db.execute('SELECT COALESCE(MAX(id),0) FROM profiles').fetchone()[0]
            previous=db.execute("SELECT value FROM settings WHERE key='profile_id_sequence'").fetchone()
            sequence=max(maximum,int(previous[0]) if previous else 0)
            db.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('profile_id_sequence',?)",(str(sequence),))
            current_version = db.execute('PRAGMA user_version').fetchone()[0]
            if current_version < 2: db.execute('PRAGMA user_version=2')
        self.db.commit()

    @contextmanager
    def transaction(self):
        with self.lock:
            name = 'store_' + uuid.uuid4().hex
            self.db.execute('SAVEPOINT ' + name)
            try:
                yield self.db
                self.db.execute('RELEASE SAVEPOINT ' + name)
            except Exception:
                self.db.execute('ROLLBACK TO SAVEPOINT ' + name)
                self.db.execute('RELEASE SAVEPOINT ' + name)
                raise

    def rows(self, sql, args=()):
        with self.lock:
            return list(self.db.execute(sql, args))

    def schema(self):
        return '\n'.join(row[0]+';' for row in self.rows("SELECT sql FROM sqlite_master WHERE sql IS NOT NULL ORDER BY name"))

    def backup(self, destination):
        """SQLite online backup includes WAL commits; never copies live files piecemeal."""
        destination = Path(destination)
        descriptor = os.open(destination, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(descriptor)
        try:
            with self.lock, closing(sqlite3.connect(str(destination))) as target:
                self.db.backup(target)
                if target.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                    raise ValueError('backup integrity check failed')
                if target.execute('PRAGMA foreign_key_check').fetchone() is not None:
                    raise ValueError('backup foreign key check failed')
        except Exception:
            destination.unlink(missing_ok=True)
            raise
        return str(destination)

    @staticmethod
    def restore_copy(source, destination):
        """Restore into a NEW file only. Live database replacement requires stopped service."""
        source, destination = Path(source), Path(destination)
        if not source.is_file(): raise ValueError('backup does not exist')
        descriptor = os.open(destination, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(descriptor)
        try:
            uri = source.resolve().as_uri() + '?mode=ro'
            with closing(sqlite3.connect(uri, uri=True)) as original, closing(sqlite3.connect(str(destination))) as target:
                if original.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                    raise ValueError('backup integrity check failed')
                if original.execute('PRAGMA foreign_key_check').fetchone() is not None:
                    raise ValueError('backup foreign key check failed')
                original.backup(target)
                if target.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                    raise ValueError('restore integrity check failed')
        except Exception:
            destination.unlink(missing_ok=True)
            raise
        return str(destination)

    def close(self):
        with self.lock:
            self.db.close()

def dumps(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(',', ':'))
