import argparse
import json
from app.embeddings import GatewayEmbeddingClient
from app.gateway import LLMGateway
from app.knowledge import FootballKnowledgeBase
from app.settings import load_settings
from app.telemetry import TelemetryLogger

RAG_BENCHMARK_CASES = [
    {
        "query": "Захисник випадково зрізав м'яч, а нападник стояв за спинами — чи буде поза грою?",
        "expected_intent": "rule_explanation",
        "expected_doc": "ifab_11_offside",
    },
    {
        "query": "Чи зарахують гол після відскоку від штанги, якщо гравець був в офсайді?",
        "expected_intent": "rule_explanation",
        "expected_doc": "ifab_11_offside",
    },
    {
        "query": "Гравець впав на газон і сперся опорною рукою, в яку влучив м'яч у штрафному",
        "expected_intent": "rule_explanation",
        "expected_doc": "ifab_12_handball",
    },
    {
        "query": "За фол останньої надії у штрафному при спробі зіграти в м'яч дають червону чи гірчичник?",
        "expected_intent": "rule_explanation",
        "expected_doc": "ifab_12_fouls_cards",
    },
    {
        "query": "Захисник віддав пас ногою назад воротарю, і той забрав м'яч у руки",
        "expected_intent": "rule_explanation",
        "expected_doc": "ifab_12_backpass",
    },
    {
        "query": "На якій відстані має стояти стінка під час штрафного удару і коли піднята рука арбітра?",
        "expected_intent": "rule_explanation",
        "expected_doc": "ifab_13_free_kicks",
    },
    {
        "query": "Пробив пенальті в штангу і сам добив у порожні ворота без дотику кіпера",
        "expected_intent": "rule_explanation",
        "expected_doc": "ifab_14_penalty",
    },
    {
        "query": "Чи зарахують гол, якщо кинути м'яч з ауту напряму у ворота?",
        "expected_intent": "rule_explanation",
        "expected_doc": "ifab_15_throw_in",
    },
    {
        "query": "Чи можна приймати пас всередині власного штрафного після удару від воріт?",
        "expected_intent": "rule_explanation",
        "expected_doc": "ifab_16_goal_kick",
    },
    {
        "query": "Чи зарахують гол напряму з кутового удару і чи буває там офсайд?",
        "expected_intent": "rule_explanation",
        "expected_doc": "ifab_17_corner_kick",
    },
    {
        "query": "У яких випадках втручається система VAR і коли працює принцип переваги?",
        "expected_intent": "rule_explanation",
        "expected_doc": "ifab_05_referee",
    },
    {
        "query": "Які офіційні розміри футбольних воріт та штрафного майданчика?",
        "expected_intent": "rule_explanation",
        "expected_doc": "ifab_01_field",
    },
    {
        "query": "Скільки замін дозволено у матчі і який мінімум гравців на полі?",
        "expected_intent": "rule_explanation",
        "expected_doc": "ifab_03_players",
    },
    {
        "query": "Чи можна грати у сережках, якщо заклеїти їх пластиром?",
        "expected_intent": "rule_explanation",
        "expected_doc": "ifab_04_equipment",
    },
    {
        "query": "Що робить арбітр, якщо м'яч влучив у нього і змінив володіння?",
        "expected_intent": "rule_explanation",
        "expected_doc": "ifab_08_start_restart",
    },
    {
        "query": "Чи переносяться жовті картки з основного часу на серію післяматчевих пенальті?",
        "expected_intent": "rule_explanation",
        "expected_doc": "ifab_10_outcome",
    },
    {
        "query": "Як варто бити штрафний удар на точність?",
        "expected_intent": "training",
        "expected_doc": "train_free_kick_technique",
    },
    {
        "query": "йоу є мнєч і бетонна стіна 15 хв хочу потренувати прийом шведкою",
        "expected_intent": "training",
        "expected_doc": "train_wall_first_touch",
    },
    {
        "query": "Маю 4 пластикові пляшки замість фішок і 20 хвилин на дриблінг у дворі",
        "expected_intent": "training",
        "expected_doc": "train_dribbling_tight_space",
    },
    {
        "query": "Хочу поставити сильний удар підйомом і точність у кут воріт за 25 хв",
        "expected_intent": "training",
        "expected_doc": "train_shooting_finishing",
    },
    {
        "query": "Як правильно розташовувати корпус центральному захиснику при обороні один в один?",
        "expected_intent": "chat",
        "expected_doc": "tactics_center_back",
    },
    {
        "query": "Як грати півзахиснику в центрі поля у форматі 5х5 і навіщо сканувати поле?",
        "expected_intent": "chat",
        "expected_doc": "tactics_midfielder_scanning",
    },
    {
        "query": "Як уникнути травм на тренуванні з футболу?",
        "expected_intent": "chat",
        "expected_doc": "tactics_injury_prevention",
    },
    {
        "query": "Налаштуй на фінал у стилі Гвардіоли, бо мандраж перед грою",
        "expected_intent": "motivation",
        "expected_doc": "motivation_coaches",
    },
]

