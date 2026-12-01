import hashlib
import json
import time
from typing import Any


class TTLCache:
    def __init__(self, ttl_s: int = 300) -> None:
        self.ttl_s = ttl_s
        self._store: dict[str, tuple[float, Any]] = {}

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
        if self.ttl_s <= 0 or key not in self._store:
            return None
        expires_at, val = self._store[key]
        if time.monotonic() > expires_at:
            self._store.pop(key, None)
            return None
        return val

    def set(self, key: str, value: Any) -> None:
        if self.ttl_s <= 0:
            return
        self._store[key] = (time.monotonic() + self.ttl_s, value)

    def invalidate(self) -> None:
        self._store.clear()
