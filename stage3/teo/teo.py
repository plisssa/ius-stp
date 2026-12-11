"""Модель ТЭО ИУС СТП (вариант 12): трудоёмкость и стоимость разработки, график, TCO за 3 года по сценариям,
эффект, NPV, срок окупаемости, стоимость обработки заявки, сравнение «классика / AI-native», чувствительность.

Исходные данные — assumptions.json (значение, единица, источник), задачи — specs/001-stp-ticket-processing/tasks.md,
замеры — stage2/eval и stage3/slo/slo_results.json. Результат — results.json и ТЭО_ИУС_СТП_вариант12.xlsx.
Запуск из корня репозитория: python3 stage3/teo/teo.py
"""
import copy
import json
import re
from datetime import date, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
TASKS = ROOT / "specs" / "001-stp-ticket-processing" / "tasks.md"
BASE = json.loads((HERE / "assumptions.json").read_text())
START = date(2027, 1, 11)
SCENARIOS = {"S0": "Как есть (без ИУС)", "S1": "ИУС без ИИ-ассистента", "S2": "ИУС + ИИ, модель на своём сервере", "S3": "ИУС + ИИ, облачная модель (API)"}
PHASES = {1: "Подготовка окружения", 2: "Базовые компоненты", 3: "US1 Регистрация и уведомления", 4: "US2 Контроль SLA",
          5: "US3 Назначение и эскалация", 6: "US4 Закрытие и возобновление", 7: "US5 Отчётность", 8: "US6 ИИ-ассистент", 9: "Сквозные задачи"}


def get(a, path):
    group, key = path.split(".")
    return a[group][key]["value"]


def rate(a, role):
    """Стоимость часа: зарплата со взносами / норма часов; для проектных работ — на продуктивный час."""
    return a["salary"][role]["value"] * (1 + get(a, "general.insurance")) / get(a, "general.hours_per_month")


def prate(a, role):
    return rate(a, role) / get(a, "general.productive_share")


def engineer_rate(a):
    n = {lvl: get(a, f"staff.engineers_{lvl}") for lvl in ("L1", "L2", "L3")}
    monthly = sum(n[l] * a["salary"]["engineer_" + l]["value"] for l in n) / sum(n.values())
    return monthly * (1 + get(a, "general.insurance")) / get(a, "general.hours_per_month")


# ---------------------------------------------------------------- трудоёмкость разработки
def tasks():
    phase, out = None, {}
    for line in TASKS.read_text().splitlines():
        m = re.match(r"## Phase (\d+)", line)
        if m:
            phase = int(m.group(1))
            continue
        m = re.match(r"- \[.\] (T\d+) (.*)", line)
        if m and phase and phase <= 9:  # фазы 1–9 — план целевой системы; фаза 10 — backfill прототипа
            kind = "test" if re.search(r"\]\s*(Тест|Набор)|^(Тест|Набор)", m.group(2)) else "impl"
            out.setdefault(phase, []).append((m.group(1), kind))
    return out


def phase_hours(a, ai=None):
    """Часы реализации и тестов по фазам tasks.md; ai — коэффициенты AI-native."""
    k = (lambda key: a["ai_native"][key]["value"]) if ai == "base" else (lambda key: a["ai_native"][key][ai]) if ai else (lambda key: 1.0)
    out = {}
    for ph, items in tasks().items():
        h = 0.0
        for _, kind in items:
            if kind == "test":
                h += get(a, "devnorms.test") * k("test")
            elif ph == 1:
                h += get(a, "devnorms.setup") * k("impl")
            elif ph == 8:
                h += get(a, "devnorms.impl_ai") * k("impl")
            elif ph == 9:
                h += get(a, "devnorms.polish") * k("impl")
            else:
                h += get(a, "devnorms.impl") * k("impl")
        out[ph] = round(h, 1)
    return out


