# -*- coding: utf-8 -*-
"""
Проверка «памяти» без интерфейса.

Запуск:  python selftest.py

Работает на временном файле — твои настоящие данные из data.json не трогаются.
Проверяет, что цели и задачи считаются правильно, а календарь месяца разбивается
на недели так, как ожидает мини-календарь в боковой панели.
"""

import json
import os
import tempfile

# Чтобы русский текст в консоли не превращался в кракозябры:
# переключаем кодовую страницу консоли на UTF-8.
try:
    import ctypes
    import sys
    ctypes.windll.kernel32.SetConsoleOutputCP(65001)
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

import store

TEST_GOALS = [
    ("Выучить английский до B2", "Планирую полгода, каждый день 30 минут",
     "2026-12-20",
     ["Аудирование: подкасты", "Грамматика: времена", "1000 слов"]),
    ("Выпустить первый трек", "Текст уже написан, осталось свести",
     None,
     ["Свести вокал", "Сделать мастер", "Выложить в Telegram-канал"]),
]

TMP = os.path.join(tempfile.gettempdir(), "goals_old_selftest.json")


def main():
    # отдельный файл — настоящие данные не пострадают
    if os.path.exists(TMP):
        os.remove(TMP)
    st = store.Store(TMP)

    # создаём тестовые цели и принимаем их к выполнению
    for title, note, deadline, tasks in TEST_GOALS:
        goal = st.add_goal(title, note, deadline)
        st.accept_goal(goal["id"])
        for task in tasks:
            st.add_task(goal["id"], task)

    # отмечаем часть задач выполненными
    first = st.goals[0]
    st.toggle_task(first["id"], first["tasks"][0]["id"], True)
    st.toggle_task(first["id"], first["tasks"][1]["id"], True)
    st.toggle_goal_done(st.goals[1]["id"], True)

    # смотрим результат
    print("Цели после проверки:")
    for goal in st.goals:
        done = sum(1 for t in goal["tasks"] if t["done"])
        print(f"  - {goal['title']}: {done}/{len(goal['tasks'])} задач, "
              f"прогресс {round(store.goal_progress(goal) * 100)}%")

    done, total = store.task_stats(st.goals)
    print(f"\nОбщий прогресс: {round(store.overall_progress(st.goals) * 100)}%")
    print(f"Задач выполнено: {done} из {total}")

    print("\nНоябрь 2026 по неделям (номера дней месяца):")
    for index in range(5):
        days = store.week_day_numbers(2026, 11, index)
        if days:
            print(f"  неделя {index + 1}: {days[0]}–{days[-1]}")

    print("\nФайл с данными:", st.path)
    print("Его содержимое (первые строки):")
    with open(st.path, "r", encoding="utf-8") as f:
        text = f.read()
    print("\n".join(text.splitlines()[:14]))

    # чистим за собой: временный файл нам не нужен
    if os.path.exists(TMP):
        os.remove(TMP)
    print("\nВременный файл удалён, твои данные не тронуты.")


if __name__ == "__main__":
    main()
