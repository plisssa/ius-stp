"""Проверка А1 по ИИ-01: тип обращения из справочника исходного процесса (4 типа, ASM-11).

Запуск из корня проекта: python3 service/eval/eval_a1.py → service/eval/a1_results.json.
Три типа определяет классификатор (метрики на 1321 отложенном обращении — ml/metrics.json),
тип «Вопрос о версиях», которого нет в обучающем наборе, — правило (priority.version_question).
Проверяется: accuracy и macro-F1 классификатора, accuracy А1 вместе с правилом на 240 заявках стенда,
полнота правила на контрольных вопросах о версиях и отсутствие ложных срабатываний.
"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import classifier  # noqa: E402
import priority  # noqa: E402

metrics = json.loads((HERE.parent / "ml" / "metrics.json").read_text())["heads"]["type"]
stand = [t for t in json.loads((HERE.parent / "data.json").read_text())["tickets"] if t.get("row")]
control = json.loads((HERE / "a1_versions.json").read_text())


def a1(title, body):
    return "Вопрос о версиях" if priority.version_question(title, body) else classifier.predict(title + ". " + body)["type"]["label"]


right = sum(a1(t["title"], t["body"]) == t["type"] for t in stand)
found = sum(a1(x, "") == "Вопрос о версиях" for x in control["versions"])
false = sum(a1(x, "") == "Вопрос о версиях" for x in control["others"]) + sum(a1(t["title"], t["body"]) == "Вопрос о версиях" for t in stand)
results = {"classifier_test": {"tickets": 1321, "accuracy": metrics["accuracy"], "macro_f1": metrics["macro_f1"]},
           "stand_accuracy_with_rule": round(right / len(stand), 3),
           "versions_found": f"{found} из {len(control['versions'])}", "versions_false": false,
           "meets_II01": metrics["accuracy"] >= 0.85 and metrics["macro_f1"] >= 0.80}
(HERE / "a1_results.json").write_text(json.dumps(results, ensure_ascii=False, indent=1) + "\n")
print(json.dumps(results, ensure_ascii=False))
