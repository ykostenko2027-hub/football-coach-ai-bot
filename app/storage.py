import sqlite3
import threading
from abc import ABC, abstractmethod
from pathlib import Path
from app.models import RequestRecord


class BaseStorage(ABC):
    @abstractmethod
    def init_schema(self) -> None:
        pass

    @abstractmethod
    def save_record(self, record: RequestRecord) -> None:
        pass

    @abstractmethod
    def get_record(self, request_id: str) -> RequestRecord | None:
        pass

    @abstractmethod
    def list_records(self, limit: int = 20, client_id: str | None = None) -> list[RequestRecord]:
        pass

    @abstractmethod
    def ping(self) -> bool:
        pass


class SQLiteStorage(BaseStorage):
    def __init__(self, db_path: str) -> None:
        self.db_path = db_path
        self._lock = threading.Lock()
        self._mem_conn: sqlite3.Connection | None = None
        if db_path == ":memory:":
            self._mem_conn = sqlite3.connect(":memory:", check_same_thread=False)
        else:
            path = Path(db_path)
            if path.parent:
                path.parent.mkdir(parents=True, exist_ok=True)
        self.init_schema()

    def _connect(self) -> tuple[sqlite3.Connection, bool]:
        if self._mem_conn is not None:
            return self._mem_conn, False
        conn = sqlite3.connect(self.db_path, timeout=5.0, check_same_thread=False)
        conn.execute("PRAGMA busy_timeout = 5000")
        return conn, True

    def init_schema(self) -> None:
        conn, close_conn = self._connect()
        try:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS coach_requests (
                    request_id TEXT PRIMARY KEY,
                    user_text TEXT NOT NULL,
                    status TEXT NOT NULL,
                    provider TEXT NOT NULL,
                    provider_kind TEXT NOT NULL DEFAULT 'main',
                    model TEXT NOT NULL,
                    latency_ms INTEGER NOT NULL,
                    cached INTEGER NOT NULL DEFAULT 0,
                    result_json TEXT,
                    edited_json TEXT,
                    confirmed INTEGER NOT NULL DEFAULT 0,
                    error_kind TEXT,
                    created_at TEXT NOT NULL,
                    detected_intent TEXT,
                    sources_json TEXT,
                    rag_degraded INTEGER NOT NULL DEFAULT 0,
                    client_id TEXT NOT NULL DEFAULT ''
                )
                """
            )
            for col_def in (
                "provider_kind TEXT NOT NULL DEFAULT 'main'",
                "cached INTEGER NOT NULL DEFAULT 0",
                "edited_json TEXT",
                "confirmed INTEGER NOT NULL DEFAULT 0",
                "detected_intent TEXT",
                "sources_json TEXT",
                "rag_degraded INTEGER NOT NULL DEFAULT 0",
                "client_id TEXT NOT NULL DEFAULT ''",
            ):
                try:
                    conn.execute(f"ALTER TABLE coach_requests ADD COLUMN {col_def}")
                except sqlite3.OperationalError:
                    pass
            conn.commit()
        finally:
            if close_conn:
                conn.close()

    def _row_to_record(self, row: tuple) -> RequestRecord:
        return RequestRecord(
            request_id=row[0],
            user_text=row[1],
            status=row[2],
            provider=row[3],
            provider_kind=row[4],
            model=row[5],
            latency_ms=row[6],
            cached=bool(row[7]),
            result_json=row[8],
            edited_json=row[9],
            confirmed=bool(row[10]),
            error_kind=row[11],
            created_at=row[12],
            detected_intent=row[13] if len(row) > 13 else None,
            sources_json=row[14] if len(row) > 14 else None,
            rag_degraded=bool(row[15]) if len(row) > 15 else False,
            client_id=row[16] if len(row) > 16 and row[16] is not None else "",
        )

    def save_record(self, record: RequestRecord) -> None:
        conn, close_conn = self._connect()
        try:
            conn.execute(
                """
                INSERT OR REPLACE INTO coach_requests (
                    request_id, user_text, status, provider, provider_kind, model,
                    latency_ms, cached, result_json, edited_json, confirmed, error_kind,
                    created_at, detected_intent, sources_json, rag_degraded, client_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record.request_id,
                    record.user_text,
                    record.status,
                    record.provider,
                    record.provider_kind,
                    record.model,
                    record.latency_ms,
                    int(record.cached),
                    record.result_json,
                    record.edited_json,
                    int(record.confirmed),
                    record.error_kind,
                    record.created_at,
                    record.detected_intent,
                    record.sources_json,
                    int(record.rag_degraded),
                    record.client_id,
                ),
            )
            conn.commit()
        finally:
            if close_conn:
                conn.close()

    def get_record(self, request_id: str) -> RequestRecord | None:
        conn, close_conn = self._connect()
        try:
            row = conn.execute(
                """
                SELECT request_id, user_text, status, provider, provider_kind, model,
                       latency_ms, cached, result_json, edited_json, confirmed, error_kind,
                       created_at, detected_intent, sources_json, rag_degraded, client_id
                FROM coach_requests WHERE request_id = ?
                """,
                (request_id,),
            ).fetchone()
            return self._row_to_record(row) if row else None
        finally:
            if close_conn:
                conn.close()

    def list_records(self, limit: int = 20, client_id: str | None = None) -> list[RequestRecord]:
        conn, close_conn = self._connect()
        try:
            if client_id is not None:
                rows = conn.execute(
                    """
                    SELECT request_id, user_text, status, provider, provider_kind, model,
                           latency_ms, cached, result_json, edited_json, confirmed, error_kind,
                           created_at, detected_intent, sources_json, rag_degraded, client_id
                    FROM coach_requests
                    WHERE client_id = ?
                    ORDER BY created_at DESC LIMIT ?
                    """,
                    (client_id, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT request_id, user_text, status, provider, provider_kind, model,
                           latency_ms, cached, result_json, edited_json, confirmed, error_kind,
                           created_at, detected_intent, sources_json, rag_degraded, client_id
                    FROM coach_requests ORDER BY created_at DESC LIMIT ?
                    """,
                    (limit,),
                ).fetchall()
            return [self._row_to_record(r) for r in rows]
        finally:
            if close_conn:
                conn.close()

    def ping(self) -> bool:
        conn, close_conn = self._connect()
        try:
            conn.execute("SELECT 1").fetchone()
            return True
        except Exception:
            return False
        finally:
            if close_conn:
                conn.close()
