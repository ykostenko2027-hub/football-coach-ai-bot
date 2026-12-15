import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import statistics
from typing import Any


def _percentile(values: list[int], q: float) -> int:
    if not values:
        return 0
    s = sorted(values)
    idx = min(len(s) - 1, max(0, int(round((len(s) - 1) * q))))
    return s[idx]


def analyze_log_file(log_path: str) -> dict[str, Any]:
    path = Path(log_path)
    if not path.exists():
        return {
            "total_events": 0,
            "stages_ms": {},
            "errors_by_kind": {},
            "rescued_by_retry": 0,
            "cache_hits": 0,
            "total_cost_usd": 0.0,
        }

    durations: dict[str, list[int]] = defaultdict(list)
    errors: Counter[str] = Counter()
    rescued = 0
    cache_hits = 0
    total_cost = 0.0
    total_events = 0

    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            ev = json.loads(line)
        except Exception:
            continue
        total_events += 1
        stage = ev.get("stage") or ev.get("layer", "unknown")
        dur = ev.get("duration_ms") if ev.get("duration_ms") is not None else ev.get("latency_ms")
        if isinstance(dur, int):
            durations[stage].append(dur)
        if ev.get("error_kind"):
            errors[str(ev["error_kind"])] += 1
        if ev.get("event") in ("provider_call_success", "embed_call_success") and int(ev.get("attempt", 1)) > 1:
            rescued += 1
        if ev.get("event") == "cache_hit" or ev.get("cached") is True and ev.get("event") == "handle_ask_complete":
            if ev.get("event") == "cache_hit":
                cache_hits += 1
        if isinstance(ev.get("cost_usd"), (int, float)):
            total_cost += float(ev["cost_usd"])

    stage_stats = {
        st: {
            "count": len(vals),
            "p50_ms": int(statistics.median(vals)),
            "p95_ms": _percentile(vals, 0.95),
        }
        for st, vals in durations.items()
        if vals
    }

    return {
        "total_events": total_events,
        "stages_ms": stage_stats,
        "errors_by_kind": dict(errors),
        "rescued_by_retry": rescued,
        "cache_hits": cache_hits,
        "total_cost_usd": round(total_cost, 6),
    }


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--log", default="logs/app.log")
    args = p.parse_args()
    report = analyze_log_file(args.log)
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
