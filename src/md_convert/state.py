"""Registro delle conversioni: hash del sorgente -> output prodotti.

L'hash del contenuto e' il segnale autorevole (i mtime non sono affidabili su
iCloud/Downloads), cosi' un rilancio salta i file gia' convertiti salvo --force.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS converted (
    source_hash  TEXT PRIMARY KEY,
    source_path  TEXT NOT NULL,
    out_path     TEXT,
    vault_path   TEXT,
    engine       TEXT,
    converted_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_source_path ON converted(source_path);
"""


@dataclass
class Record:
    source_hash: str
    source_path: str
    out_path: str | None
    vault_path: str | None
    engine: str | None
    converted_at: str


class StateStore:
    def __init__(self, db_path: Path):
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(db_path)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    def get(self, source_hash: str) -> Record | None:
        row = self.conn.execute(
            "SELECT * FROM converted WHERE source_hash = ?", (source_hash,)
        ).fetchone()
        return Record(**dict(row)) if row else None

    def put(
        self,
        source_hash: str,
        source_path: Path,
        out_path: Path | None,
        vault_path: Path | None,
        engine: str,
    ) -> None:
        self.conn.execute(
            "INSERT OR REPLACE INTO converted VALUES (?, ?, ?, ?, ?, ?)",
            (
                source_hash,
                str(source_path),
                str(out_path) if out_path else None,
                str(vault_path) if vault_path else None,
                engine,
                datetime.now().isoformat(timespec="seconds"),
            ),
        )
        self.conn.commit()

    def count(self) -> int:
        return self.conn.execute("SELECT COUNT(*) FROM converted").fetchone()[0]

    def close(self) -> None:
        self.conn.close()
