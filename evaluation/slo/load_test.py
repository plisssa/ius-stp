"""Замер SLI демонстрационного сервиса под нагрузкой по НФТ-03, НФТ-04, НФТ-05, НФТ-01 и EARS-14.

Сервис запускается на временной базе. В базу добавляются закрытые заявки за год (по умолчанию 125 000 —
500 заявок в рабочий день), затем 100 виртуальных пользователей работают одновременно:
85 инженеров (очередь, карточка, ответ по черновику), 14 клиентов (портал, новые заявки), руководитель (годовой отчёт).
Поток новых заявок — пиковый час с запасом ×3 (НФТ-05), в конце — всплеск заявок для проверки очереди к модели.

Запуск из корня репозитория при работающей Ollama с моделью qwen2.5:0.5b:
    python3 evaluation/slo/load_test.py                 # 10 минут, результат — evaluation/slo/slo_results.json
    python3 evaluation/slo/load_test.py --minutes 2     # короткий прогон
    python3 evaluation/slo/load_test.py --think 4 --out evaluation/slo/slo_stress.json   # стресс: обновление в 5 раз чаще интерфейса

Пользователь обновляет страницу в среднем раз в --think секунд (по умолчанию 20 — как автообновление очереди,
карточки и портала в web/app.js), инженер между обновлениями открывает карточку и принимает черновики.
"""
import argparse
import json
import os
import random
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "service"
OUT = Path(__file__).with_name("slo_results.json")
OPENER = build_opener(ProxyHandler({}))
SLO = {  # цель из требований этапа анализа
    "register_p95_s": (2.0, "НФТ-03: регистрация заявки ≤ 2 с (95-й перцентиль)"),
    "card_p95_s": (1.5, "НФТ-03: открытие карточки ≤ 1,5 с (95-й перцентиль)"),
    "report_year_max_s": (10.0, "НФТ-03: отчёт за год ≤ 10 с"),
    "notify_p95_s": (60.0, "НФТ-04: уведомление ≤ 1 мин после события (95-й перцентиль)"),
    "proposals_p95_s": (60.0, "EARS-14: предложения А1–А4 не позже 60 с после регистрации"),
    "availability": (0.995, "НФТ-01: доступность ≥ 99,5 %"),
}
DATA = json.loads((APP / "data.json").read_text())
SAMPLE = [t for t in DATA["tickets"] if t["id"].startswith("ES-6")]  # поток новых заявок — как в демонстрационном наборе (без дрейфа)


class Client:
    def __init__(self, base):
        self.base, self.host = base, base.split("//")[1]
        self.lock = threading.Lock()
        self.samples = {}  # операция → [(секунды, код)]

    def call(self, op, path, body=None, timeout=30):
        data = json.dumps(body).encode() if body is not None else None
        headers = {"Host": self.host}
        if data is not None:
            headers.update({"Content-Type": "application/json", "Origin": self.base})
        started = time.monotonic()
        code, payload = 0, None
        try:
            with OPENER.open(Request(self.base + path, data, headers), timeout=timeout) as r:
                code, payload = r.status, r.read()
        except HTTPError as e:
            code, payload = e.code, e.read()
        except (URLError, OSError):
            code = 599
        seconds = time.monotonic() - started
        with self.lock:
            self.samples.setdefault(op, []).append((seconds, code))
        try:
            return code, json.loads(payload) if payload else None
        except ValueError:
            return code, None


def p(values, q):
    values = sorted(values)
    return round(values[min(len(values) - 1, max(0, int(round(q * len(values) + 0.5)) - 1))], 3) if values else None


