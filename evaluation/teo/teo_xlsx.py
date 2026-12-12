"""Выгрузка модели ТЭО в Excel: допущения, трудоёмкость, график, эксплуатация, TCO, денежный поток с формулами NPV,
чувствительность, сценарии разработки, SLO/SLI прототипа."""
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

HEAD = PatternFill("solid", fgColor="1D2B3A")
CRIT = PatternFill("solid", fgColor="C8692A")
BAR = PatternFill("solid", fgColor="2B63C6")
SOFT = PatternFill("solid", fgColor="F6F5F1")
THIN = Border(bottom=Side(style="thin", color="D0D0D0"))
MONEY = '# ##0" ₽"'
SCEN = {"S0": "Как есть (без ИУС)", "S1": "ИУС без ИИ-ассистента", "S2": "ИУС + ИИ, модель на своём сервере", "S3": "ИУС + ИИ, облачная модель (API)"}


def sheet(wb, title, head, widths):
    ws = wb.create_sheet(title)
    ws.append(head)
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = w
        c = ws.cell(1, i)
        c.fill, c.font, c.alignment = HEAD, Font(color="FFFFFF", bold=True), Alignment(wrap_text=True, vertical="center")
    ws.freeze_panes = "A2"
    return ws


def write(result, a, path):
    wb = Workbook()
    wb.remove(wb.active)

    ws = sheet(wb, "Допущения", ["Группа", "Параметр", "Значение", "Единица", "Источник"], [16, 22, 14, 26, 90])
    for group, items in a.items():
        if group.startswith("_"):
            continue
        for key, v in items.items():
            if key.startswith("_"):
                continue
            ws.append([group, key, v["value"], v["unit"], v["source"]])
            ws.cell(ws.max_row, 5).alignment = Alignment(wrap_text=True)
    ws.append([])
    ws.append(["", "Пересчёт: изменить evaluation/teo/assumptions.json и выполнить python3 evaluation/teo/teo.py"])

    dev = result["development"]["S2_S3"]
    ws = sheet(wb, "Трудоёмкость", ["Вид работ", "Роль", "Часы", "Стоимость, ₽"], [46, 12, 10, 16])
    for i in dev["items"]:
        ws.append([i["work"], i["role"], i["hours"], i["cost"]])
        ws.cell(ws.max_row, 4).number_format = MONEY
    n = ws.max_row
    ws.append(["Итого", "", f"=SUM(C2:C{n})", f"=SUM(D2:D{n})"])
    ws.cell(ws.max_row, 4).number_format = MONEY
    ws.cell(ws.max_row, 1).font = Font(bold=True)
    ws.append([])
    ws.append(["Фаза tasks.md", "Задач", "Часы реализации и тестов"])
    names = {1: "Подготовка окружения", 2: "Базовые компоненты", 3: "US1 Регистрация и уведомления", 4: "US2 Контроль SLA",
             5: "US3 Назначение и эскалация", 6: "US4 Закрытие и возобновление", 7: "US5 Отчётность", 8: "US6 ИИ-ассистент", 9: "Сквозные задачи"}
    for ph, hours in dev["phases"].items():
        ws.append([f"{ph}. {names[int(ph)]}", result["tasks"][ph], hours])

    sch = result["schedule"]
    weeks = int(sch["weeks"]) + 1
    ws = sheet(wb, "График", ["Код", "Работа", "Зависит от", "Недель", "Начало, нед.", "Конец, нед.", "Дата начала", "Дата окончания", "Критический путь"]
               + [str(w + 1) for w in range(weeks)], [6, 42, 10, 8, 10, 10, 12, 14, 10] + [2.6] * weeks)
    for r in sch["rows"]:
        ws.append([r["key"], r["name"], ", ".join(r["deps"]), r["weeks"], r["start"], r["end"], r["date_start"], r["date_end"], "да" if r["critical"] else ""])
        for w in range(int(r["start"]), int(round(r["end"] + 0.49))):
            ws.cell(ws.max_row, 10 + w).fill = CRIT if r["critical"] else BAR
    ws.append([])
    ws.append(["", f"Срок проекта: {sch['weeks']} нед., с 11.01.2027 по {sch['end']}; критический путь: {' → '.join(sch['critical'])}"])

    ws = sheet(wb, "Эксплуатация", ["Статья в год, ₽"] + [SCEN[s] for s in SCEN], [52, 18, 18, 22, 22])
    rows = [("Труд инженеров и руководителя в меняющихся шагах", "labor"), ("Проверка предложений ИИ человеком", "human_review"),
            ("Инфраструктура ИУС", "infra"), ("Harness: песочница, журнал, наблюдаемость ИИ", "harness"),
            ("Модель: сервер с GPU или вызовы API", "model"), ("Мониторинг, разметка, переобучение ИИ", "ai_ops"),
            ("Переаттестация при смене версии модели", "model_update"),
            ("Сопровождение и развитие ИУС", "maintenance")]
    for name, key in rows:
        ws.append([name] + [result["operations"][s][key] for s in SCEN])
        for c in range(2, 6):
            ws.cell(ws.max_row, c).number_format = MONEY
    ws.append(["Итого в год"] + [f"=SUM({get_column_letter(c)}2:{get_column_letter(c)}{len(rows) + 1})" for c in range(2, 6)])
    for c in range(2, 6):
        ws.cell(ws.max_row, c).number_format = MONEY
    ws.append(["Заявок в год"] + [result["operations"][s]["tickets"] for s in SCEN])
    ws.append(["Стоимость обработки заявки, ₽"] + [f"={get_column_letter(c)}{len(rows) + 2}/{get_column_letter(c)}{len(rows) + 3}" for c in range(2, 6)])
    for c in range(2, 6):
        ws.cell(ws.max_row, c).number_format = '0.00" ₽"'

    ws = sheet(wb, "TCO 3 года", ["Статья, ₽"] + [SCEN[s] for s in SCEN], [52, 18, 18, 22, 22])
    items = list(result["tco"]["S3"]["items"])
    for it in items:
        ws.append([it] + [result["tco"][s]["items"][it] for s in SCEN])
        for c in range(2, 6):
            ws.cell(ws.max_row, c).number_format = MONEY
    ws.append(["TCO за 3 года"] + [f"=SUM({get_column_letter(c)}2:{get_column_letter(c)}{len(items) + 1})" for c in range(2, 6)])
    for c in range(2, 6):
        ws.cell(ws.max_row, c).number_format = MONEY
        ws.cell(ws.max_row, c).font = Font(bold=True)

    ws = sheet(wb, "Денежный поток", ["Сценарий относительно «как есть»", "Год 0", "Год 1", "Год 2", "Год 3", "NPV", "IRR", "Окупаемость, лет"], [44, 15, 15, 15, 15, 16, 9, 14])
    rate = a["general"]["discount_rate"]["value"]
    ws.append(["Ставка дисконтирования", rate])
    for s in ("S1", "S2", "S3"):
        cf = result["cashflow"][s]
        ws.append([SCEN[s]] + cf["flows"] + [None, cf["irr"], cf["dpp_years"]])
        r = ws.max_row
        ws.cell(r, 6).value = f"=B{r}+NPV($B$2,C{r}:E{r})"
        for c in range(2, 7):
            ws.cell(r, c).number_format = MONEY
    ws.append([])
    ws.append(["ИИ-контур относительно «ИУС без ИИ»"])
    for s in ("S2", "S3"):
        cf = result["ai_increment"][s]
        ws.append([SCEN[s]] + cf["flows"] + [None, cf["irr"], cf["dpp_years"]])
        r = ws.max_row
        ws.cell(r, 6).value = f"=B{r}+NPV($B$2,C{r}:E{r})"
        for c in range(2, 7):
            ws.cell(r, c).number_format = MONEY
    ws.append([])
    ws.append([f"Год 0 — разработка и внедрение; годы 1–3 — экономия труда минус дополнительная эксплуатация; в год 1 эффект {a['general']['first_year_effect']['value'] * 100:.0f} % (освоение и пилот)."])
    ws.append([])
    ws.append(["ИУС без ИИ (S1) оправдана сама по себе, если нефинансовый эффект (SLA, штрафы, отток) не меньше, ₽ в год", result["s1_required_benefit"]])
    ws.cell(ws.max_row, 2).number_format = MONEY
    ws.append(["S1 — платформа ИИ-контура: решение принимается между S0 и S2 или S3, S1 отделяет эффект ИИ-контура"])

    ws = sheet(wb, "Чувствительность", ["Допущение", "Нижнее значение", "Верхнее значение", "NPV при нижнем", "NPV при верхнем"], [44, 16, 16, 18, 18])
    sens = result["sensitivity"]["S3"]
    ws.append([f"NPV ИИ-контура (облачная модель) к ИУС без ИИ: {sens['npv']:,} ₽".replace(",", " ")])
    for r in sens["rows"]:
        ws.append([r["factor"], r["low"], r["high"], r["npv_low"], r["npv_high"]])
        ws.cell(ws.max_row, 4).number_format = ws.cell(ws.max_row, 5).number_format = MONEY
    ws.append([])
    b = result["breakeven"]
    ws.append(["Безубыточность ИИ-контура (облачная модель): заявок в день", b["S3_tickets_per_day"]])
    ws.append(["Безубыточность ИИ-контура (облачная модель): доля полезных черновиков", b["S3_draft_useful"]])

    mc = result["monte_carlo"]
    ws = sheet(wb, "Монте-Карло", ["Сравнение", "Среднее NPV", "P5", "P50", "P95", "P(NPV > 0) = P(окупаемость ≤ 3 лет)", ""], [40, 16, 16, 16, 16, 18, 60])
    names = {"S3/S0": "S3 облачная модель к «как есть»", "S2/S0": "S2 свой сервер к «как есть»", "S1/S0": "S1 без ИИ к «как есть»",
             "S3/S1": "ИИ-контур S3 к ИУС без ИИ", "S2/S1": "ИИ-контур S2 к ИУС без ИИ"}
    for key, v in mc["pairs"].items():
        ws.append([names[key], v["mean"], v["p5"], v["p50"], v["p95"], v["p_positive"]])
        for c in range(2, 6):
            ws.cell(ws.max_row, c).number_format = MONEY
        ws.cell(ws.max_row, 6).number_format = "0.0%"
    ws.append([])
    ws.append([f"{mc['runs']} прогонов, генератор с начальным значением {mc['seed']}; треугольное распределение min–база–max для каждого допущения"])
    ws.append(["Допущение", "min", "база", "max", "Влияние на NPV S3/S1 (ранговая корреляция)", "Влияние на NPV S3/S0", "Источник значения и диапазона"])
    rho1 = {d["path"]: d["rho"] for d in mc["drivers_S3_S1"]}
    rho0 = {d["path"]: d["rho"] for d in mc["drivers_S3_S0"]}
    for i in sorted(mc["inputs"], key=lambda i: -abs(rho0[i["path"]])):
        g, k = i["path"].split(".", 1)
        ws.append([i["path"], i["min"], i["mode"], i["max"], rho1[i["path"]], rho0[i["path"]], a[g][k].get("source", "")])
    an = result["ai_native_mc"]
    ws.append([])
    ws.append(["AI-native к классике: вероятность меньшей стоимости", an["p_cheaper"]])
    ws.cell(ws.max_row, 2).number_format = "0.0%"
    ws.append(["AI-native к классике: вероятность меньшего срока", an["p_faster"]])
    ws.cell(ws.max_row, 2).number_format = "0.0%"
    ws.append(["Отношение стоимости AI-native к классике: P5 / P50 / P95", an["cost_ratio"]["p5"], an["cost_ratio"]["p50"], an["cost_ratio"]["p95"]])

    ws = sheet(wb, "Классика и AI-native", ["Сценарий разработки", "Часы", "Стоимость, ₽", "Недель", "Окончание"], [36, 10, 16, 10, 14])
    for name, v in result["dev_scenarios"].items():
        ws.append([name, v["hours"], v["cost"], v["weeks"], v["end"]])
        ws.cell(ws.max_row, 3).number_format = MONEY

    slo = result.get("slo")
    if slo:
        ws = sheet(wb, "SLO и SLI прототипа", ["Требование (SLO)", "Цель", "Измерено (SLI)", "Выполняется"], [60, 10, 14, 12])
        for r in slo["slo"]:
            ws.append([r["text"], r["target"], r["value"], "да" if r["met"] else "нет"])
        ws.append([])
        ws.append(["Операция", "Запросов", "p50, с", "p95, с"])
        for op, v in slo["operations"].items():
            ws.append([op, v["requests"], v["p50_s"], v["p95_s"]])
    for w in wb.worksheets:
        for row in w.iter_rows(min_row=2):
            for c in row:
                c.border = THIN
    wb.save(path)
