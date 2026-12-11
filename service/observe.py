"""Наблюдаемость демонстрационного сервиса (этап оценки): метрики, структурированный журнал, трассировки и стоимость вызовов модели.

Метрики — в памяти процесса, выдаются в формате Prometheus (GET /metrics) и сводкой SLI (GET /api/observe).
Журнал — строки JSON в файле STP_LOG (по умолчанию service/logs/app.jsonl): запросы, вызовы инструментов MCP, вызовы модели.
Трассировка: у каждого HTTP-запроса и фоновой задачи свой trace_id; вложенные операции пишутся как span с parent.
"""
import json
import math
import os
import threading
import time
import uuid
from collections import defaultdict, deque
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parent
# Журнал рядом с базой: в контейнере корневая система только для чтения, запись — в томе состояния.
LOG = Path(os.getenv("STP_LOG") or Path(os.getenv("STP_DB", str(ROOT / "demo.sqlite"))).parent / "logs" / "app.jsonl")
LOG_MAX = 50 * 1024 * 1024  # при 50 МБ файл переименовывается в app.jsonl.1
BUCKETS = (0.05, 0.1, 0.25, 0.5, 1.0, 1.5, 2.0, 5.0, 10.0, 30.0, 60.0)
STARTED = time.time()
_lock = threading.Lock()
_local = threading.local()
_requests = defaultdict(int)          # (route, method, code) → число
_latency = defaultdict(lambda: [0] * (len(BUCKETS) + 1))  # route → гистограмма
_sum = defaultdict(float)
_recent = deque(maxlen=20000)         # (время, route, код, секунды) — окно для SLI
_counters = defaultdict(float)        # прочие счётчики: вызовы инструментов, токены, стоимость
_spans = deque(maxlen=400)            # последние span для просмотра трасс


def route_of(path):
    """Шаблон маршрута без номеров заявок: /api/tickets/ES-0001/decision → /api/tickets/{id}/decision."""
    parts = path.split("?")[0].split("/")
    if len(parts) >= 4 and parts[1] == "api" and parts[2] == "tickets":
        parts[3] = "{id}"
    return "/".join(parts) or "/"


def trace_id():
    return getattr(_local, "trace", None)


@contextmanager
def trace(existing=None):
    """Начать трассу в текущем потоке (HTTP-запрос или фоновая задача)."""
    saved = (getattr(_local, "trace", None), getattr(_local, "span", None))
    _local.trace, _local.span = existing or uuid.uuid4().hex[:16], None
    try:
        yield _local.trace
    finally:
        _local.trace, _local.span = saved


def write(event, **fields):
    record = {"ts": round(time.time(), 3), "event": event, "trace": trace_id(), **fields}
    line = json.dumps(record, ensure_ascii=False, default=str)
    with _lock:
        try:
            LOG.parent.mkdir(parents=True, exist_ok=True)
            if LOG.exists() and LOG.stat().st_size > LOG_MAX:
                LOG.replace(LOG.with_name(LOG.name + ".1"))
            with LOG.open("a", encoding="utf-8") as f:
                f.write(line + "\n")
        except OSError:
            pass  # журнал не должен останавливать обработку заявки; сбой виден по метрикам


@contextmanager
def span(name, **attrs):
    """Вложенная операция трассы: вызов инструмента, модели, проверка сроков."""
    sid, parent = uuid.uuid4().hex[:8], getattr(_local, "span", None)
    _local.span = sid
    started = time.monotonic()
    status = "ok"
    try:
        yield attrs
    except BaseException as exc:
        status = type(exc).__name__
        raise
    finally:
        _local.span = parent
        seconds = round(time.monotonic() - started, 4)
        item = {"trace": trace_id(), "span": sid, "parent": parent, "name": name, "seconds": seconds, "status": status,
                "at": round(time.time(), 3), **attrs}
        with _lock:
            _spans.append(item)
        write("span", **{k: v for k, v in item.items() if k != "trace"})


def http(route, method, code, seconds):
    with _lock:
        _requests[(route, method, code)] += 1
        hist = _latency[route]
        for i, edge in enumerate(BUCKETS):
            if seconds <= edge:
                hist[i] += 1
                break
        else:
            hist[-1] += 1
        _sum[route] += seconds
        _recent.append((time.time(), route, code, seconds))
    write("http", route=route, method=method, code=code, seconds=round(seconds, 4))