def preload_year(db_path, count, seed=7):
    """Закрытые заявки за прошедший год: типы и приоритеты в пропорциях демонстрационного набора."""
    rnd = random.Random(seed)
    db = sqlite3.connect(db_path)
    start = time.time() - 365 * 86400
    types = ["Ошибка"] * 67 + ["Вопрос по функционалу"] * 21 + ["Вопрос по конфигурации"] * 11 + ["Вопрос о версиях"]
    prios = ["P1"] * 3 + ["P2"] * 45 + ["P3"] * 38 + ["P4"] * 14
    rows = []
    for i in range(count):
        reg = start + rnd.random() * 360 * 86400
        due = reg + rnd.choice([1, 4, 8, 24]) * 3600
        answered = reg + rnd.random() * (due - reg) * (1.3 if rnd.random() < 0.07 else 0.9)
        org = rnd.choice(["ORG-A", "ORG-B"])
        rows.append((f"ES-{20000 + i}", org, None, f"Клиент {i % 900}", "Заявка прошлого периода", "Описание заявки прошлого периода",
                     rnd.choice(["Вход", "Экспорт", "Синхронизация", "Производительность", "Обновление", "Подключение"]),
                     rnd.choice(types), rnd.choice(prios), reg, due, "Closed", "Инженер", answered, "Ответ",
                     answered + 86400 * rnd.randint(1, 5), "решено" if rnd.random() < 0.9 else "нет ответа клиента",
                     int(answered > due), "архив"))
    db.executemany("INSERT INTO tickets(id,org,author,author_name,title,body,topic,type,priority,registered,deadline,status,assignee,"
                   "answered,answer,closed,close_reason,breached,source) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)
    db.commit()
    db.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=float, default=10)
    ap.add_argument("--users", type=int, default=100)
    ap.add_argument("--year", type=int, default=125000, help="закрытых заявок за год в базе")
    ap.add_argument("--burst", type=int, default=40, help="заявок во всплеске в конце прогона")
    ap.add_argument("--port", type=int, default=8790)
    ap.add_argument("--think", type=float, default=20,
                    help="среднее время между обновлениями страницы, с: 20 — автообновление очереди, карточки и портала в web/app.js")
    ap.add_argument("--out", default=str(OUT))
    args = ap.parse_args()

    work = Path(tempfile.mkdtemp(prefix="stp-load-"))
    env = {**os.environ, "STP_DB": str(work / "load.sqlite"), "STP_PORT": str(args.port), "STP_QUIET": "1",
           "STP_LOG": str(work / "app.jsonl"), "PYTHONPATH": str(APP)}
    subprocess.run([sys.executable, "-c", "import app; app.init()"], cwd=APP, env=env, check=True)
    preload_year(env["STP_DB"], args.year)
    # Как на общем стенде: сервер инструментов MCP — отдельный процесс с Unix-сокетом (service/compose.yaml).
    env["STP_MCP_SOCKET"] = str(work / "tools.sock")
    errors_file = (work / "server.err").open("w")
    tools = subprocess.Popen([sys.executable, "server/mcp_service.py"], cwd=APP, env=env, stdout=subprocess.DEVNULL, stderr=errors_file)
    server = subprocess.Popen([sys.executable, "app.py"], cwd=APP, env=env, stdout=subprocess.DEVNULL, stderr=errors_file)
    base = f"http://127.0.0.1:{args.port}"
    c = Client(base)
    for _ in range(100):
        if c.call("health", "/api/health")[0] == 200:
            break
        time.sleep(.2)
    c.samples.clear()

    stop = threading.Event()
    created = {}  # номер заявки → время регистрации
    ready, notified = {}, {}
    rnd = random.Random(1)
    duration = args.minutes * 60
    # Пиковый час: 12 % суточного потока 500 заявок, запас ×3 (НФТ-05) — 180 заявок в час.
    interval = 3600 / (500 * 0.12 * 3)

    def create(tag):
        t = rnd.choice(SAMPLE)
        sent_at = time.time()  # отсчёт от отправки запроса: задержка включает саму регистрацию
        code, r = c.call("register", "/api/tickets", {"title": t["title"][:190], "body": t["body"][:3900], "topic": t["topic"],
                                                     "type": t.get("type") or "Ошибка", "priority": t["priority"]})
        if code == 200:
            created[r["id"]] = sent_at

    def clients(i):
        nxt = time.monotonic() + i * interval
        stop.wait(rnd.uniform(0, args.think))  # таймеры автообновления в браузерах не синхронны
        while not stop.is_set():
            c.call("portal", "/api/tickets?view=client")
            if time.monotonic() >= nxt and i == 0:
                create("нагрузка")
                nxt = time.monotonic() + interval
            stop.wait(rnd.uniform(.5 * args.think, 1.5 * args.think))

    def engineers(i):
        stop.wait(rnd.uniform(0, args.think))
        while not stop.is_set():
            code, queue = c.call("queue", "/api/tickets")
            if code == 200 and queue:
                waiting = [t for t in queue if t["status"] == "Waiting for support"]
                t = rnd.choice(waiting or queue[:50])
                code, card = c.call("card", f"/api/tickets/{t['id']}")
                if code == 200 and i % 4 == 0 and card.get("proposals"):
                    a4 = next((x for x in card["proposals"] if x["kind"] == "A4" and not x["decision"]), None)
                    if a4:
                        c.call("decision", f"/api/tickets/{t['id']}/decision", {"action": "Принять", "proposal": a4["id"], "text": a4["draft"]})
            stop.wait(rnd.uniform(.5 * args.think, 1.5 * args.think))

    def head():
        stop.wait(rnd.uniform(0, 30))
        while not stop.is_set():
            c.call("report_year", "/api/reports?from=2025-12-01&to=2026-12-31", timeout=60)
            c.call("ai", "/api/ai")
            stop.wait(30)

    def watcher():
        """Время до готовности предложений и до уведомления по каждой новой заявке."""
        while not stop.is_set() or len(ready) < len(created):
            for tid, at in list(created.items()):
                if tid in ready:
                    continue
                code, card = c.call("watch", f"/api/tickets/{tid}")
                if code != 200:
                    continue
                kinds = {x["kind"] for x in card.get("proposals", [])}
                if tid not in notified:
                    notified[tid] = time.time() - at  # уведомление записывается в транзакции регистрации
                if "A4" in kinds or card.get("ai_state") or any(e["event"] == "Рекомендация: ручная диагностика" for e in card.get("log", [])):
                    ready[tid] = time.time() - at
                elif time.time() - at > 120:
                    ready[tid] = None
            time.sleep(1)
            if stop.is_set() and all(time.time() - created[t] > 120 for t in created if t not in ready):
                break

    def prober(samples):
        while not stop.is_set():
            samples.append(c.call("probe", "/api/health")[0] == 200)
            stop.wait(5)

    probes = []
    n_clients = max(1, args.users * 14 // 100)
    n_engineers = args.users - n_clients - 1
    threads = [threading.Thread(target=clients, args=(i,)) for i in range(n_clients)]
    threads += [threading.Thread(target=engineers, args=(i,)) for i in range(n_engineers)]
    threads += [threading.Thread(target=head), threading.Thread(target=prober, args=(probes,))]
    watch = threading.Thread(target=watcher)
    started = time.time()
    for t in threads:
        t.start()
    watch.start()
    time.sleep(max(0, duration - 75))
    burst_from = len(created)
    for i in range(args.burst):  # всплеск: заявки подряд за ~45 с
        create("всплеск")
        time.sleep(45 / max(1, args.burst))
    time.sleep(30)
    stop.set()
    for t in threads:
        t.join()
    watch.join(timeout=180)
    observe = c.call("observe", "/api/observe?window=86400")[1]
    # НФТ-04: задержка уведомления — время записи письма «Новая заявка» относительно ответа на регистрацию.
    sent = {}
    for n in c.call("notifications", "/api/notifications?channel=email")[1] or []:
        if n["kind"] == "Новая заявка" and n["ticket"] in created:
            sent.setdefault(n["ticket"], max(0.0, n["at"] - created[n["ticket"]]))
    notified = sent or notified
    server.terminate()
    server.wait(10)
    tools.terminate()
    tools.wait(10)
    # Что ассистент выдал по новым заявкам: черновики модели, шаблоны, ручная диагностика, отказы
    db = sqlite3.connect(env["STP_DB"])
    made = dict(db.execute("SELECT CASE WHEN p.source LIKE 'шаблон%' THEN 'шаблон' ELSE 'модель' END, count(*) FROM proposals p "
                           "JOIN tickets t ON t.id=p.ticket WHERE p.kind='A4' AND t.source='портал' GROUP BY 1").fetchall())
    kinds = dict(db.execute("SELECT p.kind, count(*) FROM proposals p JOIN tickets t ON t.id=p.ticket WHERE t.source='портал' GROUP BY 1").fetchall())
    manual = db.execute("SELECT count(*) FROM audit a JOIN tickets t ON t.id=a.ticket WHERE t.source='портал' AND a.event='Рекомендация: ручная диагностика'").fetchone()[0]
    failed = db.execute("SELECT count(*) FROM tickets WHERE source='портал' AND ai_state IS NOT NULL").fetchone()[0]
    disabled = [json.loads(x) for x in (work / "app.jsonl").read_text().splitlines() if '"ai_disabled"' in x]
    db.close()
    errors_file.close()
    server_errors = [x for x in (work / "server.err").read_text().splitlines() if "Error" in x or "error" in x][-10:]

    ops = {}
    for op, items in c.samples.items():
        secs = [s for s, _ in items]
        ops[op] = {"requests": len(items), "p50_s": p(secs, .5), "p95_s": p(secs, .95), "max_s": round(max(secs), 3),
                   "errors_5xx": sum(code >= 500 for _, code in items)}
    service = [k for k in ops if k not in ("watch", "observe", "notifications")]
    total = sum(ops[k]["requests"] for k in service)
    errors = sum(ops[k]["errors_5xx"] for k in service)
    times = [v for v in ready.values() if v is not None]
    burst_ids = list(created)[burst_from:]
    burst_times = [ready[t] for t in burst_ids if ready.get(t) is not None]
    measured = {
        "register_p95_s": ops.get("register", {}).get("p95_s"),
        "card_p95_s": ops.get("card", {}).get("p95_s"),
        "report_year_max_s": ops.get("report_year", {}).get("max_s"),
        "notify_p95_s": p(list(notified.values()), .95),
        "proposals_p95_s": p(times, .95),
        "availability": round(1 - errors / total, 5) if total else None,
    }
    result = {
        "run": {"started": time.strftime("%Y-%m-%d %H:%M", time.localtime(started)), "minutes": args.minutes, "users": args.users,
                "engineers": n_engineers, "clients": n_clients, "year_tickets": args.year, "new_tickets": len(created),
                "burst_tickets": len(burst_ids), "rate_per_hour": round(3600 / interval), "think_s": args.think, "model": "qwen2.5:0.5b"},
        "operations": ops, "requests": total, "errors_5xx": errors,
        "probes": {"count": len(probes), "ok": sum(probes)},
        "proposals": {"ready": len(times), "timeout": sum(v is None for v in ready.values()), "p50_s": p(times, .5), "p95_s": p(times, .95),
                      "max_s": round(max(times), 2) if times else None, "burst_p95_s": p(burst_times, .95)},
        "slo": [{"key": k, "target": t, "text": text, "value": measured[k],
                 "met": measured[k] is not None and (measured[k] >= t if k == "availability" else measured[k] <= t)} for k, (t, text) in SLO.items()],
        "server": {k: observe[k] for k in ("requests", "errors_5xx", "availability", "llm", "tools")} if observe else None,
        "assistant": {"proposals": kinds, "a4": made, "manual": manual, "unavailable": failed,
                      "disabled": [{"function": d["function"], "reason": d["reason"]} for d in disabled]},
        "server_errors": server_errors,
    }
    out = Path(args.out)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=1))
    for row in result["slo"]:
        print(f"{'выполнено' if row['met'] else 'НЕ ВЫПОЛНЕНО':13} {row['text']}: {row['value']}")
    print("Операции:", {k: (v["requests"], v["p95_s"]) for k, v in ops.items()})
    print("Результат:", out)


if __name__ == "__main__":
    main()
