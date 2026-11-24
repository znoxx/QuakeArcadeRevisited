#!/bin/bash

# Берем файл из первого параметра, если он не передан — используем "Procfile"
PROCFILE="${1:-Procfile}"

# Проверяем существование файла
if [ ! -f "$PROCFILE" ]; then
    echo "Ошибка: Файл '$PROCFILE' не найден." >&2
    echo "Использование: $0 [путь_к_procfile]" >&2
    exit 1
fi

echo "Читаем процессы из: $PROCFILE"

# Читаем файл построчно
while IFS= read -r line || [ -n "$line" ]; do
    # Пропускаем пустые строки и комментарии
    [[ "$line" =~ ^[[:space:]]*# ]] && continue
    [[ -z "${line//[[:space:]]/}" ]] && continue

    # Извлекаем команду (все, что строго после первого двоеточия и пробелов)
    cmd=$(echo "$line" | sed -E 's/^[^:]+:[[:space:]]*//')

    if [ -n "$cmd" ]; then
        echo "Отправляем SIGTERM процессу: $cmd"
        # -15 (SIGTERM) завершает процесс мягко, давая ему очистить ресурсы
        pkill -15 -f "$cmd"
    fi
done < "$PROCFILE"

