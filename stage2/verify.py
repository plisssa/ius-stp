"""Регрессионная проверка на временной базе; запускается из корня проекта при работающей Ollama с моделью."""
import json
import sqlite3
import tempfile
import time
from datetime import datetime
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo

import app
import classifier

app.DEMO_HISTORY = False  # основная проверка — на чистых данных; история проверяется отдельно в конце
app.AUTO_ASSIST = False  # фоновые предложения проверяются отдельно, синхронным вызовом auto_assist

with tempfile.TemporaryDirectory() as directory:
    app.DB = str(Path(directory) / "test.sqlite")
    app.observe.LOG = Path(directory) / "app.jsonl"
    app.init()
    db = app.connect()

    moscow = ZoneInfo("Europe/Moscow")
    at = lambda text: datetime.strptime(text, "%Y-%m-%d %H:%M").replace(tzinfo=moscow).timestamp()
    for start, priority, expected in (("2026-11-26 16:00", "P2", "2026-11-27 11:00"), ("2026-11-27 17:30", "P3", "2026-11-30 16:30"),
                                      ("2026-12-30 17:00", "P4", "2027-01-13 14:00")):
        assert app.deadline("ORG-A", priority, at(start)) == at(expected), (start, priority)
    assert app.deadline("ORG-B", "P1", at("2026-11-28 12:00")) == at("2026-11-28 13:00")
    assert app.working_days_between("ORG-A", at("2026-11-27 12:00"), at("2026-12-02 12:00")) == 3
    print("Срок SLA: рабочие часы, выходные и праздники ORG-A, календарные часы ORG-B, рабочие дни для закрытия")

    t = app.ticket_row(db, "ES-9101")
    assert t["status"] == app.WAIT_SUPPORT and t["assignee"] is None and t["deadline"] == app.deadline("ORG-A", "P2", t["registered"])
    assert db.execute("SELECT event FROM audit WHERE ticket='ES-9101'").fetchone()[0] == "Регистрация"
    print("Новая заявка: Waiting for support, Unassigned, срок от момента регистрации")

    assert classifier.available(), "Нет ml/model.json"
    kinds = {r[0] for r in db.execute("SELECT kind FROM proposals WHERE ticket='ES-9101'")}
    assert "A1" in kinds and kinds <= {"A1", "A2"}  # А2 ниже порога уверенности не показывается (ИИ-08)
    guess = classifier.predict("После обновления приложение падает при запуске, ошибка доступа к базе данных")
    assert guess["type"]["label"] in app.TYPES and guess["priority"]["label"] in app.PRIORITIES
    print("Классификатор: предложения созданы при регистрации, пример:", guess["type"]["label"], guess["priority"]["label"])
    leak = app.priority_rules.estimate("Утечка данных пациентов", "Обнаружен несанкционированный доступ к медицинским данным больницы.", "Ошибка")
    ask = app.priority_rules.estimate("Интеграция с CRM", "Не могли бы вы предоставить подробную информацию об интеграции с CRM?", "Вопрос по функционалу")
    assert leak["label"] == "P1" and leak["reasons"] and ask["label"] == "P4", (leak, ask)
    with app.tx(db):
        p1 = app.register(db, "ORG-A", "client1", "Клиент Один", "Утечка данных пациентов", "Обнаружен несанкционированный доступ к медицинским данным.", "Подключение", "Ошибка", "P3", "портал", quiet=True)
    a2 = db.execute("SELECT draft, reason FROM proposals WHERE ticket=? AND kind='A2'", (p1,)).fetchone()
    assert a2["draft"] == "P1" and "несанкционированный доступ" in a2["reason"], dict(a2)
    print("А2: правила приоритизации — P1 для утечки данных с обоснованием, P4 для запроса информации")
    shown = app.read_tool("tickets.get", {"id": p1})
    with app.tx(db):
        pii = app.register(db, "ORG-A", "client1", "Клиент Один", "Не входит в систему", "Пишите на ivan@corp.ru или +7 912 345-67-89, сервер 10.0.0.15", "Вход", "Ошибка", "P3", "портал", quiet=True)
    masked = app.read_tool("tickets.get", {"id": pii})["body"]
    assert "@" not in masked and "345" not in masked and "10.0.0.15" not in masked and "[e-mail]" in masked, masked
    a1 = db.execute("SELECT reason FROM proposals WHERE ticket=? AND kind='A1'", (pii,)).fetchone()
    assert a1 and a1[0], "у А1 нет обоснования"
    with app.tx(db):
        ver = app.register(db, "ORG-A", "client1", "Клиент Один", "Версии", "Когда выйдет версия 5.3 с поддержкой выгрузки в XLSX?", "Обновление", "Вопрос по функционалу", "P4", "портал", quiet=True)
    assert db.execute("SELECT draft FROM proposals WHERE ticket=? AND kind='A1'", (ver,)).fetchone()[0] == "Вопрос о версиях"
    print("ИИ-09: e-mail, телефон и IP замаскированы до передачи в модель; ИИ-05: у А1 есть обоснование; ИИ-01: тип «Вопрос о версиях»")

    with app.tx(db):
        db.execute("INSERT OR REPLACE INTO settings VALUES('ai.threshold','0.99')")
        low = app.register(db, "ORG-A", "client1", "Клиент Один", "Порог", "Медленно открывается отчёт за месяц", "Производительность", "Ошибка", "P3", "портал", quiet=True)
        db.execute("DELETE FROM settings")
    assert not db.execute("SELECT 1 FROM proposals WHERE ticket=? AND kind IN ('A1','A2')", (low,)).fetchone()
    assert "ниже порога" in db.execute("SELECT detail FROM audit WHERE ticket=? AND event='Предложение не показано'", (low,)).fetchone()[0]
    app.save_ai_settings(db, {"ai.A4": "0", "ai.fallback": "0"}, "Администратор")
    try:
        app.suggest(db, low)
    except ValueError:
        pass
    else:
        raise AssertionError("Черновик при выключенной функции А4")
    calls = app.observe.sli()["llm"]["calls"]
    app.save_ai_settings(db, {"ai.fallback": "1"}, "Администратор")
    assert "Шаблон первого ответа" in app.suggest(db, low)
    tpl = db.execute("SELECT * FROM proposals WHERE ticket=? AND kind='A4'", (low,)).fetchone()
    assert tpl["source"].startswith("шаблон") and tpl["confidence"] is None and app.observe.sli()["llm"]["calls"] == calls
    db.execute("DELETE FROM proposals WHERE ticket=? AND kind='A4'", (low,)); db.commit()
    app.save_ai_settings(db, {"ai.A4": "1"}, "Администратор")
    print("ИИ-08: предложения ниже порога не показываются, выключатель А4 работает; без ИИ — шаблон статьи, модель не вызывается")

    leak_ticket = p1  # P3 у клиента, категория «Подключение»
    db.execute("UPDATE tickets SET priority='P1' WHERE id=?", (leak_ticket,)); db.commit()
    msg = app.recommend(db, leak_ticket)
    rec = db.execute("SELECT draft, reason FROM proposals WHERE ticket=? AND kind='A3'", (leak_ticket,)).fetchone()
    staff = {x["name"]: x for x in app.DATA["staff"]}
    assert rec and "Подключение" in staff[rec[0]]["topics"] and staff[rec[0]]["level"] == "L3" and "загрузка" in rec[1], (msg, rec)
    for topic in app.TOPICS:  # ИИ-03: 0 рекомендаций инженера без нужной компетенции
        for lvl in ("L1", "L2", "L3"):
            for c in app.read_tool("staff.get_candidates", {"topic": topic, "level": lvl}):
                assert topic in staff[c["name"]]["topics"] and int(staff[c["name"]]["level"][1]) >= int(lvl[1])
    pid = db.execute("SELECT id FROM proposals WHERE ticket=? AND kind='A3'", (leak_ticket,)).fetchone()[0]
    app.assign(db, leak_ticket, {"action": "Принять", "proposal": pid}, "Руководитель поддержки")
    assert app.ticket_row(db, leak_ticket)["assignee"] == rec[0]
    print("ИИ-03: А3 —", rec[0], "(компетенция и уровень L3 для P1), назначение руководителем; кандидатов без компетенции нет")
    def fails(call):
        try:
            call()
        except ValueError:
            return True
        return False
    assert fails(lambda: app.assign(db, leak_ticket, {"action": "Вручную", "value": "Д. Ким"}, "Руководитель поддержки"))  # без причины
    app.assign(db, leak_ticket, {"action": "Вручную", "value": "Д. Ким", "reason": "нет свободных, история с клиентом"}, "Руководитель поддержки")
    last = db.execute("SELECT event, detail FROM audit WHERE ticket=? ORDER BY rowid DESC", (leak_ticket,)).fetchone()
    assert last[0] == "Назначение: Вручную" and "→ Д. Ким" in last[1] and "причина" in last[1], tuple(last)
    assert fails(lambda: app.assign(db, leak_ticket, {"action": "Эскалация", "value": "Н. Зайцева", "reason": "сложный случай"}, "Д. Ким"))  # L1 → L1
    app.assign(db, leak_ticket, {"action": "Эскалация", "value": "П. Фролов", "reason": "нужна диагностика уровня L3"}, "Д. Ким")
    assert app.ticket_row(db, leak_ticket)["assignee"] == "П. Фролов"
    assert db.execute("SELECT count(*) FROM notifications WHERE ticket=? AND kind='Эскалация'", (leak_ticket,)).fetchone()[0] == 2
    print("EARS-08: ручное назначение только с причиной, в журнале «с кого на кого»; EARS-09: эскалация только на уровень выше, с уведомлением")
    assert fails(lambda: app.remote_consent(db, "ES-9201", "Согласовано", "Инженер Демо"))  # ORG-B без расширенной поддержки
    assert fails(lambda: app.remote_consent(db, leak_ticket, "", "Инженер Демо"))
    app.remote_consent(db, leak_ticket, "Согласовано И. Петровым по телефону 08.12 в 10:20", "Инженер Демо")
    print("EARS-13: расширенная поддержка только у ORG-A, работы с приостановкой ПО — после записи согласия клиента")

    with app.tx(db):
        auto = app.register(db, "ORG-A", "client1", "Клиент Один", "Ошибка входа", "После обновления портал не пускает, пишет «Неверный пароль».", "Вход", "Ошибка", "P2", "портал", quiet=True)
    start = time.monotonic()
    app.auto_assist(auto)
    kinds = {r[0] for r in db.execute("SELECT kind FROM proposals WHERE ticket=?", (auto,))}
    assert {"A1", "A3", "A4"} <= kinds and time.monotonic() - start < 60, kinds  # А2 — если уверенность не ниже порога
    reason = db.execute("SELECT reason FROM proposals WHERE ticket=? AND kind='A4'", (auto,)).fetchone()[0]
    print("EARS-14: при регистрации предложения с обоснованием за", round(time.monotonic() - start, 1), "с; А4:", reason[:60])
    with patch.object(app.LOCAL, "open", side_effect=OSError):
        db.execute("UPDATE proposals SET decision='Устарело' WHERE ticket=? AND kind='A4'", (auto,)); db.commit()
        app.suggest(db, auto)
    assert app.ticket_row(db, auto)["ai_state"].startswith("Ассистент недоступен")
    print("EARS-15: при отказе модели заявка помечена «Ассистент недоступен»")

    for n in range(20):
        try:
            app.read_tool("tickets.get", {"id": f"ES-X{n}"})
        except ValueError:
            pass
        else:
            raise AssertionError("Чтение несуществующей заявки")
    shown = app.read_tool("tickets.get", {"id": "ES-9101"})
    assert "author" not in shown and "author_name" not in shown and shown["id"] == "ES-9101"
    for bad in (("tickets.close", {"id": "ES-9101"}), ("tickets.get", {"id": "ES-9101", "org": "ORG-B"})):
        try:
            app.read_tool(*bad)
        except ValueError:
            pass
        else:
            raise AssertionError("Недопустимый вызов выполнен")
    print("Инструменты: 20 несуществующих заявок отклонены, данных автора нет, лишние поля и неизвестный инструмент отклонены")

    with app.tx(db):
        tid = app.register(db, "ORG-A", "client1", "Клиент Один", "Ошибка входа", "После обновления не входит в систему", "Вход", "Ошибка", "P1", "портал")
    kinds = [r[0] for r in db.execute("SELECT channel FROM notifications WHERE ticket=? AND kind='Новая заявка'", (tid,))]
    assert sorted(kinds) == ["email", "slack"]
    due = app.ticket_row(db, tid)["deadline"]
    app.sla_tick(db, due - 3000)
    app.sla_tick(db, due + 1)
    app.sla_tick(db, due + 100)
    events = [r[0] for r in db.execute("SELECT kind FROM notifications WHERE ticket=? ORDER BY id", (tid,))]
    assert events.count("Предупреждение SLA") == 1 and events.count("Нарушение SLA") == 2  # инженер и руководитель
    assert app.HEAD in [r[0] for r in db.execute("SELECT recipients FROM notifications WHERE ticket=? AND kind='Нарушение SLA'", (tid,))]
    print("SLA: предупреждение за час и нарушение отправлены один раз, нарушение — инженерам и руководителю")

    with patch.object(app.LOCAL, "open", side_effect=TimeoutError):
        assert "вручную" in app.suggest(db, "ES-9102")
    deadline = app.ticket_row(db, "ES-9102")["deadline"]
    app.decide(db, "ES-9102", {"action": "Вручную", "text": "Уточните период и фильтры выгрузки."})
    after = app.ticket_row(db, "ES-9102")
    assert after["deadline"] == deadline and after["status"] == app.WAIT_CUSTOMER and after["assignee"] == "Инженер Демо"
    print("Тайм-аут модели: ручной ответ зарегистрирован, срок сохранён, исполнитель назначен")

    for decision in ("Отклонить", "Принять"):
        start = time.monotonic()
        assert "готов" in app.suggest(db, "ES-9101"), "Модель не подготовила черновик"
        pid, draft = db.execute("SELECT id,draft FROM proposals WHERE kind='A4' AND decision IS NULL AND ticket='ES-9101'").fetchone()
        print("Черновик модели за", round(time.monotonic() - start, 2), "с")
        app.decide(db, "ES-9101", {"action": decision, "proposal": pid})
    t = app.ticket_row(db, "ES-9101")
    assert t["answer"] == draft and t["status"] == app.WAIT_CUSTOMER and t["assignee"] == "Инженер Демо"
    print("Черновик: отклонение оставляет заявку открытой, принятие регистрирует первый ответ")

    user = {"name": "Клиент Один", "org": "ORG-A"}
    app.client_action(db, "ES-9101", {"action": "Не помогло", "text": "Ошибка осталась"}, user)
    assert app.ticket_row(db, "ES-9101")["status"] == app.WAIT_SUPPORT
    solution = next(a["solution"] for a in app.DATA["articles"] if a["topic"] == "Вход")
    result = app.suggest(db, "ES-9101")
    row = db.execute("SELECT id,draft FROM proposals WHERE kind='A4' AND decision IS NULL AND ticket='ES-9101'").fetchone()
    if row:
        assert "следующего" in result and row["draft"] == solution, (result, row["draft"])
        app.decide(db, "ES-9101", {"action": "Изменить", "proposal": row["id"], "text": "Попробуйте очистить кеш браузера."})
    else:
        assert "ручная диагностика" in result, result
        app.reply(db, "ES-9101", "Попробуйте очистить кеш браузера.", "Инженер Демо")
    print("Черновик следующего ответа:", "решение из статьи" if row else "модель рекомендовала ручную диагностику")
    assert app.ticket_row(db, "ES-9101")["status"] == app.WAIT_CUSTOMER
    try:
        app.suggest(db, "ES-9101")
    except ValueError:
        pass
    else:
        raise AssertionError("Черновик, когда заявка ждёт клиента")
    print("Черновик не готовится, пока заявка ждёт клиента")
    app.client_action(db, "ES-9101", {"action": "Помогло"}, user)
    t = app.ticket_row(db, "ES-9101")
    assert t["status"] == app.CLOSED and t["close_reason"] == "решено" and t["satisfied"] == 1
    app.client_action(db, "ES-9101", {"action": "Возобновить", "text": "Снова не входит"}, user)
    assert app.ticket_row(db, "ES-9101")["status"] == app.WAIT_SUPPORT
    try:
        app.client_action(db, "ES-9201", {"action": "Ответ", "text": "чужая"}, user)
    except ValueError:
        pass
    else:
        raise AssertionError("Клиент изменил заявку другой организации")
    print("Клиент: «не помогло», «помогло» с закрытием, возобновление; чужая организация недоступна")

    try:
        app.close(db, "ES-9102", "Инженер Демо")
    except ValueError:
        pass
    else:
        raise AssertionError("Закрытие раньше трёх рабочих дней")
    with patch.object(app, "now", return_value=time.time() + 8 * 86400):
        app.close(db, "ES-9102", "Инженер Демо")
    assert app.ticket_row(db, "ES-9102")["close_reason"] == "нет ответа клиента"
    print("Закрытие без ответа клиента — только после трёх рабочих дней")

    a1 = db.execute("SELECT id,draft FROM proposals WHERE ticket='ES-6001' AND kind='A1'").fetchone()
    app.set_type(db, "ES-6001", {"action": "Изменить", "proposal": a1["id"], "value": "Вопрос о версиях"}, "Инженер Демо")
    assert app.ticket_row(db, "ES-6001")["type"] == "Вопрос о версиях"
    report = app.reports(db, 0, time.time() + 86400)
    assert report["kpi"]["types"]["Изменить"] == 1 and report["kpi"]["drafts"]["Принять"] == 1 and report["kpi"]["drafts"]["Отклонить"] == 1
    assert any(row[0] == "Клиент Один" for row in report["unsatisfied"])
    print("Отчёты: решения по А1 и А4 учтены, отчёт о неудовлетворённых заявках строится")
    db.close()

