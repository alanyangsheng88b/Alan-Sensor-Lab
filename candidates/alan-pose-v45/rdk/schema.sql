-- V4.6 additive migration reference; runtime migrations live in store.py.
CREATE TABLE action_feedback(id INTEGER PRIMARY KEY, label TEXT NOT NULL, features TEXT NOT NULL, created REAL NOT NULL, frames TEXT NOT NULL DEFAULT '[]', model_version TEXT NOT NULL DEFAULT 'unknown', duration REAL NOT NULL DEFAULT 0);
CREATE INDEX action_feedback_label_time ON action_feedback(label,created);
CREATE TABLE action_samples(id INTEGER PRIMARY KEY, label TEXT NOT NULL, frames TEXT NOT NULL, features TEXT NOT NULL, quality REAL NOT NULL, created REAL NOT NULL, model_version TEXT NOT NULL, valid INTEGER NOT NULL DEFAULT 1);
CREATE TABLE action_versions(id INTEGER PRIMARY KEY, created REAL NOT NULL, reason TEXT NOT NULL);
CREATE TABLE appearances(id INTEGER PRIMARY KEY, profile_id INTEGER NOT NULL REFERENCES profiles(id) ON DELETE CASCADE, feature TEXT NOT NULL, extractor TEXT NOT NULL, created REAL NOT NULL DEFAULT 0, quality REAL NOT NULL DEFAULT 1, provenance TEXT NOT NULL DEFAULT 'v45', metadata TEXT NOT NULL DEFAULT '{}');
CREATE INDEX appearances_profile ON appearances(profile_id,extractor);
CREATE TABLE identity_feedback(id INTEGER PRIMARY KEY, profile_id INTEGER REFERENCES profiles(id) ON DELETE SET NULL, feature TEXT NOT NULL, extractor TEXT NOT NULL, created REAL NOT NULL);
CREATE TABLE profiles(id INTEGER PRIMARY KEY, name TEXT NOT NULL, created REAL NOT NULL);
CREATE TABLE settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE version_samples(version INTEGER NOT NULL REFERENCES action_versions(id), sample_id INTEGER NOT NULL REFERENCES action_samples(id), PRIMARY KEY(version,sample_id));
CREATE TABLE IF NOT EXISTS control_requests(session TEXT NOT NULL, id TEXT NOT NULL, digest TEXT NOT NULL, response TEXT NOT NULL, created REAL NOT NULL, PRIMARY KEY(session,id));
-- Reliable request acceptance and durable final-result ledger (service.py).
CREATE TABLE IF NOT EXISTS reliable_jobs(id TEXT PRIMARY KEY,digest TEXT NOT NULL,payload TEXT NOT NULL,target TEXT,response TEXT NOT NULL,done INTEGER NOT NULL,created REAL NOT NULL,updated REAL NOT NULL);
