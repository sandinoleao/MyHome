"""Banco SQLite do MyHome (um arquivo, por padrão /data/myhome.db)."""
import os
import sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    name TEXT NOT NULL DEFAULT '',
    password_hash TEXT NOT NULL,
    is_admin INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS api_keys (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    key_hash TEXT NOT NULL UNIQUE, -- SHA-256 da chave; a chave em si só é mostrada ao criar
    created_at TEXT NOT NULL,
    last_used_at TEXT
);
CREATE TABLE IF NOT EXISTS rooms (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE,
    position INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS devices (
    id INTEGER PRIMARY KEY,
    topic TEXT NOT NULL UNIQUE,            -- tópico MQTT do Tasmota (ou "http-<ip>" para aparelhos só por HTTP)
    name TEXT NOT NULL DEFAULT '',         -- nome dado no MyHome (vazio: usa o nome do aparelho)
    room_id INTEGER REFERENCES rooms(id) ON DELETE SET NULL,
    hidden INTEGER NOT NULL DEFAULT 0,     -- fora da Visão geral
    ignored INTEGER NOT NULL DEFAULT 0,    -- ignorado: não aparece em lugar nenhum
    source TEXT NOT NULL DEFAULT 'mqtt',   -- mqtt ou http
    http_host TEXT NOT NULL DEFAULT '',
    http_user TEXT NOT NULL DEFAULT '',
    http_password TEXT NOT NULL DEFAULT '',
    info TEXT NOT NULL DEFAULT '{}',       -- JSON: IP, MAC, modelo, firmware, relés, tipo de luz...
    relay_names TEXT NOT NULL DEFAULT '{}',-- JSON: {"1": "Luz da sala"}
    state TEXT NOT NULL DEFAULT '{}',      -- JSON: relés, luz, Wi-Fi e sensores (último valor)
    online INTEGER NOT NULL DEFAULT 0,
    last_seen TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS history (
    device_id INTEGER NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
    at TEXT NOT NULL,                      -- ISO 8601 em UTC
    key TEXT NOT NULL,                     -- "AM2301.Temperature", "ENERGY.Power", "POWER1"...
    value REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS history_device_key_time ON history(device_id, key, at);
CREATE INDEX IF NOT EXISTS history_time ON history(at);
CREATE TABLE IF NOT EXISTS logbook (
    id INTEGER PRIMARY KEY,
    at TEXT NOT NULL,
    device_id INTEGER REFERENCES devices(id) ON DELETE CASCADE,
    user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    text TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS logbook_time ON logbook(at);
CREATE TABLE IF NOT EXISTS schedules (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL DEFAULT '',
    device_id INTEGER NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
    command TEXT NOT NULL,                 -- POWER1, Dimmer, Color...
    value TEXT NOT NULL DEFAULT '',
    time TEXT NOT NULL,                    -- HH:MM no fuso do servidor
    days TEXT NOT NULL DEFAULT '0123456',  -- dias da semana: 0 = segunda ... 6 = domingo
    enabled INTEGER NOT NULL DEFAULT 1,
    last_run TEXT,
    created_at TEXT NOT NULL
);
"""


def connect(path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(path, timeout=10, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


def init(path: str) -> None:
    conn = connect(path)
    try:
        conn.executescript(SCHEMA)
        conn.commit()
    finally:
        conn.close()


def default_path() -> str:
    return os.environ.get("MYHOME_DB") or "/data/myhome.db"
