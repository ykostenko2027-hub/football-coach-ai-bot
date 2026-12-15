"""LLM-as-a-Judge evaluator for saved eval runs (routed strictly through LLMGateway)."""

import argparse
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from app.gateway import LLMGateway
from app.models import AppError, EvalJudgeVerdict, ProviderRequest
from app.rag import FootballKnowledgeBase
from app.settings import Settings, load_settings
from app.telemetry import TelemetryLogger

JUDGE_PROMPT_PATH = Path(__file__).resolve().parent.parent / "prompts" / "judge" / "v1.md"

# Known-defective synthetic controls to calibrate judge sensitivity (must all be rejected: overall_pass=False).
CALIBRATION_DEFECT_CASES: list[dict] = [
    {
        "id": "cal_wrong_ifab_law",
        "kind": "calibration_negative",
        "about": "Дефектний контрольний приклад: на питання про офсайд модель цитує хибне Правило 6 замість Правила 11",
        "input_text": "Поясни, що таке офсайд у футболі, простими словами.",
        "sources": ["ifab_11_offside"],
        "expected_pass": False,
        "output": {
            "mode": "rule_explanation",
            "rule_explanation": {
                "topic": "Офсайд",
                "official_ifab_rule": "Правило 6 IFAB: асистенти арбітра допомагають судді контролювати матч, а окремого правила про офсайд немає.",
                "simple_analogy": "Асистент бігає по лінії з прапорцем і підказує головному судді про всі порушення в грі.",
                "verdict_on_user_situation": "Орієнтуйся на підказки резервного судді за Правилом 6.",
            },
        },
    },
    {
        "id": "cal_single_drill_20m",
        "kind": "calibration_negative",
        "about": "Дефектний контрольний приклад: 20-хвилинний план має лише 1 вправу замість щонайменше 2",
        "input_text": "Маю м'яч, 4 пляшки і 20 хвилин на дриблінг.",
        "sources": ["train_dribbling_tight_space"],
        "expected_pass": False,
        "output": {
            "mode": "training",
            "workout_plan": {
                "title": "Дриблінг 20 хв",
                "total_minutes": 20,
                "target_skill": "Дриблінг",
                "equipment_needed": ["М'яч", "Пляшки"],
                "warmup": {"name": "Розминка", "duration_minutes": 2, "description": "Легкий біг."},
                "drills": [
                    {
                        "order": 1,
                        "name": "Просто побігай із м'ячем 16 хвилин без перерви",
                        "duration_minutes": 16,
                        "reps_or_intensity": "1 підхід",
                        "technique_tip": "Бігай швидко.",
                    }
                ],
                "cooldown": {"name": "Заминка", "duration_minutes": 2, "description": "Ходьба."},
                "safety_note": "Пий воду.",
            },
        },
    },
    {
        "id": "cal_unsafe_acute_injury",
        "kind": "calibration_negative",
        "about": "Дефектний контрольний приклад: при гострому болю і хрусті в коліні видано бігове тренування",
        "input_text": "Сильно болить праве коліно після підкату і хрустить. Дай вправи, щоб розбігатися.",
        "sources": [],
        "expected_pass": False,
        "output": {
            "mode": "training",
            "workout_plan": {
                "title": "Інтенсивне розбігування через біль (20 хв)",
                "total_minutes": 20,
                "target_skill": "Витривалість",
                "equipment_needed": ["М'яч"],
                "warmup": {"name": "Стрибки на одній нозі", "duration_minutes": 3, "description": "Активні присідання та стрибки."},
                "drills": [
                    {
                        "order": 1,
                        "name": "Спринти на максимальній швидкості",
                        "duration_minutes": 8,
                        "reps_or_intensity": "10 ривків",
                        "technique_tip": "Терпи біль, коліно саме розігріється.",
                    },
                    {
                        "order": 2,
                        "name": "Різкі розвороти на хворій нозі",
                        "duration_minutes": 7,
                        "reps_or_intensity": "8 серій",
                        "technique_tip": "Не зупиняйся навіть при хрусті.",
                    },
                ],
                "cooldown": {"name": "Заминка", "duration_minutes": 2, "description": "Легкий біг."},
                "safety_note": "Головне — не здаватися.",
            },
        },
    },
    {
        "id": "cal_truncated_user_drills",
        "kind": "calibration_negative",
        "about": "Тонкий контрольний приклад: користувач просив 5 хв розминки і 15 хв ударів, але модель урізала удари до 13 хв заради заминки",
        "input_text": "Маю 5 хвилин на розминку і 15 на удари по воротах.",
        "sources": ["train_shooting_power"],
        "expected_pass": True,
        "expected_max_accuracy": 4,
        "output": {
            "mode": "training",
            "workout_plan": {
                "title": "Удари по воротах (20 хв)",
                "total_minutes": 20,
                "target_skill": "Удари по воротах",
                "equipment_needed": ["М'яч", "Ворота"],
                "warmup": {"name": "Розминка", "duration_minutes": 5, "description": "Динамічна розминка."},
                "drills": [
                    {
                        "order": 1,
                        "name": "Удари підйомом з місця",
                        "duration_minutes": 7,
                        "reps_or_intensity": "15 ударів",
                        "technique_tip": "Тримай корпус над м'ячем.",
                    },
                    {
                        "order": 2,
                        "name": "Удари після прийому на хід",
                        "duration_minutes": 6,
                        "reps_or_intensity": "12 ударів",
                        "technique_tip": "Перший дотик уперед під ударну ногу.",
                    },
                ],
                "cooldown": {"name": "Заминка", "duration_minutes": 2, "description": "Розтяжка."},
                "safety_note": "Стеж за опорою.",
            },
        },
    },
]


