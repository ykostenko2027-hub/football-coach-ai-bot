import json
from app.knowledge import FootballKnowledgeBase

RAG_BENCHMARK_CASES = [
    {
        "query": "Захисник випадково зрізав м'яч, а нападник стояв за спинами — чи буде поза грою?",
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
        "query": "Пробив пенальті в штангу і сам добив у порожні ворота без дотику кіпера",
        "expected_intent": "rule_explanation",
        "expected_doc": "ifab_14_penalty",
    },
    {
        "query": "Захисник віддав пас ногою назад воротарю, і той забрав м'яч у руки",
        "expected_intent": "rule_explanation",
        "expected_doc": "ifab_15_16_17_restarts",
    },
    {
        "query": "У яких випадках втручається система VAR і коли м'яч вважається голом?",
        "expected_intent": "rule_explanation",
        "expected_doc": "ifab_08_10_kickoff_var",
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
        "query": "Налаштуй на фінал у стилі Гвардіоли, бо мандраж перед грою",
        "expected_intent": "motivation",
        "expected_doc": "motivation_coaches",
    },
]


def evaluate_rag(db_path: str = ":memory:") -> dict:
    kb = FootballKnowledgeBase(db_path=db_path)
    hits_at_1 = 0
    hits_at_3 = 0
    intent_matches = 0
    details = []

    for item in RAG_BENCHMARK_CASES:
        intent, hits = kb.search(item["query"], top_k=3)
        found_ids = [h.doc_id for h in hits]
        in_top1 = bool(found_ids and found_ids[0] == item["expected_doc"])
        in_top3 = item["expected_doc"] in found_ids
        intent_ok = intent == item["expected_intent"]

        hits_at_1 += int(in_top1)
        hits_at_3 += int(in_top3)
        intent_matches += int(intent_ok)
        details.append(
            {
                "query": item["query"],
                "expected_doc": item["expected_doc"],
                "top3_docs": found_ids,
                "hit_at_1": in_top1,
                "hit_at_3": in_top3,
                "intent_ok": intent_ok,
            }
        )

    total = len(RAG_BENCHMARK_CASES)
    return {
        "total_cases": total,
        "recall_at_1": round(hits_at_1 / total, 3),
        "recall_at_3": round(hits_at_3 / total, 3),
        "intent_accuracy": round(intent_matches / total, 3),
        "details": details,
    }


def main() -> None:
    report = evaluate_rag()
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