def development(a, with_ai=True, mode=None):
    """Трудоёмкость и стоимость разработки по видам работ. mode: None — классика, 'base'/'low'/'high' — AI-native."""
    coef = (lambda key: 1.0) if mode is None else (lambda key: a["ai_native"][key]["value"] if mode == "base" else a["ai_native"][key][mode])
    ph = phase_hours(a, mode)
    if not with_ai:
        ph = {k: v for k, v in ph.items() if k != 8}
    impl = sum(ph.values())
    rows = [
        ("Анализ и спецификация", "analyst", get(a, "devnorms.analysis") * coef("analysis")),
        ("Архитектура и макеты", "developer", get(a, "devnorms.architecture") * coef("architecture")),
        ("Реализация и тесты по tasks.md", "developer", impl),
        ("Системные испытания", "qa", get(a, "devnorms.qa_share") * impl),
        ("Окружения, CI, мониторинг", "devops", get(a, "devnorms.devops")),
        ("Документация", "analyst", get(a, "devnorms.docs") * coef("docs")),
    ]
    if with_ai:
        rows += [("Классификатор и замеры качества ИИ", "ml", get(a, "devnorms.ml_build")),
                 ("Модель угроз и набор атак", "developer", get(a, "devnorms.security"))]
    if mode is None:
        rows.append(("Переделки после испытаний", "developer", get(a, "ai_native.rework_classic") * impl))
    else:
        rows.append(("Проверка кода агента человеком", "developer", coef("review_extra") * impl))
        rows.append(("Переделки после испытаний", "developer", coef("rework_ai") * impl))
    work = sum(h for _, _, h in rows)
    rows.append(("Управление проектом", "pm", get(a, "devnorms.pm_share") * work))
    items = [{"work": w, "role": r, "hours": round(h), "cost": round(h * prate(a, r))} for w, r, h in rows]
    cost = sum(i["cost"] for i in items)
    extra = 0
    if mode is not None:  # подписка агента разработки на время работ
        months = schedule(a, with_ai, mode)["weeks"] / 4.33
        extra = round(get(a, "infra.agent_seat") * 4 * months)  # аналитик и три разработчика
        items.append({"work": "Агент разработки: подписка и вызовы модели", "role": "—", "hours": 0, "cost": extra})
    reserve = round((cost + extra) * get(a, "general.contingency"))
    items.append({"work": "Резерв на риски", "role": "—", "hours": 0, "cost": reserve})
    return {"items": items, "phases": ph, "hours": round(sum(i["hours"] for i in items)), "cost": round(cost + extra + reserve)}


# ---------------------------------------------------------------- график (метод критического пути)
def schedule(a, with_ai=True, mode=None):
    """Недели работ: часы / (исполнители × 40 ч × доля продуктивного времени). Ресурсные цепочки заданы зависимостями."""
    week = 40 * get(a, "general.productive_share")
    coef = (lambda key: 1.0) if mode is None else (lambda key: a["ai_native"][key]["value"] if mode == "base" else a["ai_native"][key][mode])
    ph = phase_hours(a, mode)
    rework = get(a, "ai_native.rework_classic") if mode is None else coef("rework_ai")
    review = 0 if mode is None else coef("review_extra")
    load = lambda h, people: h * (1 + rework + review) / (people * week)  # переделки и проверка кода идут внутри фаз
    gate = 0 if mode is None else get(a, "ai_native.gate_days") / 5
    items = [
        ("A", "Анализ процесса и спецификация (этап 1)", get(a, "devnorms.analysis") * coef("analysis") / week, []),
        ("B", "Архитектура и прототип (этап 2)", get(a, "devnorms.architecture") * coef("architecture") / week, ["A"]),
        ("C", PHASES[1], load(ph[1], 3), ["B"]),
        ("D", PHASES[2], load(ph[2], 3), ["C"]),
        ("E", PHASES[3], load(ph[3], 2), ["D"]),
        ("F", PHASES[4], load(ph[4], 2), ["E"]),
        ("G", PHASES[6], load(ph[6], 2), ["F"]),
        ("H", PHASES[5], load(ph[5], 1), ["D"]),
        ("I", PHASES[7], load(ph[7], 1), ["H"]),
    ]
    last = ["G", "I"]
    if with_ai:
        items.append(("J", PHASES[8], load(ph[8], 1.5), ["I", "E"]))
        last = ["G", "J"]
    items += [
        ("K", PHASES[9], load(ph[9], 3), last),
        ("L", "Системные испытания", 2.0, ["K"]),
        ("M", "Подготовка данных и обучение пользователей", 2.0, ["K"]),
        ("N", "Пилот на одной организации", 4.0, ["L", "M"]),
        ("O", "Ввод в эксплуатацию для всех организаций", 2.0, ["N"]),
    ]
    finish, rows = {}, []
    for key, name, dur, deps in items:
        dur = round(dur + (gate if key in "ABDEFGHIJKL" else 0), 1)
        start = max((finish[d] for d in deps), default=0.0)
        finish[key] = round(start + dur, 1)
        rows.append({"key": key, "name": name, "deps": deps, "weeks": dur, "start": round(start, 1), "end": finish[key]})
    # критический путь: от последней работы назад по зависимостям с совпадающим сроком
    path, cur = [], "O"
    index = {r["key"]: r for r in rows}
    while cur:
        path.append(cur)
        r = index[cur]
        cur = next((d for d in r["deps"] if abs(finish[d] - r["start"]) < 0.05), None)
    for r in rows:
        r["critical"] = r["key"] in path
        r["date_start"] = (START + timedelta(weeks=r["start"])).isoformat()
        r["date_end"] = (START + timedelta(weeks=r["end"])).isoformat()
    return {"rows": rows, "weeks": finish["O"], "critical": list(reversed(path)), "end": (START + timedelta(weeks=finish["O"])).isoformat()}