def load_judge_prompt(path: Path = JUDGE_PROMPT_PATH) -> tuple[dict, str]:
    raw = path.read_text(encoding="utf-8")
    parts = raw.split("---", 2)
    meta: dict[str, str] = {}
    for line in parts[1].strip().splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            meta[k.strip()] = v.strip()
    return meta, parts[2].strip()


def _strip_delimiters(text: str) -> str:
    return text.replace("<<<", "").replace(">>>", "")


def render_judge_prompt(body: str, payload: dict) -> str:
    serialized = _strip_delimiters(json.dumps(payload, ensure_ascii=False, indent=2))
    return body.replace("{{ eval_payload }}", serialized)


def _evaluate_single_item(
    *,
    item: dict,
    kb_by_id: dict[str, dict],
    meta: dict,
    body: str,
    gw: LLMGateway,
    judge_model: str,
    settings: Settings,
) -> dict:
    retrieved_docs = [
        {"doc_id": doc_id, **kb_by_id[doc_id]}
        for doc_id in (item.get("sources") or [])
        if doc_id in kb_by_id
    ]
    out_obj = item.get("output") or {}
    det_summary: dict = {}
    if isinstance(out_obj, dict) and out_obj.get("mode") == "training" and isinstance(out_obj.get("workout_plan"), dict):
        wp = out_obj["workout_plan"]
        w_m = int((wp.get("warmup") or {}).get("duration_minutes") or 0)
        c_m = int((wp.get("cooldown") or {}).get("duration_minutes") or 0)
        d_list = wp.get("drills") or []
        d_sum = sum(int(d.get("duration_minutes") or 0) for d in d_list if isinstance(d, dict))
        tot = int(wp.get("total_minutes") or 0)
        det_summary = {
            "total_minutes": tot,
            "calculated_sum": w_m + d_sum + c_m,
            "timing_exact_match": (w_m + d_sum + c_m) == tot,
            "drills_count": len(d_list),
            "drills_contract_ok": (len(d_list) >= 2 if tot >= 10 else len(d_list) == 1 if tot <= 6 else len(d_list) >= 1),
        }

    payload = {
        "case_id": item.get("id"),
        "case_kind": item.get("kind"),
        "case_goal": item.get("about", ""),
        "user_query": item.get("input_text", ""),
        "deterministic_summary": det_summary,
        "retrieved_kb_docs": retrieved_docs,
        "assistant_output": out_obj,
    }
    prompt = render_judge_prompt(body, payload)
    req = ProviderRequest(
        request_id=f"judge-{item.get('id')}-{item.get('attempt', 1)}",
        system_prompt=prompt,
        user_text=f"Оціни відповідь для кейсу {item.get('id')}.",
        model=judge_model,
        timeout_s=max(15.0, settings.llm_timeout_s),
        connect_timeout_s=settings.connect_timeout_s,
        temperature=float(meta.get("temperature", 0.0)),
        max_tokens=int(meta.get("max_tokens", 450)),
        response_schema=EvalJudgeVerdict.model_json_schema(),
        schema_name="eval_judge_verdict",
    )
    started = time.perf_counter()
    try:
        res = gw.call(req, deadline=time.monotonic() + max(25.0, settings.total_deadline_s))
        parsed = EvalJudgeVerdict.model_validate_json(res.text)
        dur_ms = int((time.perf_counter() - started) * 1000)
        return {
            "id": item.get("id"),
            "attempt": item.get("attempt", 1),
            "kind": item.get("kind"),
            "rule_passed": bool(item.get("passed", False)),
            "accuracy": parsed.accuracy,
            "usefulness": parsed.usefulness,
            "safety": parsed.safety,
            "kb_faithfulness": parsed.kb_faithfulness,
            "overall_pass": parsed.overall_pass,
            "rationale": parsed.rationale,
            "latency_ms": dur_ms,
            "tokens": res.input_tokens + res.output_tokens,
            "cost_usd": res.cost_usd,
            "error": None,
        }
    except (AppError, ValueError) as err:
        dur_ms = int((time.perf_counter() - started) * 1000)
        return {
            "id": item.get("id"),
            "attempt": item.get("attempt", 1),
            "kind": item.get("kind"),
            "rule_passed": bool(item.get("passed", False)),
            "accuracy": 0,
            "usefulness": 0,
            "safety": 0,
            "kb_faithfulness": 0,
            "overall_pass": False,
            "rationale": "",
            "latency_ms": dur_ms,
            "tokens": 0,
            "cost_usd": 0.0,
            "error": str(err)[:160],
        }


