import sqlite3
from contextlib import contextmanager
from typing import Iterator

from .config import DB_PATH, INITIAL_CASH


@contextmanager
def get_conn() -> Iterator[sqlite3.Connection]:
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db() -> None:
    with get_conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS account (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                initial_cash REAL NOT NULL,
                cash REAL NOT NULL,
                current_date TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS positions (
                symbol TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                total_qty INTEGER NOT NULL,
                frozen_qty INTEGER NOT NULL DEFAULT 0,
                avg_cost REAL NOT NULL,
                strategy_id TEXT NOT NULL DEFAULT 'manual',
                stop_loss REAL,
                take_profit REAL,
                last_buy_date TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS trades (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                trade_date TEXT NOT NULL,
                timestamp TEXT NOT NULL,
                symbol TEXT NOT NULL,
                name TEXT NOT NULL,
                side TEXT NOT NULL,
                quantity INTEGER NOT NULL,
                price REAL NOT NULL,
                amount REAL NOT NULL,
                fee REAL NOT NULL,
                realized_pnl REAL DEFAULT 0.0,
                strategy_id TEXT NOT NULL,
                reason TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS equity_history (
                date TEXT PRIMARY KEY,
                total_equity REAL NOT NULL,
                cash REAL NOT NULL,
                market_value REAL NOT NULL,
                return_pct REAL NOT NULL
            );
            """
        )

        row = conn.execute("SELECT id FROM account WHERE id = 1").fetchone()
        if row is None:
            conn.execute(
                "INSERT INTO account (id, initial_cash, cash, current_date, updated_at) VALUES (1, ?, ?, '', datetime('now', 'localtime'))",
                (INITIAL_CASH, INITIAL_CASH),
            )