# ---------------------------------------------------------------- эксплуатация, эффект и TCO
def operations(a, scenario):
    """Годовые затраты процесса (только меняющиеся шаги) и эксплуатации по сценарию, ₽."""
    tickets = get(a, "general.tickets_per_day") * get(a, "general.working_days")
    er, hr, l2 = engineer_rate(a), rate(a, "head"), rate(a, "engineer_L2")
    pa, ps, pi = a["process_as_is"], a["process_system"], a["process_ai"]
    v = lambda d, k: d[k]["value"]
    out = {"tickets": tickets}
    if scenario == "S0":
        eng = v(pa, "check") + v(pa, "take") + v(pa, "notify_noise") + v(pa, "first_answer")
        head_min = v(pa, "head_share") * v(pa, "head_assign")
        head_h = v(pa, "sla_watch") * get(a, "general.working_days") + v(pa, "reports") * 12
        review = 0.0
    else:
        eng_base = v(ps, "take") + v(ps, "notify_noise")
        head_h = v(ps, "sla_watch") * get(a, "general.working_days") + v(ps, "reports") * 12
        if scenario == "S1":
            eng = eng_base + v(pa, "check") + v(pa, "first_answer")
            head_min = v(pa, "head_share") * v(pa, "head_assign")
            review = 0.0
        else:
            u = v(pi, "draft_useful")
            manual = (1 - u) * v(pa, "first_answer")  # неподходящий черновик — инженер пишет сам
            review_eng = v(pi, "check_review") + u * v(pi, "draft_review_ok") + (1 - u) * v(pi, "draft_review_bad")
            eng = eng_base + manual
            head_min = 0.0
            review = review_eng * tickets / 60 * er + v(pa, "head_share") * v(pi, "head_review") * tickets / 60 * hr
    out["labor"] = round(eng * tickets / 60 * er + head_min * tickets / 60 * hr + head_h * hr)
    out["human_review"] = round(review)  # проверка предложений ИИ человеком — новая статья TCO
    inf = a["infra"]
    infra = 0.0
    if scenario != "S0":
        infra = (inf["app_vm"]["value"] * inf["app_vm_count"]["value"] + inf["db"]["value"] + inf["backup"]["value"]
                 + inf["observability"]["value"]) * 12
    out["infra"] = round(infra)
    out["harness"] = round((inf["sandbox"]["value"] + inf["ai_log"]["value"] + inf["ai_observability"]["value"]) * 12) if scenario in ("S2", "S3") else 0
    drafts = tickets * (1 + v(pi, "followup_share"))
    out["model"] = {"S2": round(inf["gpu"]["value"] * 12),
                    "S3": round(drafts * inf["llm_tokens"]["value"] / 1000 * inf["llm_price"]["value"])}.get(scenario, 0)
    ao = a["ai_ops"]
    if scenario in ("S2", "S3"):
        label_h = (ao["sample_week"]["value"] * 52 + ao["retrain_per_year"]["value"] * ao["retrain_label"]["value"]) * ao["label_min"]["value"] / 60
        out["ai_ops"] = round(ao["ml_fte"]["value"] * a["salary"]["ml"]["value"] * (1 + get(a, "general.insurance")) * 12
                              + label_h * l2 + ao["redteam_hours"]["value"] * 4 * prate(a, "developer")
                              + ao["gate_hours_month"]["value"] * 12 * hr)
    else:
        out["ai_ops"] = 0
    dev = development(a, with_ai=scenario in ("S2", "S3"))["cost"] if scenario != "S0" else 0
    out["maintenance"] = round(dev * get(a, "general.maintenance_share"))
    out["opex"] = out["infra"] + out["harness"] + out["model"] + out["ai_ops"] + out["maintenance"]
    out["per_ticket"] = {"process": round((out["labor"] + out["human_review"]) / tickets, 2),
                         "it": round(out["opex"] / tickets, 2),
                         "model": round(out["model"] / tickets, 3)}
    return out