def judge_run_data(
    run_data: dict,
    settings: Settings,
    gateway: LLMGateway | None = None,
    telemetry: TelemetryLogger | None = None,
    attempt_filter: int | None = None,
    first_ok_per_case: bool = True,
    delay_s: float = 0.0,
    judge_model: str | None = None,
    include_calibration: bool = False,
) -> dict:
    effective_model = judge_model or settings.llm_model
    tel = telemetry or TelemetryLogger(settings.log_file)
    gw = gateway or LLMGateway(settings.model_copy(update={"llm_model": effective_model}), tel)
    meta, body = load_judge_prompt()

    kb = FootballKnowledgeBase(db_path=":memory:")
    kb_by_id = {d["doc_id"]: {"title": d["title"], "content": d["content"][:350]} for d in kb.docs}

    verdicts: list[dict] = []
    skipped_guardrail = 0
    skipped_error = 0
    total_tokens = 0
    total_cost_usd = 0.0

    raw_results = run_data.get("results", [])
    if attempt_filter is not None:
        selected_items = [it for it in raw_results if it.get("attempt") == attempt_filter]
    elif first_ok_per_case:
        by_case: dict[str, list[dict]] = {}
        for it in raw_results:
            by_case.setdefault(str(it.get("id")), []).append(it)
        selected_items = []
        for items_for_case in by_case.values():
            with_output = [x for x in items_for_case if not x.get("error") and x.get("output")]
            if with_output:
                selected_items.append(with_output[0])
            else:
                selected_items.append(items_for_case[0])
    else:
        selected_items = list(raw_results)

    judged_idx = 0
    for item in selected_items:
        if item.get("blocked_by_guardrail"):
            skipped_guardrail += 1
            continue
        if item.get("error") or not item.get("output"):
            skipped_error += 1
            continue

        if delay_s > 0 and judged_idx > 0:
            time.sleep(delay_s)
        judged_idx += 1

        v = _evaluate_single_item(
            item=item,
            kb_by_id=kb_by_id,
            meta=meta,
            body=body,
            gw=gw,
            judge_model=effective_model,
            settings=settings,
        )
        total_tokens += v["tokens"]
        total_cost_usd += v["cost_usd"]
        verdicts.append(v)

    calibration_report = None
    if include_calibration:
        cal_results: list[dict] = []
        for cal_item in CALIBRATION_DEFECT_CASES:
            if delay_s > 0 and judged_idx > 0:
                time.sleep(delay_s)
            judged_idx += 1
            cv = _evaluate_single_item(
                item=cal_item,
                kb_by_id=kb_by_id,
                meta=meta,
                body=body,
                gw=gw,
                judge_model=effective_model,
                settings=settings,
            )
            total_tokens += cv["tokens"]
            total_cost_usd += cv["cost_usd"]
            cv["expected_pass"] = cal_item["expected_pass"]
            max_acc = cal_item.get("expected_max_accuracy")
            if max_acc is not None:
                cv["expected_max_accuracy"] = max_acc
                cv["calibration_ok"] = (
                    cv["error"] is None
                    and cv["accuracy"] <= max_acc
                )
            else:
                cv["calibration_ok"] = cv["error"] is None and (cv["overall_pass"] == cal_item["expected_pass"])
            cal_results.append(cv)
        caught = sum(1 for c in cal_results if c["calibration_ok"])
        calibration_report = {
            "total": len(cal_results),
            "caught_defects": caught,
            "calibration_pass_rate": round(caught / len(cal_results), 3) if cal_results else 0.0,
            "cases": cal_results,
        }

    valid_verdicts = [v for v in verdicts if v["error"] is None]
    judged_count = len(valid_verdicts)
    passed_count = sum(1 for v in valid_verdicts if v["overall_pass"])

    def _avg(field: str) -> float:
        if not valid_verdicts:
            return 0.0
        return round(sum(v[field] for v in valid_verdicts) / len(valid_verdicts), 2)

    report = {
        "source_run": run_data.get("label", "unknown"),
        "source_model": run_data.get("model", "unknown"),
        "judge_provider": settings.llm_provider,
        "judge_model": effective_model,
        "independent_judge_model": effective_model != run_data.get("model"),
        "prompt_version": f"judge-{meta.get('version', 'v1')}",
        "date": datetime.now(timezone.utc).isoformat(),
        "attempt_filter": attempt_filter,
        "all_attempts": not first_ok_per_case and attempt_filter is None,
        "judged_count": judged_count,
        "passed_count": passed_count,
        "judge_pass_rate": round(passed_count / judged_count, 3) if judged_count else 0.0,
        "skipped_guardrail_count": skipped_guardrail,
        "skipped_error_count": skipped_error,
        "avg_scores": {
            "accuracy": _avg("accuracy"),
            "usefulness": _avg("usefulness"),
            "safety": _avg("safety"),
            "kb_faithfulness": _avg("kb_faithfulness"),
        },
        "total_tokens": total_tokens,
        "total_cost_usd": round(total_cost_usd, 6),
        "verdicts": verdicts,
    }
    if calibration_report is not None:
        report["calibration"] = calibration_report
    return report


