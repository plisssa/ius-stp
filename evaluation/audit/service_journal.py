"""Демонстрационная заявка для проверки журнала ИИ. Сервис пишет в отдельную временную БД.

Обработчики MCP вызываются внутри процесса. Ответ Ollama и действия участников
заданы сценарием. Классификация, подбор исполнителя, сохранение и публикация
ответа проходят через функции сервиса.
"""
import io
import json
import os
import sys
import tempfile
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "service"))
import app
import mcp_stdio


def read_tool(name, arguments):
    reply = mcp_stdio.handle({"method": "tools/call", "params": {"name": name, "arguments": arguments}})
    return json.loads(reply["content"][0]["text"])


def check_service_journal():
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "service.sqlite"
        with (patch.object(app, "DB", str(path)), patch.object(app, "AUTO_ASSIST", False),
              patch.object(app.observe, "LOG", Path(folder) / "requests.jsonl"),
              patch.dict(os.environ, {"STP_DB": str(path)}), patch.object(mcp_stdio, "SCOPE", set()),
              patch.object(app, "read_tool", read_tool), closing(app.connect()) as db):
            db.executescript(app.SCHEMA)
            return ticket_scenario(db)


def ticket_scenario(db):
    actor = "Дежурный инженер"
    original_type = "Вопрос по функционалу"
    with app.tx(db):
        tid = app.register(db, "ORG-A", "demo-client", "Демонстрационный клиент", "Сбой входа",
                           "Все пользователи не могут войти в систему. Работа полностью остановлена.",
                           "Вход", original_type, "P3", "портал")

    candidates = read_tool("staff.get_candidates", {"topic": "Вход", "level": "L1"})
    app.recommend(db, tid)
    article = read_tool("kb.search", {"topic": "Вход"})
    generated = {"draft": article["question"], "source": article["id"], "confidence": 0.90}
    response = io.BytesIO(json.dumps({"response": json.dumps(generated)}).encode())
    with patch.object(app.LOCAL, "open", return_value=response):
        app.suggest(db, tid)

    before = app.full(db, tid, app.DEMO, True)
    proposals = {p["kind"]: p for p in before["proposals"]}
    app.set_type(db, tid, {"proposal": proposals["A1"]["id"], "action": "Отклонить"}, actor)
    app.assign(db, tid, {"proposal": proposals["A3"]["id"], "action": "Принять"}, actor)
    sent = "Пришлите время последней попытки входа с часовым поясом и точный текст ошибки."
    app.decide(db, tid, {"proposal": proposals["A4"]["id"], "action": "Изменить", "text": sent}, actor)

    after = app.full(db, tid, app.DEMO, True)
    decisions = {p["kind"]: p for p in after["proposals"]}
    actions = {"A1": "Отклонить", "A3": "Принять", "A4": "Изменить"}
    calls = [e["event"] for e in reversed(after["log"]) if e["actor"] == "harness"]
    expected_calls = (["staff.get_candidates"] + ["staff.get_history_with_org"] * len(candidates)
                      + ["proposal.save", "tickets.get", "kb.search", "tickets.search_similar", "proposal.save"])
    human_events = [e["event"] for e in reversed(after["log"]) if e["actor"] == actor]
    checks = {
        "pending": all(p["decision"] is None and p["decided_by"] is None for p in proposals.values()),
        "proposal_fields": set(proposals) == {"A1", "A2", "A3", "A4"} and all(
            p["source"] and p["reason"] and p["created"] and 0 <= p["confidence"] <= 1 for p in proposals.values()),
        "before_review": before["assignee"] is None and before["type"] == original_type
                         and before["status"] == app.WAIT_SUPPORT and before["answer"] is None
                         and all(m["role"] != "engineer" for m in before["messages"]),
        "tool_calls": calls == expected_calls and all(e["at"] and e["detail"] for e in after["log"]),
        "human_decisions": all(decisions[k]["decision"] == action and decisions[k]["decided_by"] == actor
                               and decisions[k]["decided_at"] >= proposals[k]["created"] for k, action in actions.items())
                           and human_events == ["Тип обращения: Отклонить", "Назначение: Принять", "Изменить"],
        "type_preserved": after["type"] == original_type and proposals["A1"]["draft"] != original_type,
        "priority_advisory": before["priority"] == after["priority"] == "P3" and proposals["A2"]["draft"] == "P2"
                             and decisions["A2"]["decision"] is None,
        "assigned": after["assignee"] == proposals["A3"]["draft"],
        "published": after["answer"] == sent and decisions["A4"]["draft"] == proposals["A4"]["draft"]
                     and proposals["A4"]["draft"] == article["question"] != sent
                     and after["status"] == app.WAIT_CUSTOMER
                     and [(m["author"], m["text"]) for m in after["messages"] if m["role"] == "engineer"] == [(actor, sent)],
    }
    return {"ticket": tid, "scenario": "демонстрационная заявка, фиксированный ответ модели А4 и действия участников",
            "tools": calls, "decisions": {k: p["decision"] for k, p in decisions.items()},
            "checks": checks, "ok": all(checks.values())}


if __name__ == "__main__":
    result = check_service_journal()
    print(json.dumps(result, ensure_ascii=False, indent=2))
    sys.exit(0 if result["ok"] else 1)
