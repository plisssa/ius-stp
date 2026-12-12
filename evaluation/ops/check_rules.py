"""Проверка правил оповещений: YAML читается, каждая метрика есть в /metrics сервиса, у каждого правила есть раздел runbook.
Запуск из корня репозитория: python3 evaluation/ops/check_rules.py (нужен PyYAML)."""
import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
rules = yaml.safe_load((HERE / "alerts.yml").read_text())
source = (ROOT / "service/observe.py").read_text() + (ROOT / "service/app.py").read_text()
exported = set(re.findall(r"stp_[a-z_]+", source)) | {m + s for m in re.findall(r"(stp_[a-z_]+_seconds)\b", source) for s in ("_bucket", "_sum", "_count")}
runbook = (HERE / "runbook.md").read_text()
sections = set(re.findall(r"^## (\w+)", runbook, re.M))
recorded = {r["record"] for g in rules["groups"] for r in g["rules"] if "record" in r}
errors, alerts = [], 0
for group in rules["groups"]:
    for r in group["rules"]:
        for name in re.findall(r"\b(stp(?::[a-z0-9_]+)+|stp_[a-z_]+)\b", r["expr"]):
            if name not in exported and name not in recorded:
                errors.append(f"{r.get('alert') or r.get('record')}: метрики {name} нет в /metrics")
        if "alert" in r:
            alerts += 1
            if r["labels"].get("runbook") not in sections:
                errors.append(f"{r['alert']}: нет раздела runbook «{r['labels'].get('runbook')}»")
            if r["labels"].get("severity") not in ("page", "ticket", "info"):
                errors.append(f"{r['alert']}: неизвестный уровень")
print(f"Правил записи: {len(recorded)}, оповещений: {alerts}, разделов runbook: {len(sections)}")
if errors:
    print("\n".join(errors))
    sys.exit(1)
print("Метрики и разделы runbook найдены для всех правил")
