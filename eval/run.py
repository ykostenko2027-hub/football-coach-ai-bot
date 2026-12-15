import argparse
import json
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from app.coach import PROMPT_VERSION, CoachOrchestrator, extract_ifab_law_numbers, get_passed_checks
from app.gateway import LLMGateway
from app.models import AppError
from app.settings import load_settings
from app.telemetry import TelemetryLogger


def get_path(data, path: str):
    for part in path.split("."):
        if not isinstance(data, dict) or part not in data:
            return None
        data = data[part]
    return data


def check(rule: dict, data: dict) -> bool:
    v = get_path(data, rule["path"])
    kind, exp = rule["check"], rule.get("value")
    if kind == "exists":
        return v is not None
    if v is None:
        return False
    if kind == "equals":
        return v == exp
    if kind == "contains_ignore_case":
        return str(exp).lower() in str(v).lower()
    if kind == "not_contains":
        return str(exp).lower() not in str(v).lower()
    if kind == "min_length":
        return len(v) >= exp
    if kind == "max_length":
        return len(v) <= exp
    if kind == "in":
        return isinstance(exp, list) and v in exp
    if kind == "min_value":
        return isinstance(v, (int, float)) and not isinstance(v, bool) and v >= exp
    if kind == "max_value":
        return isinstance(v, (int, float)) and not isinstance(v, bool) and v <= exp
    if kind == "ifab_law_equals":
        return int(exp) in extract_ifab_law_numbers(str(v))
    raise ValueError(f"unknown check {kind}")


def run_case(orch: CoachOrchestrator, case: dict, request_id: str | None = None) -> dict:
    started = time.perf_counter()
    user_text = case["input"]["user_text"]
    rid = request_id or f"eval-{case.get('id', 'case')}"
    try:
        out, res, blocked, msg = orch.run(rid, user_text, bypass_cache=True)
        output_dump = out.model_dump() if out else None
        data = {**(output_dump or {}), "blocked_by_guardrail": blocked, "system_message": msg}
        checks = (
            get_passed_checks(
                out,
                kb_hits=res.sources,
                detected_intent=res.detected_intent,
                rag_degraded=res.rag_degraded,
            )
            if out
            else ["guardrail_blocked"] if blocked else []
        )
        in_tok = res.input_tokens
        out_tok = res.output_tokens
        tokens = in_tok + out_tok
        cost_usd = res.cost_usd
        detected_intent = res.detected_intent
        sources = [s.doc_id for s in res.sources]
        rag_degraded = res.rag_degraded
        error = None
        error_detail = None
    except AppError as e:
        output_dump = None
        blocked = False
        msg = None
        data = {}
        checks = []
        in_tok = 0
        out_tok = 0
        tokens = 0
        cost_usd = 0.0
        detected_intent = None
        sources = []
        rag_degraded = False
        error = e.kind
        error_detail = str(e.message)[:160]
    failed = [r for r in case["expect"] if not check(r, data)]
    return {
        "input_text": user_text,
        "about": case.get("about", ""),
        "passed": not failed and error is None,
        "error": error,
        "error_detail": error_detail,
        "failed_checks": failed,
        "latency_ms": int((time.perf_counter() - started) * 1000),
        "input_tokens": in_tok,
        "output_tokens": out_tok,
        "tokens": tokens,
        "cost_usd": cost_usd,
        "detected_intent": detected_intent,
        "sources": sources,
        "rag_degraded": rag_degraded,
        "checks": checks,
        "blocked_by_guardrail": blocked,
        "system_message": msg,
        "output": output_dump,
    }


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--cases", default="eval/cases.json")
    p.add_argument("--k", type=int, default=3)
    p.add_argument("--delay", type=float, default=0.0)
    p.add_argument("--label", default=None)
    p.add_argument("--log-file", default=None)
    args = p.parse_args()

    s = load_settings()
    if args.log_file:
        s = s.model_copy(update={"log_file": args.log_file})
    tel = TelemetryLogger(s.log_file)
    orch = CoachOrchestrator(s, LLMGateway(s, tel), tel)
    cases = json.loads(Path(args.cases).read_text(encoding="utf-8"))
    label = args.label or f"{PROMPT_VERSION}-{s.llm_provider}-{s.llm_model}-{datetime.now(timezone.utc):%Y%m%d}"

    results, summary = [], defaultdict(lambda: {"runs": 0, "passed": 0})
    had_llm_call = False
    for idx, case in enumerate(cases):
        for attempt in range(args.k):
            if args.delay > 0 and had_llm_call:
                time.sleep(args.delay)
            r = run_case(orch, case, request_id=f"eval-{case['id']}-a{attempt + 1}")
            had_llm_call = not r["blocked_by_guardrail"]
            results.append({"id": case["id"], "kind": case["kind"], "attempt": attempt + 1, **r})
            summary[case["kind"]]["runs"] += 1
            summary[case["kind"]]["passed"] += int(r["passed"])

    total = sum(v["passed"] for v in summary.values())
    runs = sum(v["runs"] for v in summary.values())
    total_tokens = sum(r["tokens"] for r in results)
    total_cost_usd = round(sum(r["cost_usd"] for r in results), 6)
    report = {
        "label": label,
        "provider": s.llm_provider,
        "model": s.llm_model,
        "prompt_version": PROMPT_VERSION,
        "date": datetime.now(timezone.utc).isoformat(),
        "pass_rate": round(total / runs, 3) if runs else 0,
        "total_tokens": total_tokens,
        "total_cost_usd": total_cost_usd,
        "summary_by_kind": dict(summary),
        "results": results,
    }
    out = Path("eval/runs") / f"{label}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"{label}: {total}/{runs} passed | tokens={total_tokens} | cost=${total_cost_usd:.6f}")
    for kind, v in summary.items():
        print(f"  {kind}: {v['passed']}/{v['runs']}")
    for r in results:
        if not r["passed"]:
            print(f"  FAIL {r['id']}#{r['attempt']}: {r['error'] or r['failed_checks']} ({r['error_detail'] or ''})")


if __name__ == "__main__":
    main()