def count(name, value=1.0, **labels):
    key = name + ("{" + ",".join(f'{k}="{v}"' for k, v in sorted(labels.items())) + "}" if labels else "")
    with _lock:
        _counters[key] += value


def model_call(seconds, tokens, cost_rub, ok):
    """Вызов модели (ИИ-12): время, токены и стоимость в рублях, посчитанная контроллером по настройкам ассистента."""
    count("stp_llm_calls_total", 1, result="ok" if ok else "fail")
    count("stp_llm_seconds_total", seconds)
    count("stp_llm_tokens_total", tokens)
    count("stp_llm_cost_rub_total", cost_rub)


def percentile(values, q):
    if not values:
        return None
    values = sorted(values)
    return values[min(len(values) - 1, max(0, math.ceil(q * len(values)) - 1))]


def sli(window=3600):
    """Сводка SLI за окно: задержка по маршрутам (p50, p95), доля ошибок 5xx, доступность."""
    border = time.time() - window
    with _lock:
        rows = [r for r in _recent if r[0] >= border]
        counters = dict(_counters)
        spans = list(_spans)[-60:]
    by_route = defaultdict(list)
    for _, route, code, seconds in rows:
        by_route[route].append((code, seconds))
    routes = {}
    for route, items in sorted(by_route.items()):
        secs = [s for _, s in items]
        routes[route] = {"requests": len(items), "p50": percentile(secs, .5), "p95": percentile(secs, .95),
                         "errors": sum(c >= 500 for c, _ in items)}
    total = len(rows)
    failed = sum(r[2] >= 500 for r in rows)
    calls = counters.get('stp_llm_calls_total{result="ok"}', 0) + counters.get('stp_llm_calls_total{result="fail"}', 0)
    return {"window_s": window, "requests": total, "errors_5xx": failed,
            "availability": round(1 - failed / total, 5) if total else None, "routes": routes,
            "llm": {"calls": calls, "failed": counters.get('stp_llm_calls_total{result="fail"}', 0),
                    "seconds": round(counters.get("stp_llm_seconds_total", 0), 2),
                    "tokens": int(counters.get("stp_llm_tokens_total", 0)),
                    "cost_rub": round(counters.get("stp_llm_cost_rub_total", 0), 4)},
            "tools": {k: int(v) for k, v in counters.items() if k.startswith("stp_tool_calls_total")},
            "uptime_s": round(time.time() - STARTED), "spans": spans}


def prometheus(extra=()):
    """Метрики в текстовом формате Prometheus."""
    out = ["# HELP stp_http_requests_total Число HTTP-запросов по маршруту, методу и коду ответа",
           "# TYPE stp_http_requests_total counter"]
    with _lock:
        for (route, method, code), n in sorted(_requests.items()):
            out.append(f'stp_http_requests_total{{route="{route}",method="{method}",code="{code}"}} {n}')
        out += ["# HELP stp_http_request_duration_seconds Время обработки запроса", "# TYPE stp_http_request_duration_seconds histogram"]
        for route, hist in sorted(_latency.items()):
            acc = 0
            for edge, n in zip(BUCKETS + (float("inf"),), hist):
                acc += n
                out.append(f'stp_http_request_duration_seconds_bucket{{route="{route}",le="{"+Inf" if edge == float("inf") else edge}"}} {acc}')
            out.append(f'stp_http_request_duration_seconds_sum{{route="{route}"}} {round(_sum[route], 4)}')
            out.append(f'stp_http_request_duration_seconds_count{{route="{route}"}} {acc}')
        for key, value in sorted(_counters.items()):
            out.append(f"{key} {round(value, 6)}")
    out.append(f"stp_process_start_time_seconds {round(STARTED)}")
    out += list(extra)
    return "\n".join(out) + "\n"


# ---------------------------------------------------------------- дрейф данных (план сопровождения, этап оценки)
def psi(reference, current, floor=0.005):
    """Индекс стабильности распределения (PSI): < 0,1 — без изменений, 0,1–0,25 — заметный сдвиг, ≥ 0,25 — дрейф."""
    keys = set(reference) | set(current)
    ref_total, cur_total = sum(reference.values()) or 1, sum(current.values()) or 1
    value = 0.0
    for k in keys:
        r = max(reference.get(k, 0) / ref_total, floor)
        c = max(current.get(k, 0) / cur_total, floor)
        value += (c - r) * math.log(c / r)
    return round(value, 3)
