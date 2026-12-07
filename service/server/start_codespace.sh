#!/usr/bin/env bash
# Запуск общего сервиса в GitHub Codespaces. Из корня репозитория: bash service/server/start_codespace.sh
set -eu
: "${CODESPACE_NAME:?Запустите команду в терминале Codespace}"
: "${GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN:?Нет домена переадресации портов Codespaces}"
cd "$(dirname "$0")/.."
export STP_DOMAIN="${CODESPACE_NAME}-8765.${GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN}"
python3 server/make_users.py | sed '/^Значение секрета/,$d'
sudo chgrp 10001 team-access/users.json
chmod 640 team-access/users.json
sudo install -d -o 10001 -g 10001 -m 700 team-access/state
compose=(docker compose -f compose.yaml -f server/compose.codespaces.yaml)
# app и tools собираются из одного Dockerfile: по очереди, иначе параллельная сборка в Codespaces
# портит кеш («parent snapshot … does not exist»). При сбое кеш сборки очищается и сборка повторяется.
build() { "${compose[@]}" build app && "${compose[@]}" build tools; }
if ! build; then
    echo "Сборка не удалась — очищаю кеш сборки Docker и повторяю."
    docker builder prune -af >/dev/null
    build
fi
"${compose[@]}" up -d app tools ollama
for attempt in {1..60}; do
    if "${compose[@]}" exec -T ollama ollama list >/dev/null 2>&1; then break; fi
    sleep 2
done
"${compose[@]}" exec -T ollama ollama pull qwen2.5:0.5b
"${compose[@]}" restart app >/dev/null  # перечитать учётные записи
code=000
for attempt in {1..60}; do
    code=$(curl -s -o /dev/null -w "%{http_code}" -H "Host: $STP_DOMAIN" http://127.0.0.1:8765/ || true)
    [ "$code" = "200" ] && break
    sleep 2
done
if [ "$code" != "200" ]; then
    echo "Сервис не отвечает на 127.0.0.1:8765 (код $code). Состояние контейнеров и журнал приложения:"
    "${compose[@]}" ps
    "${compose[@]}" logs --tail 40 app tools
    exit 1
fi
echo "Сервис отвечает внутри Codespace."
if ! gh codespace ports visibility 8765:public -c "$CODESPACE_NAME" >/dev/null 2>&1; then
    echo "Откройте вкладку PORTS рядом с терминалом. Если строки 8765 нет — Add Port → 8765."
    echo "Затем правый клик по строке 8765 → Port Visibility → Public."
fi
printf '\nСервис: https://%s\n' "$STP_DOMAIN"
echo "Остановка после показа: Codespaces → Stop codespace (данные сохраняются в team-access/state)."
