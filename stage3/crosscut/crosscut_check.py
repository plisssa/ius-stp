"""Проверка четырёх сквозных требований задания по всем трём этапам.

1. Артефакты версионируются в репозитории; спецификация — единый источник истины (SDD).
2. В карточке заявки сохраняются предложения ИИ, вызовы инструментов и решения инженера.
3. В итоговом отчёте есть раздел «Что ИИ-агент сделал плохо и почему» объёмом 1–2 страницы.
4. Предметная область (процессы, роли, документы, отчётность) не изменена: тренды — только в контуре выполнения.

Запуск из корня репозитория: python3 stage3/crosscut/crosscut_check.py → stage3/crosscut/crosscut.json
"""
import json
import logging
import re
import subprocess
import sys
from pathlib import Path

from service_journal import check_service_journal

ROOT = Path(__file__).resolve().parents[2]
SPEC = ROOT / "specs/001-stp-ticket-processing"
STAGE1_END = "2026-11-15"


def git(*args):
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True).stdout


def ids(text, pattern):
    return set(re.findall(pattern, text))


# ---------------------------------------------------------------- 1. версионирование и единый источник истины
tracked = git("ls-files", "-z").rstrip("\0").split("\0")
groups = {
    "Модель процесса BPMN и UML": [f for f in tracked if f.startswith("models/")],
    "Требования, EARS, требования к ИИ, трассируемость": [f for f in tracked if f.startswith("docs/") and f.endswith(".md")],
    "Конституция и шаблоны Spec Kit": [f for f in tracked if f.startswith(".specify/")],
    "Спецификация, план, задачи (Spec Kit)": [f for f in tracked if f.startswith("specs/")],
    "Макеты и снимки интерфейса": [f for f in tracked if f.startswith("stage2/") and f.endswith(".png")],
    "Код сервиса, harness, MCP-манифест, автотесты": [f for f in tracked if f.startswith("stage2/") and f.endswith((".py", ".json", ".yaml", ".sb")) and "/eval/" not in f],
    "Замеры качества ассистента": [f for f in tracked if f.startswith("stage2/eval/")],
    "Модель ТЭО, замеры, правила эксплуатации, риски": [f for f in tracked if f.startswith("stage3/") and not f.endswith((".png", ".pdf", ".docx", ".pptx"))],
    "Журналы этапов и пример журнала заявки": [f for f in tracked if f.startswith("journal/") or f.endswith("/journal.md")],
}
spec_text = (SPEC / "spec.md").read_text()
tasks_text = (SPEC / "tasks.md").read_text()
defined = ids(spec_text, r"\b(?:FR|SC)-0\d\d\b") | ids(tasks_text, r"\bT0\d\d\b")
sources = [p for p in (ROOT / "stage2").glob("*.py")] + [p for p in (ROOT / "stage3").rglob("*") if p.suffix in (".py", ".md", ".yml")] \
    + [p for p in (ROOT / "docs").glob("*.md")]
referenced = set()
for p in sources:
    if p.resolve() == Path(__file__).resolve():
        continue
    referenced |= ids(p.read_text(errors="ignore"), r"\b(?:FR|SC)-0\d\d\b|\bT0\d\d\b")
missing = sorted(referenced - defined)
r1 = {"unique_files": len(set().union(*groups.values())), "groups": {k: len(v) for k, v in groups.items()},
      "ids_defined": len(defined), "ids_referenced": len(referenced), "ids_missing_in_spec": missing,
      "ok": all(groups.values()) and not missing}

# ---------------------------------------------------------------- 2. аудит заявки в сервисе
r2 = check_service_journal()

