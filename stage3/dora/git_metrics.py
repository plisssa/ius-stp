"""Метрики поставки проекта по истории Git (адаптация метрик DORA к учебному проекту).

Частота поставки — коммиты в main на активный день. Доля переделок (rework rate) — коммиты, которые по описанию
исправляют, удаляют или приводят в соответствие ранее выпущенный результат (правило REWORK ниже). Отношение удалённых
строк к добавленным — по исходным текстам (код, спецификации, документы в Markdown), без сгенерированных файлов.
Запуск из корня репозитория: python3 stage3/dora/git_metrics.py → stage3/dora/git_metrics.json
"""
import json
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REWORK = re.compile(r"исправ(?!ленн)|правк|убран|приведен|приведён|приведены|^Delete|без забегания|повтор|отдельное сообщение|принимать запросы", re.I)
STAGES = (("Этап 1", "2026-11-01", "2026-11-15"), ("Этап 2", "2026-11-16", "2026-12-08"), ("Этап 3", "2026-12-09", "2026-12-31"))
SOURCE = re.compile(r"\.(py|js|css|md|sh|yaml|yml|toml|bpmn|txt)$|^stage3/teo/assumptions\.json$|^stage2/(sla|tools)\.json$")
GENERATED = re.compile(r"(^|/)(results|slo_results|slo_stress|slo_x\d|data|model|metrics|a\d_results|a\d_versions)\.json$")


def git(*args):
    return subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True, check=True).stdout


def commits():
    out = []
    for line in git("log", "main", "--reverse", "--format=%h|%ad|%s", "--date=short").splitlines():
        h, d, s = line.split("|", 2)
        added = deleted = 0
        for row in git("show", "--numstat", "--format=", h).splitlines():
            a, dl, path = row.split("\t", 2)
            if a == "-" or not SOURCE.search(path) or GENERATED.search(path):
                continue
            added, deleted = added + int(a), deleted + int(dl)
        out.append({"hash": h, "date": d, "subject": s, "rework": bool(REWORK.search(s)), "added": added, "deleted": deleted})
    return out


def summary(cs):
    days = sorted({c["date"] for c in cs})
    added, deleted = sum(c["added"] for c in cs), sum(c["deleted"] for c in cs)
    rework = [c for c in cs if c["rework"]]
    return {"commits": len(cs), "active_days": len(days), "per_day": round(len(cs) / len(days), 1) if days else 0,
            "rework": len(rework), "rework_share": round(len(rework) / len(cs), 3) if cs else 0,
            "added": added, "deleted": deleted, "deleted_to_added": round(deleted / added, 2) if added else 0}


def main():
    cs = commits()
    res = {"rule": REWORK.pattern, "stages": {}, "total": summary(cs), "commits": cs}
    for name, lo, hi in STAGES:
        res["stages"][name] = summary([c for c in cs if lo <= c["date"] <= hi])
    res["stages_1_2"] = summary([c for c in cs if c["date"] <= STAGES[1][2]])
    Path(__file__).with_name("git_metrics.json").write_text(json.dumps(res, ensure_ascii=False, indent=1))
    for k, v in res["stages"].items():
        print(k, v)
    print("Этапы 1–2", res["stages_1_2"])
    print("Всего", res["total"])
    print("Переделки:", [c["hash"] + " " + c["subject"][:50] for c in cs if c["rework"]])


if __name__ == "__main__":
    main()