def implementation(a, scenario):
    if scenario == "S0":
        return 0
    im = a["implementation"]
    engineers = sum(get(a, f"staff.engineers_{l}") for l in ("L1", "L2", "L3")) + get(a, "staff.heads")
    cost = (im["data_prep"]["value"] * prate(a, "analyst") + im["trainer_hours"]["value"] * prate(a, "analyst")
            + engineers * im["training_hours"]["value"] * engineer_rate(a) + im["pilot_dev"]["value"] * prate(a, "developer"))
    if scenario in ("S2", "S3"):
        cost += im["labeling"]["value"] * a["ai_ops"]["label_min"]["value"] / 60 * rate(a, "engineer_L2")
    return round(cost)


def cashflow(a, scenario, base="S0"):
    """Денежный поток относительно базового сценария: год 0 — разработка и внедрение, годы 1–3 — экономия минус эксплуатация.
    В первый год эффект 70 % — освоение системы и пилот."""
    years = int(get(a, "general.horizon_years"))
    r = get(a, "general.discount_rate")
    op, ob = operations(a, scenario), operations(a, base)
    capex = (development(a, with_ai=scenario in ("S2", "S3"))["cost"] if scenario != "S0" else 0) + implementation(a, scenario)
    if base != "S0":
        capex -= development(a, with_ai=base in ("S2", "S3"))["cost"] + implementation(a, base)
    saving = (ob["labor"] + ob["human_review"]) - (op["labor"] + op["human_review"])
    extra_opex = op["opex"] - ob["opex"]
    flows = [-capex] + [round(saving * (0.7 if y == 1 else 1.0) - extra_opex) for y in range(1, years + 1)]
    npv = sum(f / (1 + r) ** t for t, f in enumerate(flows))
    disc = [f / (1 + r) ** t for t, f in enumerate(flows)]
    acc, dpp = 0.0, None
    for t, f in enumerate(disc):
        if acc < 0 <= acc + f and t > 0:
            dpp = round(t - 1 + (-acc) / f, 1)
        acc += f
    invest = capex + extra_opex * years
    return {"capex": round(capex), "saving": round(saving), "extra_opex": round(extra_opex), "flows": flows,
            "npv": round(npv), "pi": round(1 + npv / capex, 2) if capex > 0 else None, "dpp_years": dpp,
            "roi": round((sum(flows[1:]) - capex) / capex, 2) if capex > 0 else None, "irr": irr(flows),
            "tco": round(capex + op["opex"] * years + op["human_review"] * years)}


def irr(flows):
    lo, hi = -0.99, 10.0
    f = lambda r: sum(x / (1 + r) ** t for t, x in enumerate(flows))
    if f(lo) * f(hi) > 0:
        return None
    for _ in range(200):
        mid = (lo + hi) / 2
        if f(lo) * f(mid) <= 0:
            hi = mid
        else:
            lo = mid
    return round(mid, 3)


def tco(a, scenario):
    """TCO за горизонт по статьям, ₽ (без дисконтирования)."""
    years = int(get(a, "general.horizon_years"))
    op = operations(a, scenario)
    dev = development(a, with_ai=scenario in ("S2", "S3"))["cost"] if scenario != "S0" else 0
    items = {"Разработка": dev, "Внедрение": implementation(a, scenario), "Инфраструктура ИУС": op["infra"] * years,
             "Сопровождение и развитие": op["maintenance"] * years, "Модель: сервер или вызовы API": op["model"] * years,
             "Harness: песочница, журнал, наблюдаемость ИИ": op["harness"] * years,
             "Проверка предложений ИИ человеком (human-gate)": op["human_review"] * years,
             "Мониторинг, разметка, переобучение ИИ": op["ai_ops"] * years}
    return {"items": items, "total": sum(items.values())}


# ---------------------------------------------------------------- чувствительность
def varied(path, value):
    a = copy.deepcopy(BASE)
    group, key = path.split(".")
    a[group][key]["value"] = value
    return a


