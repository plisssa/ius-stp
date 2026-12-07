"""Проверка А2 по метрике ИИ-02: выявление несоответствия приоритета описанию заявки.

Запуск из корня проекта: python3 service/eval/eval_a2.py → service/eval/a2_results.json и сводка в stdout.

ИИ-02 (этап анализа): полнота ≥ 70 % при точности ≥ 60 % на заявках, где инженер менял приоритет.
Выборка — eval/a2_labels.json: 240 заявок стенда (не входили в обучение классификатора), для каждой указан
приоритет клиента (stated) и приоритет после проверки по правилам приоритизации (corrected).
Правила А2 настраивались на части dev (нечётные номера), результат — на отложенной части test (чётные).
Сравниваются А2 этапа архитектуры (только классификатор, P2–P4, порог 0,6) и А2 с правилами приоритизации (priority.py, P1–P4).
"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import classifier  # noqa: E402
import priority  # noqa: E402

labels = json.loads((HERE / "a2_labels.json").read_text())
tickets = {t["id"]: t for t in json.loads((HERE.parent / "data.json").read_text())["tickets"]}


def classifier_only(t):
    r = classifier.predict(t["title"] + ". " + t["body"])["priority"]
    return r["label"], r["p"]


def with_rules(t):
    r = priority.estimate(t["title"], t["body"], t.get("type"))
    return r["label"], r["p"]


def evaluate(method, part, threshold=0.6):
    tp = fp = fn = tn = right = 0
    p1 = {"tp": 0, "fp": 0, "fn": 0}
    rows = [x for x in labels["tickets"] if x["part"] == part]
    for x in rows:
        label, p = method(tickets[x["id"]])
        right += label == x["corrected"]
        flag = label != x["stated"] and p >= threshold
        changed = x["stated"] != x["corrected"]
        tp, fp, fn, tn = tp + (flag and changed), fp + (flag and not changed), fn + (not flag and changed), tn + (not flag and not changed)
        p1["tp"] += label == "P1" and x["corrected"] == "P1"
        p1["fp"] += label == "P1" and x["corrected"] != "P1"
        p1["fn"] += label != "P1" and x["corrected"] == "P1"
    recall, precision = tp / (tp + fn), (tp / (tp + fp) if tp + fp else 0.0)
    false_alarm = fp / (fp + tn) if fp + tn else 0.0
    at20 = recall * 0.2 / (recall * 0.2 + false_alarm * 0.8) if recall or false_alarm else 0.0
    return {"part": part, "tickets": len(rows), "changed": tp + fn, "recall": round(recall, 2), "precision": round(precision, 2),
            "false_alarm": round(false_alarm, 2), "precision_if_20pct_changed": round(at20, 2), "estimate_accuracy": round(right / len(rows), 2),
            "p1_found": f"{p1['tp']} из {p1['tp'] + p1['fn']}", "p1_false": p1["fp"],
            "meets_II02": recall >= 0.7 and precision >= 0.6}


results = {"sample": labels["description"], "classifier_only": {p: evaluate(classifier_only, p) for p in ("dev", "test")},
           "with_rules": {p: evaluate(with_rules, p) for p in ("dev", "test")}}
(HERE / "a2_results.json").write_text(json.dumps(results, ensure_ascii=False, indent=1) + "\n")
for name, title in (("classifier_only", "А2 этапа архитектуры: только классификатор (P2–P4)"), ("with_rules", "А2 с правилами приоритизации (P1–P4)")):
    for part in ("dev", "test"):
        r = results[name][part]
        print(f"{title}, {part}: полнота {r['recall']}, точность {r['precision']}, ложные срабатывания {r['false_alarm']}, "
              f"точность при доле 20 % {r['precision_if_20pct_changed']}, P1 найдено {r['p1_found']}; ИИ-02: {'да' if r['meets_II02'] else 'нет'}")