# Independent paraphrased queries written in natural conversational Ukrainian
# without copying seed titles/keywords verbatim (evaluates out-of-distribution RAG).
INDEPENDENT_RAG_CASES = [
    {
        "query": "Чи можна грати з годинником на руці?",
        "expected_intent": "rule_explanation",
        "expected_doc": "ifab_04_equipment",
    },
    {
        "query": "Чи можна віддати пас головою воротарю, щоб він взяв у руки?",
        "expected_intent": "rule_explanation",
        "expected_doc": "ifab_12_backpass",
    },
    {
        "query": "Коли м'яч вважається таким, що вийшов за межі поля?",
        "expected_intent": "rule_explanation",
        "expected_doc": "ifab_09_ball_in_out",
    },
    {
        "query": "Скільки метрів від лінії воріт до 11-метрової позначки і яка висота перекладини?",
        "expected_intent": "rule_explanation",
        "expected_doc": "ifab_01_field",
    },
    {
        "query": "Що буде, якщо під час матчу м'яч луснув або на газон вилетів зайвий м'яч?",
        "expected_intent": "rule_explanation",
        "expected_doc": "ifab_02_ball",
    },
    {
        "query": "Чи може польовий гравець стати у ворота замість голкіпера під час гри?",
        "expected_intent": "rule_explanation",
        "expected_doc": "ifab_03_players",
    },
    {
        "query": "У яких саме епізодах відеоарбітр має право втрутитися і переглянути рішення?",
        "expected_intent": "rule_explanation",
        "expected_doc": "ifab_05_referee",
    },
    {
        "query": "За що на матчі відповідає резервний суддя біля лави запасних?",
        "expected_intent": "rule_explanation",
        "expected_doc": "ifab_06_other_officials",
    },
    {
        "query": "Скільки триває перерва між таймами і чи дадуть дограти пенальті на 90+5 хвилині?",
        "expected_intent": "rule_explanation",
        "expected_doc": "ifab_07_duration",
    },
    {
        "query": "Чи зарахують гол, якщо вдарити по воротах одразу з розіграшу в центрі поля?",
        "expected_intent": "rule_explanation",
        "expected_doc": "ifab_08_start_restart",
    },
    {
        "query": "Якщо м'яч лише наполовину зайшов за лінію воріт — гол зарахують?",
        "expected_intent": "rule_explanation",
        "expected_doc": "ifab_10_outcome",
    },
    {
        "query": "Чи буде поза грою, якщо партнер віддав передачу на нападника прямо з вкидання з-за бокової?",
        "expected_intent": "rule_explanation",
        "expected_doc": "ifab_11_offside",
    },
    {
        "query": "Якщо м'яч влучив у верхню частину плеча захисника у штрафному, це пенальті?",
        "expected_intent": "rule_explanation",
        "expected_doc": "ifab_12_handball",
    },
    {
        "query": "Яку картку покажуть захиснику, якщо він схопив форварда руками при виході сам на сам у штрафному?",
        "expected_intent": "rule_explanation",
        "expected_doc": "ifab_12_fouls_cards",
    },
    {
        "query": "На яку відстань повинні відійти нападники від стінки з трьох захисників при штрафному?",
        "expected_intent": "rule_explanation",
        "expected_doc": "ifab_13_free_kicks",
    },
    {
        "query": "Де повинні стояти ноги голкіпера у момент пробиття одинадцятиметрового удару?",
        "expected_intent": "rule_explanation",
        "expected_doc": "ifab_14_penalty",
    },
    {
        "query": "Як правильно кидати м'яч із-за бокової, щоб арбітр не зафіксував порушення?",
        "expected_intent": "rule_explanation",
        "expected_doc": "ifab_15_throw_in",
    },
    {
        "query": "Чи можна забити прямий гол у чужі ворота одним ударом від власних воріт?",
        "expected_intent": "rule_explanation",
        "expected_doc": "ifab_16_goal_kick",
    },
    {
        "query": "Чи дозволено прибрати прапорець у кутку поля перед подачею з кутового?",
        "expected_intent": "rule_explanation",
        "expected_doc": "ifab_17_corner_kick",
    },
    {
        "query": "Хочу за 15 хвилин біля будинку відпрацювати пас і прийом слабшою ногою об стінку",
        "expected_intent": "training",
        "expected_doc": "train_wall_first_touch",
    },
    {
        "query": "Дай вправи на 20 хвилин на швидку зміну напрямку і обведення фішок на малому клаптику",
        "expected_intent": "training",
        "expected_doc": "train_dribbling_tight_space",
    },
    {
        "query": "Як натренувати потужний удар низом у дальній кут, щоб м'яч не летів вище воріт?",
        "expected_intent": "training",
        "expected_doc": "train_shooting_finishing",
    },
    {
        "query": "Як нападнику правильно відкриватися за спини захисникам на межі офсайду?",
        "expected_intent": "chat",
        "expected_doc": "tactics_striker_pressing",
    },
    {
        "query": "Перед важливим півфіналом трусяться коліна — підбадьор мене як Карло Анчелотті",
        "expected_intent": "motivation",
        "expected_doc": "motivation_coaches",
    },
]