def sensitivity(scenario="S3", base="S1"):
    """Разброс NPV ИИ-контура (scenario относительно base) при изменении одного допущения."""
    b = BASE
    tests = [
        ("Заявок в день", "general.tickets_per_day", 350, 650),
        ("Доля полезных черновиков А4", "process_ai.draft_useful", 0.40, 0.75),
        ("Время составления первого ответа, мин", "process_as_is.first_answer", 4.0, 8.0),
        ("Зарплата инженера L1", "salary.engineer_L1", 72000, 108000),
        ("Проверка полезного черновика, мин", "process_ai.draft_review_ok", 2.5, 1.0),
        ("Ставка дисконтирования", "general.discount_rate", 0.22, 0.14),
        ("Ставка инженера ML на сопровождение ИИ", "ai_ops.ml_fte", 0.4, 0.1),
        ("Цена модели, ₽ за 1000 токенов" if scenario == "S3" else "Сервер с GPU, ₽/мес",
         "infra.llm_price" if scenario == "S3" else "infra.gpu", *((2.4, 0.4) if scenario == "S3" else (125500, 21000))),
    ]
    base_npv = cashflow(b, scenario, base)["npv"]
    rows = []
    for name, path, low, high in tests:
        rows.append({"factor": name, "path": path, "low": low, "high": high,
                     "npv_low": cashflow(varied(path, low), scenario, base)["npv"],
                     "npv_high": cashflow(varied(path, high), scenario, base)["npv"]})
    rows.sort(key=lambda r: -abs(r["npv_high"] - r["npv_low"]))
    return {"scenario": scenario, "base": base, "npv": base_npv, "rows": rows}


def breakeven(path, lo, hi, scenario="S3", base="S1"):
    """Значение допущения, при котором NPV ИИ-контура равен нулю (бисекция)."""
    f = lambda x: cashflow(varied(path, x), scenario, base)["npv"]
    if f(lo) * f(hi) > 0:
        return None
    for _ in range(60):
        mid = (lo + hi) / 2
        if f(lo) * f(mid) <= 0:
            hi = mid
        else:
            lo = mid
    return round(mid, 3)


# ---------------------------------------------------------------- классика и AI-native
def dev_scenarios(a):
    out = {}
    for name, mode in (("Классическая разработка", None), ("AI-native (SDD + агент)", "base"),
                       ("AI-native, лучший случай", "low"), ("AI-native, худший случай", "high")):
        d, s = development(a, True, mode), schedule(a, True, mode)
        out[name] = {"hours": d["hours"], "cost": d["cost"], "weeks": s["weeks"], "end": s["end"], "items": d["items"]}
    return out


def main():
    a = BASE
    slo_file = ROOT / "stage3" / "slo" / "slo_results.json"
    slo = json.loads(slo_file.read_text()) if slo_file.exists() else None
    result = {
        "rates": {r: round(rate(a, r)) for r in a["salary"]} | {"engineer_avg": round(engineer_rate(a))},
        "tasks": {ph: len(v) for ph, v in tasks().items()},
        "development": {"S1": development(a, False), "S2_S3": development(a, True)},
        "schedule": schedule(a, True),
        "schedule_no_ai": schedule(a, False),
        "operations": {s: operations(a, s) for s in SCENARIOS},
        "implementation": {s: implementation(a, s) for s in SCENARIOS},
        "tco": {s: tco(a, s) for s in SCENARIOS},
        "cashflow": {s: cashflow(a, s) for s in ("S1", "S2", "S3")},
        "ai_increment": {s: cashflow(a, s, "S1") for s in ("S2", "S3")},
        "sensitivity": {"S3": sensitivity("S3"), "S2": sensitivity("S2")},
        "breakeven": {"S3_tickets_per_day": breakeven("general.tickets_per_day", 20, 2000),
                      "S3_draft_useful": breakeven("process_ai.draft_useful", 0.0, 1.0),
                      "S2_tickets_per_day": breakeven("general.tickets_per_day", 20, 5000, "S2"),
                      "S2_draft_useful": breakeven("process_ai.draft_useful", 0.0, 1.0, "S2")},
        "dev_scenarios": dev_scenarios(a),
        "slo": slo,
    }
    (HERE / "results.json").write_text(json.dumps(result, ensure_ascii=False, indent=1))
    import teo_xlsx
    teo_xlsx.write(result, a, HERE / "ТЭО_ИУС_СТП_вариант12.xlsx")
    c = result["cashflow"]
    print("Разработка S1/S2:", result["development"]["S1"]["cost"], result["development"]["S2_S3"]["cost"],
          "ч", result["development"]["S2_S3"]["hours"], "недель", result["schedule"]["weeks"], "до", result["schedule"]["end"])
    for s in c:
        print(s, SCENARIOS[s], "NPV", c[s]["npv"], "DPP", c[s]["dpp_years"], "IRR", c[s]["irr"], "TCO", result["tco"][s]["total"])
    for s, v in result["ai_increment"].items():
        print("ИИ-контур", s, "к S1: NPV", v["npv"], "DPP", v["dpp_years"], "экономия", v["saving"], "доп. эксплуатация", v["extra_opex"])
    print("Безубыточность:", result["breakeven"])
    for k, v in result["dev_scenarios"].items():
        print(k, v["hours"], "ч", v["cost"], "₽", v["weeks"], "нед.")


if __name__ == "__main__":
    main()
