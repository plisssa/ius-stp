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

with tempfile.TemporaryDirectory() as directory:
    app.DB = str(Path(directory) / "test.sqlite")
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
    assert kinds == {"A1", "A2"}
    guess = classifier.predict("После обновления приложение падает при запуске, ошибка доступа к базе данных")
    assert guess["type"]["label"] in app.TYPES and guess["priority"]["label"] in app.PRIORITIES
    print("Классификатор: предложения А1 и А2 созданы при регистрации, пример:", guess["type"]["label"], guess["priority"]["label"])
    leak = app.priority_rules.estimate("Утечка данных пациентов", "Обнаружен несанкционированный доступ к медицинским данным больницы.", "Ошибка")
    ask = app.priority_rules.estimate("Интеграция с CRM", "Не могли бы вы предоставить подробную информацию об интеграции с CRM?", "Вопрос по функционалу")
    assert leak["label"] == "P1" and leak["reasons"] and ask["label"] == "P4", (leak, ask)
    with app.tx(db):
        p1 = app.register(db, "ORG-A", "client1", "Клиент Один", "Утечка данных пациентов", "Обнаружен несанкционированный доступ к медицинским данным.", "Подключение", "Ошибка", "P3", "портал", quiet=True)
    a2 = db.execute("SELECT draft, source FROM proposals WHERE ticket=? AND kind='A2'", (p1,)).fetchone()
    assert a2["draft"] == "P1" and "несанкционированный доступ" in a2["source"], dict(a2)
    print("А2: правила приоритизации — P1 для утечки данных с обоснованием, P4 для запроса информации")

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