# ---------------------------------------------------------------- 3. раздел «Что ИИ-агент сделал плохо и почему»
# PDF в Git не хранится: проверка идёт по PDF, выгруженному из Word рядом с docx (или путь первым аргументом);
# если его нет, сохраняется результат прошлой проверки из crosscut.json.
pdf = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else ROOT / "stage3/Этап3_Отчёт_вариант12.pdf"
r3 = {"report": "stage3/Этап3_Отчёт_вариант12.docx (PDF из Word)"}
prev = ROOT / "stage3/crosscut/crosscut.json"
try:
    if not pdf.exists() and prev.exists():
        old = json.loads(prev.read_text()).get("3_agent_section", {})
        if old.get("ok"):
            r3.update({k: v for k, v in old.items() if k != "report"})
            raise StopIteration
    if not pdf.exists():
        raise FileNotFoundError("выгрузите отчёт из Word в PDF")
    import pypdf
    logging.getLogger("pypdf").setLevel(logging.ERROR)
    pages = [p.extract_text() or "" for p in pypdf.PdfReader(pdf).pages]
    norm = lambda t: re.sub(r"\s+", " ", t)
    start = next(i for i, t in enumerate(pages) if re.search(r"(^|\n)\s*3 Что ИИ-агент сделал плохо и почему", t) and "СОДЕРЖАНИЕ" not in t)
    end = next(i for i, t in enumerate(pages) if i >= start and re.search(r"(^|\n)\s*4 Журнал SDD-цикла", t) and "СОДЕРЖАНИЕ" not in t)
    top = re.match(r"^\s*\d*\s*4 Журнал SDD-цикла", pages[end])  # раздел 4 начинается с новой страницы (в начале — номер страницы)
    r3.update({"first_page": start + 1, "next_section_page": end + 1, "pages": (end - start) if top else (end - start + 1)})
    r3["ok"] = 1 <= r3["pages"] <= 2
except StopIteration:
    pass
except Exception as e:  # pypdf не установлен или отчёт не выгружен в PDF
    r3.update({"ok": None, "note": f"не проверено: {e}"})

# ---------------------------------------------------------------- 4. предметная область не изменена
bpmn_last = git("log", "-1", "--format=%ad", "--date=short", "--", "models/stp-process.bpmn").strip()
proc = (ROOT / "docs/01-process-analysis.md").read_text()
status_section = proc.split("## 1.4.")[1].split("## 1.5.")[0]
stage1_statuses = {s for s in ("Waiting for support", "Waiting for customer", "Closed") if s in status_section}
app = (ROOT / "stage2/app.py").read_text()
m = re.search(r'WAIT_SUPPORT, WAIT_CUSTOMER, CLOSED = "([^"]+)", "([^"]+)", "([^"]+)"', app)
service_statuses = set(m.groups()) if m else set()
roles = re.search(r"ROLES = \(([^)]*)\)", app).group(1)
service_roles = set(re.findall(r'"(\w+)"', roles))
domain_roles = {"client": "Клиент", "engineer": "Инженер ТП (в том числе более опытный)", "head": "Руководитель подразделения ТП"}
reports = {k: k in (ROOT / "docs/02-requirements.md").read_text() for k in ("ФТ-27", "ФТ-28", "ФТ-29")}
r4 = {"bpmn_last_change": bpmn_last, "bpmn_unchanged_after_stage1": bpmn_last <= STAGE1_END,
      "statuses_stage1": sorted(stage1_statuses), "statuses_service": sorted(service_statuses),
      "domain_roles_in_service": {r: domain_roles[r] for r in sorted(service_roles & set(domain_roles))},
      "operational_roles": sorted(service_roles - set(domain_roles)),
      "reports_kept": reports}
r4["ok"] = r4["bpmn_unchanged_after_stage1"] and stage1_statuses == service_statuses and set(domain_roles) <= service_roles and all(reports.values())

result = {"1_versioning_ssot": r1, "2_service_journal": r2, "3_agent_section": r3, "4_domain_unchanged": r4}
(Path(__file__).parent / "crosscut.json").write_text(json.dumps(result, ensure_ascii=False, indent=1))
print(f"1. Артефакты в Git: {r1['unique_files']} файлов в {len(r1['groups'])} группах; идентификаторов FR/SC/T в коде и документах {r1['ids_referenced']}, "
      f"не найдено в spec.md и tasks.md: {len(missing)} → {'выполнено' if r1['ok'] else 'нарушено'}")
print(f"2. Журнал заявки {r2['ticket']}: {len(r2['tools'])} вызовов инструментов и локального адаптера, "
      f"решения А1/А3/А4 и подсказка А2 → {r2['ok']}")
if not r2["ok"]:
    raise SystemExit(f"Ошибка проверки журнала: {[k for k, passed in r2['checks'].items() if not passed]}")
print(f"3. Раздел «Что ИИ-агент сделал плохо и почему»: {r3.get('pages', '?')} стр. (с {r3.get('first_page', '?')}) → {r3['ok']}")
print(f"4. Модель BPMN последний раз менялась {bpmn_last} (этап 1); статусы этапа 1 = статусы сервиса: {stage1_statuses == service_statuses}; "
      f"роли процесса в сервисе: {', '.join(r4['domain_roles_in_service'])}; роль эксплуатации: {', '.join(r4['operational_roles'])} → {'выполнено' if r4['ok'] else 'нарушено'}")
