"""Классификатор обращений (предложения А1 и А2) без внешних библиотек.

Модель обучена скриптом ml/train.py (TF-IDF по словам и парам слов + логистическая регрессия)
и сохранена в ml/model.json; здесь повторён расчёт scikit-learn: признаки, idf, l2-нормировка, softmax.
"""
import json
import math
import re
from pathlib import Path

PATH = Path(__file__).with_name("ml") / "model.json"
TOKEN = re.compile(r"(?u)\b\w\w+\b")
_model = None


def _load():
    global _model
    if _model is None and PATH.exists():
        _model = json.loads(PATH.read_text())
    return _model


def available():
    return _load() is not None


def version():
    m = _load()
    return m["version"] if m else "—"


def info():
    m = _load()
    if not m:
        return None
    return {"version": m["version"], "trained_on": m["trained_on"], "metrics": m["metrics"]}


def features(text):
    m = _load()
    vocab, idf = m["vectorizer"]["vocab"], m["vectorizer"]["idf"]
    tokens = TOKEN.findall(text.lower())
    grams = tokens + [a + " " + b for a, b in zip(tokens, tokens[1:])]
    counts = {}
    for g in grams:
        j = vocab.get(g)
        if j is not None:
            counts[j] = counts.get(j, 0) + 1
    vec = {j: (1 + math.log(c)) * idf[j] for j, c in counts.items()}
    norm = math.sqrt(sum(v * v for v in vec.values())) or 1.0
    return {j: v / norm for j, v in vec.items()}


def _head(name, x):
    head = _load()["heads"][name]
    scores = [b + sum(w[j] * v for j, v in x.items()) for w, b in zip(head["coef"], head["intercept"])]
    top = max(scores)
    exp = [math.exp(s - top) for s in scores]
    total = sum(exp)
    probs = [e / total for e in exp]
    best = max(range(len(probs)), key=probs.__getitem__)
    labels = head["labels"]
    return {"label": labels[best], "p": round(probs[best], 4), "probs": dict(zip(labels, (round(p, 4) for p in probs)))}


def predict(text):
    x = features(text)
    return {"type": _head("type", x), "priority": _head("priority", x)}


_terms = None
STOP = set("и в во на с со к ко по о об от до за из у при после для что это как мы вы я он она они наш наши ваш ваши мой моя мне нам вам не но или а же ли бы был была были быть есть так также уже ещё еще очень может могут можно этот эта эти тот та те все всё весь вся который которая которые".split())


def explain(text, name, label, k=3):
    """Обоснование (ИИ-05): слова и пары слов текста, сильнее всего поддержавшие выбранный класс."""
    global _terms
    m = _load()
    if _terms is None:
        _terms = {j: term for term, j in m["vectorizer"]["vocab"].items()}
    head = m["heads"][name]
    w = head["coef"][head["labels"].index(label)]
    x = features(text)
    ranked = sorted(((w[j] * v, j) for j, v in x.items() if w[j] > 0), reverse=True)
    words = [_terms[j] for _, j in ranked if not all(t in STOP or len(t) < 4 for t in _terms[j].split())]
    return words[:k]
