"""
Storage layer (SQLite): accounts, saved briefings, share links, watchlist,
usage limits, research cache and a run log.

Everything lives in one file (briefer.db next to this script, or the path in the
BRIEFER_DB environment variable).

IMPORTANT: this is a file on the server's disk. On hosts with a temporary disk
(for example Streamlit Community Cloud) it is wiped when the app restarts or is
redeployed. For a real public launch, keep the database on a host with a
persistent disk, or move these functions to a hosted database. This is the only
file that would need to change.
"""

import contextlib
import datetime
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import time

DB_PATH = os.environ.get("BRIEFER_DB") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "briefer.db")
MAX_WATCHES_PER_USER = 3
# Daily limits in "units" (a Quick briefing = 1, Standard = 2, Deep dive = 3, +1 for fact-check).
# The web app and the digest script both use these.
USER_DAILY_LIMIT = 40        # per signed-in account per day
GLOBAL_DAILY_LIMIT = 400     # everyone together per day (protects your credits)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    username TEXT PRIMARY KEY, salt BLOB NOT NULL, hash BLOB NOT NULL, created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS login_fail (username TEXT NOT NULL, ts REAL NOT NULL);
CREATE TABLE IF NOT EXISTS briefings (
    id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT NOT NULL, title TEXT NOT NULL,
    created TEXT NOT NULL, data TEXT NOT NULL, share_token TEXT UNIQUE);