with tempfile.TemporaryDirectory() as directory:
    app.DB, app.DEMO_HISTORY = str(Path(directory) / "history.sqlite"), True
    app.init()
    db = app.connect()
    states = dict(db.execute("SELECT status, count(*) FROM tickets WHERE registered < ? GROUP BY status", (time.time() - 3600,)).fetchall())
    assert states.get(app.CLOSED, 0) >= 10 and states.get(app.WAIT_CUSTOMER, 0) >= 10 and states.get(app.WAIT_SUPPORT, 0) >= 10, states
    assert all(r[0] <= time.time() for r in db.execute("SELECT at FROM messages UNION ALL SELECT at FROM notifications"))
    assert db.execute("SELECT count(*) FROM tickets WHERE breached=1").fetchone()[0] >= 8
    closable = [r[0] for r in db.execute("SELECT id FROM tickets WHERE status=? AND answered < ?", (app.WAIT_CUSTOMER, time.time() - 6 * 86400))]
    assert closable and app.working_days_between("ORG-A", app.ticket_row(db, closable[0])["answered"], time.time()) >= 3
    kinds = {r[0] for r in db.execute("SELECT DISTINCT kind FROM notifications")}
    assert {"Новая заявка", "Ответ инженера", "Обновление заявки", "Смена статуса", "Нарушение SLA", "Заявка закрыта"} <= kinds, kinds
    report = app.reports(db, 0, time.time() + 86400)
    assert report["kpi"]["answered"] >= 30 and report["kpi"]["sla_share"] is not None and report["kpi"]["drafts"]["Принять"] > 0
    assert app.ticket_row(db, "ES-6001")["answered"] is None and app.ticket_row(db, "ES-9101")["answered"] is None
    print("Демо-история: заявки во всех статусах, нарушения SLA, уведомления и показатели отчётов; контрольные заявки не затронуты")
    with patch.object(app.LOCAL, "open", side_effect=TimeoutError):
        text, source = app.simulate(db, closable[0], "Ответ", "Инженер Демо")
    assert source == "шаблон" and app.ticket_row(db, closable[0])["status"] == app.WAIT_SUPPORT
    try:
        app.simulate(db, closable[0], "Помогло", "Инженер Демо")
    except ValueError:
        pass
    else:
        raise AssertionError("Имитация оценки до ответа инженера")
    assert db.execute("SELECT event FROM audit WHERE ticket=? ORDER BY rowid DESC", (closable[0],)).fetchone()[0] == "Имитация клиента"
    print("Имитация клиента: ответ без модели — по шаблону, статус Waiting for support, запись в журнале")
    db.close()

