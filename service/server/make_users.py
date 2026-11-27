"""Создаёт личные учётные записи команды и заказчика.

Запуск из корня проекта: python3 service/server/make_users.py
Пишет service/team-access/users.json (папка исключена из Git) и печатает одну строку JSON
для секрета STP_USERS в Hugging Face Spaces. Существующие пароли сохраняются.
"""
import json
import secrets
from pathlib import Path

PEOPLE = {
    "engineer1": "Инженер 1",
    "engineer2": "Инженер 2",
    "engineer3": "Инженер 3",
    "reviewer1": "Рецензент 1",
    "reviewer2": "Рецензент 2",
}
folder = Path(__file__).resolve().parents[1] / "team-access"
folder.mkdir(mode=0o700, exist_ok=True)
path = folder / "users.json"
users = json.loads(path.read_text()) if path.exists() else {}
for login, name in PEOPLE.items():
    users.setdefault(login, {"password": secrets.token_urlsafe(15), "name": name,
                             "roles": ["client", "engineer", "head"], "org": "ORG-A"})
path.write_text(json.dumps(users, ensure_ascii=False, indent=1))
path.chmod(0o600)
print("Файл:", path)
print("Логины и пароли — передайте каждому только его строку:")
for login, info in users.items():
    print(f"  {info['name']}: {login} / {info['password']}")
print("\nЗначение секрета STP_USERS (одной строкой):")
print(json.dumps(users, ensure_ascii=False, separators=(",", ":")))