CREATE INDEX IF NOT EXISTS idx_briefings_user ON briefings(username, id DESC);
CREATE TABLE IF NOT EXISTS watchlist (
    id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT NOT NULL, topic TEXT NOT NULL,
    email TEXT NOT NULL DEFAULT '', depth TEXT NOT NULL, language TEXT NOT NULL,
    last_run TEXT, active INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS usage (
    key TEXT NOT NULL, day TEXT NOT NULL, units INTEGER NOT NULL, PRIMARY KEY (key, day));
CREATE TABLE IF NOT EXISTS cache (key TEXT PRIMARY KEY, created REAL NOT NULL, payload TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, username TEXT NOT NULL, mode TEXT, depth TEXT,
    units INTEGER, searches INTEGER, input_tokens INTEGER, output_tokens INTEGER, seconds REAL,
    cache_hit INTEGER, cost REAL, ok INTEGER, error TEXT);
"""


@contextlib.contextmanager
def _db():
    conn = sqlite3.connect(DB_PATH, timeout=15, isolation_level=None)  # autocommit; transactions are explicit
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        yield conn
    finally:
        conn.close()


def init():
    with _db() as c:
        c.executescript(_SCHEMA)


init()


def _now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _today():
    return datetime.datetime.now(datetime.timezone.utc).date().isoformat()


# ---------------------------------------------------------------------------
# Accounts
# ---------------------------------------------------------------------------
_USER_RE = re.compile(r"^[a-z0-9_.-]{3,30}$")


def _hash(password, salt):
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2 ** 14, r=8, p=1, dklen=32)


def create_user(username, password):
    """Returns (ok, username_or_message)."""
    u = (username or "").strip().lower()
    if not _USER_RE.match(u):
        return False, "Username must be 3-30 characters: letters, numbers, dot, dash or underscore."
    if not 8 <= len(password or "") <= 200:
        return False, "Password must be 8 to 200 characters."
    salt = os.urandom(16)
    try:
        with _db() as c:
            c.execute("INSERT INTO users(username, salt, hash, created) VALUES (?,?,?,?)",
                      (u, salt, _hash(password, salt), _now()))
    except sqlite3.IntegrityError:
        return False, "That username is taken."
    return True, u


def verify_user(username, password):
    """Returns (ok, username_or_message). Locks a username for 15 minutes after 5 failures."""
    u = (username or "").strip().lower()
    password = (password or "")[:200]
    with _db() as c:
        c.execute("DELETE FROM login_fail WHERE ts < ?", (time.time() - 900,))
        fails = c.execute("SELECT COUNT(*) FROM login_fail WHERE username=?", (u,)).fetchone()[0]
        if fails >= 5:
            return False, "Too many failed attempts. Try again in 15 minutes."
        row = c.execute("SELECT salt, hash FROM users WHERE username=?", (u,)).fetchone()
        salt = row["salt"] if row else b"\0" * 16          # same work whether or not the user exists
        digest = _hash(password, salt)
        if row is None or not hmac.compare_digest(digest, row["hash"]):
            c.execute("INSERT INTO login_fail(username, ts) VALUES (?,?)", (u, time.time()))
            return False, "Wrong username or password."
        c.execute("DELETE FROM login_fail WHERE username=?", (u,))
        return True, u


# ---------------------------------------------------------------------------
# Saved briefings and share links
# ---------------------------------------------------------------------------
def save_briefing(username, result):
    with _db() as c:
        cur = c.execute("INSERT INTO briefings(username, title, created, data) VALUES (?,?,?,?)",
                        (username, result["title"], _now(), json.dumps(result)))
        return cur.lastrowid


def list_briefings(username, limit=20):
    with _db() as c:
        rows = c.execute("SELECT id, title, created FROM briefings WHERE username=? ORDER BY id DESC LIMIT ?",
                         (username, limit)).fetchall()
    return [dict(r) for r in rows]


def load_briefing(username, briefing_id):
    with _db() as c:
        row = c.execute("SELECT data FROM briefings WHERE id=? AND username=?", (briefing_id, username)).fetchone()
    return json.loads(row["data"]) if row else None


def delete_briefing(username, briefing_id):
    with _db() as c:
        c.execute("DELETE FROM briefings WHERE id=? AND username=?", (briefing_id, username))


_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{10,64}$")


def get_share_token(username, briefing_id):
    with _db() as c:
        row = c.execute("SELECT share_token FROM briefings WHERE id=? AND username=?",
                        (briefing_id, username)).fetchone()
    return row["share_token"] if row else None


def set_share(username, briefing_id, enabled):
    """Turn the public link on or off. Returns the token (or None when off)."""
    token = secrets.token_urlsafe(16) if enabled else None
    with _db() as c:
        c.execute("UPDATE briefings SET share_token=? WHERE id=? AND username=?", (token, briefing_id, username))
    return get_share_token(username, briefing_id)


def get_shared(token):
    """Public view of a shared briefing: only what the reader needs (no notes, no owner)."""
    if not token or not _TOKEN_RE.match(token):
        return None
    with _db() as c:
        row = c.execute("SELECT title, created, data FROM briefings WHERE share_token=?", (token,)).fetchone()
    if not row:
        return None
    data = json.loads(row["data"])
    return {
        "title": row["title"], "created": row["created"], "body": data["body"],
        "sources_md": data["sources_md"], "checks": data.get("checks", []),
    }


# ---------------------------------------------------------------------------
# Watchlist
# ---------------------------------------------------------------------------
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def add_watch(username, topic, email, depth, language):
    topic, email = (topic or "").strip(), (email or "").strip()
    if not topic or len(topic) > 200:
        return False, "Enter a topic (up to 200 characters)."
    if email and not (_EMAIL_RE.match(email) and len(email) <= 120):
        return False, "That email address doesn't look right."
    with _db() as c:
        count = c.execute("SELECT COUNT(*) FROM watchlist WHERE username=? AND active=1", (username,)).fetchone()[0]
        if count >= MAX_WATCHES_PER_USER:
            return False, f"You can follow up to {MAX_WATCHES_PER_USER} topics."
        c.execute("INSERT INTO watchlist(username, topic, email, depth, language) VALUES (?,?,?,?,?)",
                  (username, topic, email, depth, language))
    return True, "Added."


def list_watches(username):
    with _db() as c:
        rows = c.execute("SELECT * FROM watchlist WHERE username=? AND active=1 ORDER BY id", (username,)).fetchall()
    return [dict(r) for r in rows]


def delete_watch(username, watch_id):
    with _db() as c:
        c.execute("UPDATE watchlist SET active=0 WHERE id=? AND username=?", (watch_id, username))


def due_watches(days=7, force=False):
    cutoff = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")
    with _db() as c:
        if force:
            rows = c.execute("SELECT * FROM watchlist WHERE active=1 ORDER BY id").fetchall()
        else:
            rows = c.execute("SELECT * FROM watchlist WHERE active=1 AND (last_run IS NULL OR last_run < ?) ORDER BY id",
                             (cutoff,)).fetchall()
    return [dict(r) for r in rows]


def mark_watch_run(watch_id):
    with _db() as c:
        c.execute("UPDATE watchlist SET last_run=? WHERE id=?", (_now(), watch_id))


# ---------------------------------------------------------------------------
# Usage limits (stored on disk, so they survive restarts)
# ---------------------------------------------------------------------------
def check_and_charge(limits, units):
    """limits = [(key, daily_limit), ...]. Charges `units` to every key only if ALL stay within
    their limit. Returns (True, None) or (False, key_that_is_full)."""
    day = _today()
    with _db() as c:
        c.execute("BEGIN IMMEDIATE")
        try:
            for key, limit in limits:
                row = c.execute("SELECT units FROM usage WHERE key=? AND day=?", (key, day)).fetchone()
                if (row["units"] if row else 0) + units > limit:
                    c.execute("ROLLBACK")
                    return False, key
            for key, _ in limits:
                c.execute(
                    "INSERT INTO usage(key, day, units) VALUES (?,?,?) "
                    "ON CONFLICT(key, day) DO UPDATE SET units = units + ?", (key, day, units, units))
            c.execute("COMMIT")
            return True, None
        except Exception:
            c.execute("ROLLBACK")
            raise


def units_today(key):
    with _db() as c:
        row = c.execute("SELECT units FROM usage WHERE key=? AND day=?", (key, _today())).fetchone()
    return row["units"] if row else 0


# ---------------------------------------------------------------------------
# Research cache
# ---------------------------------------------------------------------------
def cache_get(key, ttl_seconds):
    """Returns the cached payload plus an 'age' in seconds, or None."""
    with _db() as c:
        row = c.execute("SELECT created, payload FROM cache WHERE key=?", (key,)).fetchone()
    if not row:
        return None
    age = time.time() - row["created"]
    if age > ttl_seconds:
        return None
    payload = json.loads(row["payload"])
    payload["age"] = int(age)
    return payload


def cache_put(key, payload):
    with _db() as c:
        c.execute("DELETE FROM cache WHERE created < ?", (time.time() - 2 * 86400,))
        c.execute("INSERT OR REPLACE INTO cache(key, created, payload) VALUES (?,?,?)",
                  (key, time.time(), json.dumps(payload)))


# ---------------------------------------------------------------------------
# Run log and stats
# ---------------------------------------------------------------------------
def log_run(username, mode, depth, units, usage, seconds, cache_hit, ok, error=""):
    usage = usage or {}
    cost = (usage.get("cost") or {}).get("total", 0)
    with _db() as c:
        c.execute(
            "INSERT INTO runs(ts, username, mode, depth, units, searches, input_tokens, output_tokens, seconds,"
            " cache_hit, cost, ok, error) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (_now(), username, mode, depth, units, usage.get("searches", 0), usage.get("input_tokens", 0),
             usage.get("output_tokens", 0), round(seconds, 1), int(bool(cache_hit)), cost, int(bool(ok)),
             (error or "")[:300]))


def stats_today():
    day = _today()
    with _db() as c:
        row = c.execute(
            "SELECT COUNT(*) AS runs, COALESCE(SUM(ok),0) AS ok, COALESCE(SUM(units),0) AS units,"
            " COALESCE(SUM(searches),0) AS searches, COALESCE(SUM(input_tokens),0) AS input_tokens,"
            " COALESCE(SUM(output_tokens),0) AS output_tokens, COALESCE(AVG(seconds),0) AS avg_seconds,"
            " COALESCE(SUM(cache_hit),0) AS cache_hits, COALESCE(SUM(cost),0) AS cost"
            " FROM runs WHERE substr(ts,1,10)=?", (day,)).fetchone()
    return dict(row)


def recent_runs(limit=15):
    with _db() as c:
        rows = c.execute("SELECT ts, username, mode, depth, units, searches, seconds, cache_hit, cost, ok "
                         "FROM runs ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]