# Extended suite (20 conversational queries across all 17 IFAB laws + training + tactics + motivation)
# used alongside core and independent suites to test RAG recall across all categories.
HOLDOUT_RAG_CASES = [
    {
        "query": "Хто має право стояти у воротах, якщо воротаря вилучили, а замін вже немає?",
        "expected_intent": "rule_explanation",
        "expected_doc": "ifab_03_players",
    },
    {
        "query": "Чи зарахують автогол, якщо гравець випадково кинув аут у власні ворота?",
        "expected_intent": "rule_explanation",
        "expected_doc": "ifab_15_throw_in",
    },
    {
        "query": "Чи можна зняти футболку після забитого гола?",
        "expected_intent": "rule_explanation",
        "expected_doc": "ifab_12_fouls_cards",
    },
    {
        "query": "Скільки секунд воротар може тримати м'яч у руках?",
        "expected_intent": "rule_explanation",
        "expected_doc": "ifab_12_backpass",
    },
    {
        "query": "Чи можна пробити пенальті п'ятою або пасом вперед партнеру?",
        "expected_intent": "rule_explanation",
        "expected_doc": "ifab_14_penalty",
    },
    {
        "query": "Скільки важить стандартний футбольний м'яч 5-го розміру?",
        "expected_intent": "rule_explanation",
        "expected_doc": "ifab_02_ball",
    },
    {
        "query": "Якої ширини й висоти футбольні ворота?",
        "expected_intent": "rule_explanation",
        "expected_doc": "ifab_01_field",
    },
    {
        "query": "Чи обов'язково надягати щитки під гетри?",
        "expected_intent": "rule_explanation",
        "expected_doc": "ifab_04_equipment",
    },
    {
        "query": "Хто фіксує положення поза грою на бровці прапорцем?",
        "expected_intent": "rule_explanation",
        "expected_doc": "ifab_06_other_officials",
    },
    {
        "query": "Скільки хвилин триває один тайм і чи додають час за зупинки?",
        "expected_intent": "rule_explanation",
        "expected_doc": "ifab_07_duration",
    },
    {
        "query": "Як визначають переможця, якщо нічия після додаткового часу?",
        "expected_intent": "rule_explanation",
        "expected_doc": "ifab_10_outcome",
    },
    {
        "query": "М'яч торкнувся штанги і залишився на полі — гра триває?",
        "expected_intent": "rule_explanation",
        "expected_doc": "ifab_09_ball_in_out",
    },
    {
        "query": "З якої точки починають гру після пропущеного м'яча?",
        "expected_intent": "rule_explanation",
        "expected_doc": "ifab_08_start_restart",
    },
    {
        "query": "Чи є різниця між прямим і вільним штрафним?",
        "expected_intent": "rule_explanation",
        "expected_doc": "ifab_13_free_kicks",
    },
    {
        "query": "Чи можна забити сухий лист із кута поля без дотику інших?",
        "expected_intent": "rule_explanation",
        "expected_doc": "ifab_17_corner_kick",
    },
    {
        "query": "Суперник зайшов у штрафний до того, як воротар вибив від воріт — що буде?",
        "expected_intent": "rule_explanation",
        "expected_doc": "ifab_16_goal_kick",
    },
    {
        "query": "Гравець у офсайді не торкався м'яча, але закрив огляд воротарю — це фол?",
        "expected_intent": "rule_explanation",
        "expected_doc": "ifab_11_offside",
    },
    {
        "query": "Склади план вправ на 30 хвилин на витривалість",
        "expected_intent": "training",
        "expected_doc": "train_endurance_agility",
    },
    {
        "query": "Що робити вінгеру, коли команда втратила м'яч в атаці?",
        "expected_intent": "chat",
        "expected_doc": "tactics_striker_pressing",
    },
    {
        "query": "Дай мені заряд бойового духу перед дербі",
        "expected_intent": "motivation",
        "expected_doc": "motivation_coaches",
    },
]