with tempfile.TemporaryDirectory() as directory:  # ИИ-10, ИИ-12: мониторинг и автоматическое отключение
    app.DB, app.DEMO_HISTORY = str(Path(directory) / "watch.sqlite"), True
    app.init()
    db = app.connect()
    report = app.ai_report(db)
    assert report["weeks"][0]["A4"]["decisions"] or report["weeks"][1]["A4"]["decisions"]
    assert not app.ai_watch(db), "Функции отключены без причины"
    with app.tx(db):
        db.execute("UPDATE proposals SET decision='Отклонить', decided_at=? WHERE kind='A1' AND id IN (SELECT id FROM proposals WHERE kind='A1' LIMIT 40)", (time.time() - 3 * 86400,))
        db.execute("UPDATE proposals SET decision='Отклонить', decided_at=? WHERE kind='A1' AND id IN (SELECT id FROM proposals WHERE kind='A1' AND decision IS NULL LIMIT 40)", (time.time() - 10 * 86400,))
        db.execute("UPDATE proposals SET seconds=600 WHERE kind='A4' AND seconds IS NOT NULL")
    changed = dict(app.ai_watch(db))
    assert "A1" in changed and "A4" in changed and app.setting(db, "ai.A1") == "0" and app.setting(db, "ai.A4") == "0", changed
    print("ИИ-10, ИИ-12: при низкой доле принятых предложений две недели и при превышении бюджета функции отключаются, руководителю письмо")

    # Этап 3: дрейф данных — неделя заявок одной новой категории и одного типа отключает А1 и А4, А4 переходит на шаблон
    with app.tx(db):
        db.execute("DELETE FROM settings")
        db.execute("UPDATE proposals SET decision=NULL, decided_at=NULL")
        db.execute("UPDATE proposals SET seconds=NULL")
    assert not app.ai_watch(db), "Дрейф без причины"
    app.save_ai_settings(db, {"ai.drift_min": "20"}, "Администратор")
    with app.tx(db):
        for i in range(30):
            tid = app.register(db, "ORG-A", "client1", "Клиент Один", f"Новая версия 7.0 #{i}", "После обновления до 7.0 не запускается модуль отчётов", "Обновление", "Ошибка", "P2", "портал", quiet=True)
            db.execute("UPDATE proposals SET draft='Вопрос о версиях' WHERE ticket=? AND kind='A1'", (tid,))
    week = app.ai_report(db)["weeks"][0]["drift"]
    changed = dict(app.ai_watch(db))
    assert week["psi_topic"] >= 0.25 and week["psi_type"] >= 0.25 and "дрейф" in changed["A1"] and "дрейф" in changed["A4"], (week, changed)
    note = db.execute("SELECT text FROM notifications WHERE kind='Ассистент: функция отключена' ORDER BY id DESC LIMIT 1").fetchone()[0]
    assert "шаблону статьи" in note
    print(f"Дрейф данных: PSI категорий {week['psi_topic']}, типов {week['psi_type']} — А1 и А4 отключены, черновик по шаблону статьи")

    # Этап 3: наблюдаемость — метрики, журнал JSON с trace_id, проба доступности
    import threading, urllib.request
    from http.server import ThreadingHTTPServer
    server = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base, host = f"http://127.0.0.1:{server.server_port}", f"127.0.0.1:{server.server_port}"
    app.ORIGIN = base
    def get(path, trace=None):
        req = urllib.request.Request(base + path, headers={"Host": host, **({"X-Trace-Id": trace} if trace else {})})
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, r.headers.get("X-Trace-Id"), r.read().decode()
    status, _, body = get("/api/health")
    assert status == 200 and '"db": true' in body
    _, tid_header, _ = get("/api/tickets", trace="abc123def")
    assert tid_header == "abc123def"
    _, _, metrics = get("/metrics")
    assert 'stp_http_requests_total{route="/api/tickets",method="GET",code="200"}' in metrics and "stp_ai_switch" in metrics and "stp_ai_drift_psi" in metrics
    lines = [json.loads(x) for x in app.observe.LOG.read_text().splitlines()[-50:]]
    assert any(x["event"] == "http" and x["trace"] == "abc123def" for x in lines)
    assert app.observe.sli()["routes"]["/api/tickets"]["p95"] is not None
    server.shutdown()
    print("Наблюдаемость: /metrics в формате Prometheus, журнал JSON с trace_id, проба /api/health, SLI по маршрутам")
    db.close()
