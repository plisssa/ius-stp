"""Проверка порога дрейфа (FR-032, SC-011): ложные срабатывания на обычном потоке и обнаружение настоящего сдвига.

Эталон — демонстрационный набор service/data.json, на котором проверялся ассистент; PSI считает та же функция, что и сервис
(service/observe.py). Неделя обращений моделируется выборкой с возвращением из эталона (обычный поток) или из смеси
эталона и изменённого потока (дрейф). Порог дрейфа 0,25, нижняя граница выборки — ai.drift_min = 100 заявок.
Запуск из корня репозитория: python3 evaluation/drift/drift_check.py → evaluation/drift/drift_check.json
"""
import collections
import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "service"))
import observe  # noqa: E402

LIMIT, WEEKS, SEED = 0.25, 2000, 2026
tickets = json.loads((ROOT / "service/data.json").read_text())["tickets"]
REF_TOPIC = collections.Counter(t["topic"] for t in tickets)
REF_TYPE = collections.Counter(t["type"] for t in tickets)
POOL = [(t["topic"], t["type"]) for t in tickets]


def week(rnd, n, shift=None):
    """n заявок недели; shift(rnd) возвращает изменённую заявку или None — тогда заявка берётся из эталона."""
    out = []
    for _ in range(n):
        x = shift(rnd) if shift else None
        out.append(x or rnd.choice(POOL))
    return out


def alarm(sample):
    topic = observe.psi(REF_TOPIC, collections.Counter(t for t, _ in sample))
    kind = observe.psi(REF_TYPE, collections.Counter(k for _, k in sample))
    return max(topic, kind)


def rate(rnd, n, shift=None, limit=LIMIT):
    return round(sum(alarm(week(rnd, n, shift)) >= limit for _ in range(WEEKS)) / WEEKS, 4)


def new_category(share):
    return lambda rnd: ("Новая категория", "Ошибка") if rnd.random() < share else None


def surge(topic, share):
    """Доля одной категории после выпуска версии продукта растёт до share."""
    base = REF_TOPIC[topic] / sum(REF_TOPIC.values())
    extra = (share - base) / (1 - base)
    same = [p for p in POOL if p[0] == topic]
    return lambda rnd: rnd.choice(same) if rnd.random() < extra else None


def type_shift(kind, share):
    base = REF_TYPE[kind] / sum(REF_TYPE.values())
    extra = (share - base) / (1 - base)
    same = [p for p in POOL if p[1] == kind]
    return lambda rnd: rnd.choice(same) if rnd.random() < extra else None


def main():
    rnd = random.Random(SEED)
    sizes = (30, 50, 100, 200, 2500)
    res = {"limit": LIMIT, "weeks": WEEKS, "seed": SEED, "reference": {"topic": REF_TOPIC, "type": REF_TYPE},
           "false_alarm": {n: rate(rnd, n) for n in sizes},
           "warning_0_1": {n: rate(rnd, n, limit=0.1) for n in sizes}, "detection": {}}
    scenarios = {"Новая категория обращений": [(s, new_category(s)) for s in (0.02, 0.05, 0.1, 0.2)],
                 "Рост категории «Обновление» после выпуска": [(s, surge("Обновление", s)) for s in (0.35, 0.45, 0.55, 0.65)],
                 "Рост вопросов по функционалу": [(s, type_shift("Вопрос по функционалу", s)) for s in (0.2, 0.3, 0.4, 0.5)]}
    for name, items in scenarios.items():
        res["detection"][name] = [{"share": s, **{str(n): rate(rnd, n, f) for n in (100, 2500)}, "2500_warning": rate(rnd, 2500, f, 0.1)}
                                  for s, f in items]
    (Path(__file__).with_name("drift_check.json")).write_text(json.dumps(res, ensure_ascii=False, indent=1))
    print("Ложные срабатывания (PSI ≥ 0,25) по размеру недели:", res["false_alarm"])
    print("Предупреждения (PSI ≥ 0,1):", res["warning_0_1"])
    for name, rows in res["detection"].items():
        print(name, rows)


if __name__ == "__main__":
    main()