def _score_cases(kb: FootballKnowledgeBase, cases: list[dict], suite_name: str) -> dict:
    hits_at_1 = 0
    hits_at_3 = 0
    intent_matches = 0
    degraded_queries = 0
    details = []

    for idx, item in enumerate(cases, 1):
        intent, hits, meta = kb.search_with_meta(
            item["query"],
            top_k=3,
            request_id=f"rag-eval-{suite_name}-{idx}",
        )
        found_ids = [h.doc_id for h in hits]
        in_top1 = bool(found_ids and found_ids[0] == item["expected_doc"])
        in_top3 = item["expected_doc"] in found_ids
        intent_ok = intent == item["expected_intent"]

        hits_at_1 += int(in_top1)
        hits_at_3 += int(in_top3)
        intent_matches += int(intent_ok)
        degraded_queries += int(meta.degraded)
        details.append(
            {
                "suite": suite_name,
                "query": item["query"],
                "expected_intent": item["expected_intent"],
                "got_intent": intent,
                "expected_doc": item["expected_doc"],
                "top3_docs": found_ids,
                "hit_at_1": in_top1,
                "hit_at_3": in_top3,
                "intent_ok": intent_ok,
                "rag_mode": meta.rag_mode,
            }
        )

    total = len(cases)
    return {
        "total_cases": total,
        "recall_at_1": round(hits_at_1 / total, 3) if total else 0.0,
        "recall_at_3": round(hits_at_3 / total, 3) if total else 0.0,
        "intent_accuracy": round(intent_matches / total, 3) if total else 0.0,
        "degraded_queries": degraded_queries,
        "details": details,
    }


def evaluate_rag(
    db_path: str = ":memory:",
    use_live_embeddings: bool = False,
    suite: str = "all",
) -> dict:
    embedder = None
    if use_live_embeddings:
        s = load_settings()
        if s.llm_api_key.strip():
            tel = TelemetryLogger(s.log_file)
            gw = LLMGateway(s, tel)
            embedder = GatewayEmbeddingClient(
                gateway=gw,
                model=s.embedding_model,
                dimensions=s.embedding_dimensions,
                timeout_s=8.0,
                connect_timeout_s=s.connect_timeout_s,
            )
    kb = FootballKnowledgeBase(db_path=db_path, embedder=embedder)

    if suite == "core":
        res = _score_cases(kb, RAG_BENCHMARK_CASES, "core")
        return {"mode": "live_hybrid" if embedder else "offline_lexical", "kb_stats": kb.vector_stats(), **res}
    if suite == "independent":
        res = _score_cases(kb, INDEPENDENT_RAG_CASES, "independent")
        return {"mode": "live_hybrid" if embedder else "offline_lexical", "kb_stats": kb.vector_stats(), **res}
    if suite == "holdout":
        res = _score_cases(kb, HOLDOUT_RAG_CASES, "holdout")
        return {"mode": "live_hybrid" if embedder else "offline_lexical", "kb_stats": kb.vector_stats(), **res}

    core = _score_cases(kb, RAG_BENCHMARK_CASES, "core")
    indep = _score_cases(kb, INDEPENDENT_RAG_CASES, "independent")
    holdout = _score_cases(kb, HOLDOUT_RAG_CASES, "holdout")
    all_details = core["details"] + indep["details"] + holdout["details"]
    total = len(all_details)
    return {
        "mode": "live_hybrid" if embedder else "offline_lexical",
        "kb_stats": kb.vector_stats(),
        "total_cases": total,
        "recall_at_1": round(sum(int(d["hit_at_1"]) for d in all_details) / total, 3),
        "recall_at_3": round(sum(int(d["hit_at_3"]) for d in all_details) / total, 3),
        "intent_accuracy": round(sum(int(d["intent_ok"]) for d in all_details) / total, 3),
        "core": {k: v for k, v in core.items() if k != "details"},
        "independent": {k: v for k, v in indep.items() if k != "details"},
        "holdout": {k: v for k, v in holdout.items() if k != "details"},
        "details": all_details,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--suite", choices=["all", "core", "independent", "holdout"], default="all")
    parser.add_argument("--out", default=None, help="Optional JSON output file path")
    args = parser.parse_args()
    report = evaluate_rag(use_live_embeddings=args.live, suite=args.suite)
    if args.out:
        from pathlib import Path
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    summary = {k: v for k, v in report.items() if k != "details"}
    misses = [
        d for d in report["details"]
        if not (d["hit_at_1"] and d["intent_ok"])
    ]
    print(json.dumps({"summary": summary, "misses_count": len(misses), "misses": misses}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
