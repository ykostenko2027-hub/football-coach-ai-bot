import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from app.models import AppError


class BudgetTracker:
    def __init__(self, limit_usd: float, storage_file: str) -> None:
        self.limit_usd = limit_usd
        self.storage_path = Path(storage_file)
        self.storage_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def _today(self) -> str:
        return datetime.now(timezone.utc).strftime("%Y-%m-%d")

    def _read_spent_unlocked(self) -> float:
        if not self.storage_path.exists():
            return 0.0
        try:
            data = json.loads(self.storage_path.read_text(encoding="utf-8"))
        except Exception:
            return 0.0
        if data.get("date") != self._today():
            return 0.0
        return float(data.get("spent_usd", 0.0))

    def get_spent(self) -> float:
        with self._lock:
            return self._read_spent_unlocked()

    def record_cost(self, cost_usd: float) -> None:
        if cost_usd <= 0:
            return
        with self._lock:
            total = round(self._read_spent_unlocked() + cost_usd, 6)
            payload = json.dumps({"date": self._today(), "spent_usd": total})
            tmp_path = self.storage_path.with_suffix(f"{self.storage_path.suffix}.tmp")
            tmp_path.write_text(payload, encoding="utf-8")
            os.replace(tmp_path, self.storage_path)

    def check_budget(self) -> None:
        spent = self.get_spent()
        if spent >= self.limit_usd:
            raise AppError(
                kind="budget",
                message=f"Daily budget exceeded: ${spent:.4f} of ${self.limit_usd:.2f}",
                retryable=False,
                status_code=429,
            )
