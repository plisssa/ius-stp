"""Проверка А2 по метрике ИИ-02: выявление несоответствия приоритета описанию заявки.

Запуск из корня проекта: python3 service/eval/eval_a2.py → service/eval/a2_results.json и сводка в stdout.

ИИ-02 (этап анализа): полнота ≥ 70 % при точности ≥ 60 % на заявках, где инженер менял приоритет.
Таких заявок в открытом наборе нет, поэтому несоответствие моделируется на 240 заявках стенда, не входивших
в обучение: «согласованный» случай — указан размеченный приоритет, «несогласованный» — приоритет, сдвинутый
на один уровень (P2↔P3↔P4). А2 сообщает о несоответствии, если оценка классификатора отличается от указанного
приоритета и уверенность не ниже порога. Точность зависит от доли заявок с неверным приоритетом, поэтому
приводится для долей 50 % и 20 %. Класса P1 в обучающих данных нет: для P1 А2 несоответствие не оценивает.
"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import classifier  # noqa: E402

LEVELS = ["P2", "P3", "P4"]
tickets = [t for t in json.loads((HERE.parent / "data.json").read_text())["tickets"] if t.get("row")]
preds = [classifier.predict(t["title"] + ". " + t["body"])["priority"] for t in tickets]


def evaluate(threshold):
    tp = fp = fn = tn = 0
    for t, p in zip(tickets, preds):
        flag = p["label"] != t["priority"] and p["p"] >= threshold
        fp, tn = fp + flag, tn + (not flag)
        i = LEVELS.index(t["priority"])
        for j in (i - 1, i + 1):
            if 0 <= j < len(LEVELS):
                flag = p["label"] != LEVELS[j] and p["p"] >= threshold
                tp, fn = tp + flag, fn + (not flag)
    recall, false_alarm = tp / (tp + fn), fp / (fp + tn)
    precision = {share: round(recall * share / (recall * share + false_alarm * (1 - share)), 2) for share in (0.5, 0.2)}
    return {"threshold": threshold, "recall": round(recall, 2), "false_alarm": round(false_alarm, 2),
            "precision_share_50": precision[0.5], "precision_share_20": precision[0.2],
            "meets_II02_at_50": recall >= 0.7 and precision[0.5] >= 0.6}


results = {"tickets": len(tickets), "by_priority": {p: sum(t["priority"] == p for t in tickets) for p in ["P1", *LEVELS]},
           "rows": [evaluate(th) for th in (0.4, 0.5, 0.6, 0.7)]}
(HERE / "a2_results.json").write_text(json.dumps(results, ensure_ascii=False, indent=1) + "\n")
print("Заявок:", results["tickets"], results["by_priority"])
for r in results["rows"]:
    print(f"порог {r['threshold']}: полнота {r['recall']}, ложные срабатывания {r['false_alarm']}, "
          f"точность при 50 % — {r['precision_share_50']}, при 20 % — {r['precision_share_20']}; ИИ-02 при 50 %: {'да' if r['meets_II02_at_50'] else 'нет'}")
