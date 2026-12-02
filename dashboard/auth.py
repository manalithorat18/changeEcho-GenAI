"""Local account storage and server-side session helpers for the dashboard."""

from __future__ import annotations

import hashlib
import hmac
import os
import re
import secrets
import sqlite3
import time
import uuid
import threading
from pathlib import Path
from typing import Dict, Optional


SESSION_COOKIE_NAME = "changeecho_session"
PASSWORD_ITERATIONS = 600_000
SESSION_DURATION_SECONDS = 12 * 60 * 60
REMEMBERED_SESSION_SECONDS = 30 * 24 * 60 * 60
EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_initialized_databases = set()
_initialization_lock = threading.Lock()


class AccountAlreadyExists(ValueError):
    """An account already uses the supplied email address."""


def _database_path() -> Path:
    configured_path = os.environ.get("CHANGEECHO_AUTH_DB_PATH")
    return Path(configured_path).expanduser() if configured_path else Path.home() / ".changeecho" / "auth.sqlite3"


def _connect() -> sqlite3.Connection:
    path = _database_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 10000")
    return connection


def _initialize_database() -> None:
    path = str(_database_path().resolve())
    if path in _initialized_databases:
        return
    with _initialization_lock:
        if path in _initialized_databases:
            return
        with _connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS users (
                    user_id TEXT PRIMARY KEY,
                    email TEXT NOT NULL UNIQUE COLLATE NOCASE,
                    password_salt TEXT NOT NULL,
                    password_hash TEXT NOT NULL,
                    created_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS sessions (
                    token_hash TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
                    expires_at INTEGER NOT NULL,
                    created_at INTEGER NOT NULL
                );
                CREATE INDEX IF NOT EXISTS sessions_expiry_idx ON sessions(expires_at);
                """
            )
        _initialized_databases.add(path)


def normalize_email(email: str) -> str:
    normalized = email.strip().lower()
    if len(normalized) > 254 or not EMAIL_PATTERN.fullmatch(normalized):
        raise ValueError("Enter a valid email address.")
    return normalized


def validate_password(password: str) -> None:
    if len(password) < 8:
        raise ValueError("Password must be at least 8 characters.")
    if len(password) > 128:
        raise ValueError("Password must be 128 characters or fewer.")


def _password_digest(password: str, salt: bytes) -> str:
    return hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt,
        PASSWORD_ITERATIONS,
    ).hex()


def _token_digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _create_session(connection: sqlite3.Connection, user_id: str, remember: bool) -> str:
    raw_token = secrets.token_urlsafe(32)
    now = int(time.time())
    lifetime = REMEMBERED_SESSION_SECONDS if remember else SESSION_DURATION_SECONDS
    connection.execute(
        "INSERT INTO sessions (token_hash, user_id, expires_at, created_at) VALUES (?, ?, ?, ?)",
        (_token_digest(raw_token), user_id, now + lifetime, now),
    )
    return raw_token


def register(email: str, password: str, remember: bool = False) -> tuple[Dict[str, str], str, int]:
    normalized = normalize_email(email)
    validate_password(password)
    salt = secrets.token_bytes(16)
    password_hash = _password_digest(password, salt)
    user_id = uuid.uuid4().hex
    now = int(time.time())
    _initialize_database()

    try:
        with _connect() as connection:
            connection.execute(
                "INSERT INTO users (user_id, email, password_salt, password_hash, created_at) VALUES (?, ?, ?, ?, ?)",
                (user_id, normalized, salt.hex(), password_hash, now),
            )
            raw_token = _create_session(connection, user_id, remember)
    except sqlite3.IntegrityError as exc:
        raise AccountAlreadyExists("An account with this email already exists. Sign in instead.") from exc

    lifetime = REMEMBERED_SESSION_SECONDS if remember else SESSION_DURATION_SECONDS
    return {"user_id": user_id, "email": normalized}, raw_token, lifetime


def authenticate(email: str, password: str, remember: bool = False) -> Optional[tuple[Dict[str, str], str, int]]:
    normalized = normalize_email(email)
    if len(password) < 8 or len(password) > 128:
        return None
    _initialize_database()
    with _connect() as connection:
        user = connection.execute(
            "SELECT user_id, email, password_salt, password_hash FROM users WHERE email = ?",
            (normalized,),
        ).fetchone()
        if user is None:
            return None

        candidate_hash = _password_digest(password, bytes.fromhex(user["password_salt"]))
        if not hmac.compare_digest(candidate_hash, user["password_hash"]):
            return None
        raw_token = _create_session(connection, user["user_id"], remember)

    lifetime = REMEMBERED_SESSION_SECONDS if remember else SESSION_DURATION_SECONDS
    return {"user_id": user["user_id"], "email": user["email"]}, raw_token, lifetime


def get_user_for_session(token: Optional[str]) -> Optional[Dict[str, str]]:
    if not token or len(token) > 256:
        return None
    _initialize_database()
    now = int(time.time())
    with _connect() as connection:
        connection.execute("DELETE FROM sessions WHERE expires_at <= ?", (now,))
        row = connection.execute(
            """
            SELECT users.user_id, users.email
            FROM sessions
            JOIN users ON users.user_id = sessions.user_id
            WHERE sessions.token_hash = ? AND sessions.expires_at > ?
            """,
            (_token_digest(token), now),
        ).fetchone()
    return {"user_id": row["user_id"], "email": row["email"]} if row else None


def revoke_session(token: Optional[str]) -> None:
    if not token or len(token) > 256:
        return
    _initialize_database()
    with _connect() as connection:
        connection.execute("DELETE FROM sessions WHERE token_hash = ?", (_token_digest(token),))