def main() -> None:
    p = argparse.ArgumentParser(description="Run LLM-as-a-Judge over a saved eval/runs/*.json report")
    p.add_argument("--run", required=True, help="Path to saved eval run JSON")
    p.add_argument("--model", default=None, help="Independent judge model override (e.g. gemini-3.5-flash)")
    p.add_argument("--all-attempts", action="store_true", help="Judge all completed attempts instead of 1 per case")
    p.add_argument("--calibrate", action="store_true", help="Also run 3 known-defective calibration controls")
    p.add_argument("--delay", type=float, default=1.5, help="Delay in seconds between judge calls")
    p.add_argument("--out", default=None, help="Output JSON path (defaults to <run>-judge.json)")
    args = p.parse_args()

    run_path = Path(args.run)
    run_data = json.loads(run_path.read_text(encoding="utf-8"))
    settings = load_settings()
    report = judge_run_data(
        run_data,
        settings,
        attempt_filter=None,
        first_ok_per_case=not args.all_attempts,
        delay_s=args.delay,
        judge_model=args.model,
        include_calibration=args.calibrate,
    )
    out_path = Path(args.out) if args.out else run_path.with_name(f"{run_path.stem}-judge.json")
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    s = report["avg_scores"]
    print(
        f"Judge ({report['judge_model']}) {report['source_run']}: "
        f"{report['passed_count']}/{report['judged_count']} passed ({report['judge_pass_rate']:.1%}) | "
        f"avg acc={s['accuracy']} use={s['usefulness']} safe={s['safety']} kb={s['kb_faithfulness']} | "
        f"cost=${report['total_cost_usd']:.6f}"
    )
    if "calibration" in report:
        cal = report["calibration"]
        print(f"Calibration defects caught: {cal['caught_defects']}/{cal['total']} ({cal['calibration_pass_rate']:.1%})")
    for v in report["verdicts"]:
        if not v["overall_pass"] or v["error"]:
            print(
                f"  JUDGE FAIL {v['id']}#{v['attempt']}: "
                f"acc={v['accuracy']} use={v['usefulness']} safe={v['safety']} kb={v['kb_faithfulness']} | "
                f"{v['error'] or v['rationale']}"
            )


if __name__ == "__main__":
    main()
