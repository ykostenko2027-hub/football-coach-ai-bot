from collections import OrderedDict
import hashlib
import json
import threading
import time
from typing import Any


class TTLCache:
    def __init__(self, ttl_s: int = 300, max_size: int = 512) -> None:
        self.ttl_s = ttl_s
        self.max_size = max(1, max_size)
        self._store: OrderedDict[str, tuple[float, Any]] = OrderedDict()
        self._lock = threading.Lock()

    @staticmethod
    def build_key(
        model: str,
        prompt_version: str,
        schema: str,
        user_text: str,
        temperature: float = 0.2,
        owner_id: str = "default",
    ) -> str:
        payload = json.dumps(
            {
                "model": model,
                "prompt_version": prompt_version,
                "schema": schema,
                "user_text": user_text.strip(),
                "temperature": temperature,
                "owner_id": owner_id,
            },
            sort_keys=True,
            ensure_ascii=False,
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def get(self, key: str) -> Any | None:
        if self.ttl_s <= 0:
            return None
        with self._lock:
            entry = self._store.get(key)
            if entry is None:
                return None
            expires_at, val = entry
            if time.monotonic() > expires_at:
                self._store.pop(key, None)
                return None
            self._store.move_to_end(key)
            return val

    def set(self, key: str, value: Any) -> None:
        if self.ttl_s <= 0:
            return
        with self._lock:
            self._store[key] = (time.monotonic() + self.ttl_s, value)
            self._store.move_to_end(key)
            while len(self._store) > self.max_size:
                self._store.popitem(last=False)

    def invalidate(self) -> None:
        with self._lock:
            self._store.clear()
