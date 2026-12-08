"""Демонстрационный MCP-сервер чтения. Одна строка JSON-RPC на запрос и ответ.

tickets.get читает заявку и последнее сообщение клиента из базы только на чтение, без данных автора,
с маскированием e-mail, телефонов, ссылок, IP-адресов и имён серверов (ИИ-06, ИИ-09);
kb.search возвращает утверждённую статью базы знаний по теме.
"""
import json
import os
import re
import sqlite3
import sys
from pathlib import Path

data = json.loads(Path(__file__).with_name("data.json").read_text())
SCOPE = set(filter(None, os.getenv("STP_TOOL_ORGS", "").split(",")))  # пусто — все организации
FIELDS = ("id", "org", "topic", "type", "priority", "title", "body")
tools = {
    "tickets.get": (("id",), "Получить текущую заявку без данных автора"),
    "tickets.search_similar": (("id",), "Закрытые решённые заявки той же организации и категории, не больше 5"),
    "kb.search": (("topic",), "Найти утверждённую статью по теме"),
    "staff.get_candidates": (("topic", "level"), "Инженеры с компетенцией по категории и уровнем не ниже заданного, их загрузка"),
    "staff.get_history_with_org": (("engineer", "org"), "Число заявок организации у инженера"),
}
LEVELS = ["L1", "L2", "L3"]


def query(sql, args):
    db = sqlite3.connect(f"file:{os.environ['STP_DB']}?mode=ro", uri=True, timeout=5)
    try:
        return db.execute(sql, args).fetchall()
    finally:
        db.close()


def similar(tid):
    row = query("SELECT org, topic FROM tickets WHERE id=?", (tid,))
    if not row or (SCOPE and row[0][0] not in SCOPE):
        return None
    org, topic = row[0]
    rows = query("SELECT id, title FROM tickets WHERE org=? AND topic=? AND id!=? AND status='Closed' AND close_reason='решено'"
                 " ORDER BY closed DESC LIMIT 5", (org, topic, tid))
    return [{"id": i, "title": mask(t)} for i, t in rows]


def candidates(topic, level):
    if level not in LEVELS:
        return None
    need = LEVELS.index(level)
    out = []
    for person in data.get("staff", []):  # ИИ-03: сначала детерминированный фильтр компетенции и уровня
        if topic in person["topics"] and LEVELS.index(person["level"]) >= need:
            load = query("SELECT count(*) FROM tickets WHERE assignee=? AND status='Waiting for support'", (person["name"],))[0][0]
            out.append({"name": person["name"], "level": person["level"], "load": load})
    return out


def history(engineer, org):
    if SCOPE and org not in SCOPE:
        return None
    return {"engineer": engineer, "org": org,
            "tickets": query("SELECT count(*) FROM tickets WHERE assignee=? AND org=?", (engineer, org))[0][0]}


# ИИ-09, НФТ-09: персональные данные и адреса серверов маскируются до передачи в модель.
MASKS = [
    (re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+"), "[e-mail]"),
    (re.compile(r"https?://[^\s,;)»]+"), "[ссылка]"),
    (re.compile(r"\b\d{1,3}(\.\d{1,3}){3}(:\d+)?\b"), "[IP-адрес]"),
    (re.compile(r"(?<!\w)(\+7|8)[\s(-]*\d{3}[\s)-]*\d{3}[\s-]*\d{2}[\s-]*\d{2}(?!\d)"), "[телефон]"),
    (re.compile(r"\b[\w-]+(\.[\w-]+)*\.(ru|com|net|org|local|corp|internal|рф)\b", re.I), "[сервер]"),
]


def mask(text):
    for pattern, label in MASKS:
        text = pattern.sub(label, text or "")
    return text


def ticket(tid):
    db = sqlite3.connect(f"file:{os.environ['STP_DB']}?mode=ro", uri=True, timeout=5)
    try:
        row = db.execute(f"SELECT {','.join(FIELDS)} FROM tickets WHERE id=?", (tid,)).fetchone()
        last = db.execute("SELECT text FROM messages WHERE ticket=? AND role='client' ORDER BY id DESC LIMIT 1", (tid,)).fetchone()
    finally:
        db.close()
    if row is None or (SCOPE and row[1] not in SCOPE):
        return None
    out = {**dict(zip(FIELDS, row)), "last_client_message": last[0] if last else None}
    for key in ("title", "body", "last_client_message"):
        if out[key]:
            out[key] = mask(out[key])
    return out


def handle(request):
    method = request["method"]
    if method == "initialize":
        return {"protocolVersion": "2024-11-05", "capabilities": {"tools": {}}, "serverInfo": {"name": "stp-demo", "version": "2.0"}}
    if method == "tools/list":
        return {"tools": [{"name": name, "description": desc, "inputSchema": {"type": "object", "properties": {k: {"type": "string"} for k in keys}, "required": list(keys), "additionalProperties": False}} for name, (keys, desc) in tools.items()]}
    if method != "tools/call":
        raise ValueError("Неизвестный метод")
    name = request["params"]["name"]
    keys = tools[name][0]
    args = request["params"]["arguments"]
    if set(args) != set(keys) or not all(isinstance(args[k], str) for k in keys):
        raise ValueError("Недопустимые поля")
    if name == "tickets.get":
        row = ticket(args["id"])
    elif name == "tickets.search_similar":
        row = similar(args["id"])
    elif name == "kb.search":
        row = next((a for a in data["articles"] if a["topic"] == args["topic"]), None)
    elif name == "staff.get_candidates":
        row = candidates(args["topic"], args["level"])
    else:
        row = history(args["engineer"], args["org"])
    if row is None:
        raise ValueError("Данные недоступны")
    return {"content": [{"type": "text", "text": json.dumps(row, ensure_ascii=False)}]}


def serve(input_lines, output):
    for line in input_lines:
        req = json.loads(line)
        if "id" not in req:
            continue
        response = {"jsonrpc": "2.0", "id": req["id"]}
        try:
            response["result"] = handle(req)
        except (KeyError, ValueError, TypeError, sqlite3.Error):
            response["error"] = {"code": -32602, "message": "Запрос отклонён"}
        print(json.dumps(response), file=output, flush=True)


if __name__ == "__main__":
    serve(sys.stdin, sys.stdout)
