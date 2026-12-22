"""Postgres access (Neon). DATABASE_URL comes from the environment or the .env file."""
import contextlib, os
from pathlib import Path
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

def database_url():
    if os.getenv("DATABASE_URL"): return os.getenv("DATABASE_URL")
    file = Path(__file__).parent / ".env"
    for line in file.read_text(encoding="utf-8-sig").splitlines() if file.exists() else []:
        key, _, value = line.partition("=")
        if key.strip() == "DATABASE_URL": return value.strip().strip("\"'")
    raise RuntimeError("DATABASE_URL is missing: add it to the .env file")

_pool = None
def pool():
    global _pool
    if _pool is None:
        _pool = ConnectionPool(database_url(), min_size=1, max_size=5, check=ConnectionPool.check_connection,
                               kwargs={"row_factory": dict_row, "autocommit": True}, open=True)
    return _pool

def run(sql, args=()):
    """Run one statement, return all rows."""
    with pool().connection() as c:
        cur = c.execute(sql, args)
        return cur.fetchall() if cur.description else []

def one(sql, args=()):
    rows = run(sql, args)
    return rows[0] if rows else None

@contextlib.contextmanager
def tx():
    """All statements inside succeed together, or none does."""
    with pool().connection() as c, c.transaction():
        yield c

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
  id SERIAL PRIMARY KEY, email TEXT UNIQUE, password_hash TEXT, profile JSONB NOT NULL);
CREATE TABLE IF NOT EXISTS tokens (
  token_hash TEXT PRIMARY KEY, user_id INT NOT NULL REFERENCES users(id) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS carts (
  user_id INT NOT NULL REFERENCES users(id) ON DELETE CASCADE, dish_id TEXT NOT NULL, quantity INT NOT NULL,
  PRIMARY KEY (user_id, dish_id));
CREATE TABLE IF NOT EXISTS confirmations (
  id TEXT PRIMARY KEY, user_id INT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  cart TEXT NOT NULL, expires DOUBLE PRECISION NOT NULL);
CREATE TABLE IF NOT EXISTS orders (
  id TEXT PRIMARY KEY, user_id INT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  cart JSONB NOT NULL, placed DOUBLE PRECISION NOT NULL, cancelled BOOLEAN NOT NULL DEFAULT FALSE);
"""
def init():
    with pool().connection() as c:
        c.execute(SCHEMA)