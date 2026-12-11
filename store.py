# -*- coding: utf-8 -*-
"""
Хранилище данных.

Всё приложение работает с одним JSON-файлом (data.json) рядом с программой.
Никакой базы данных, никакого сервера, никакой регистрации: файл можно
просто скопировать — и это будет резервная копия твоих целей.

У задачи два поля:
  * date    — плановый день («ГГГГ-ММ-ДД»): в какой день задача «лежит»;
  * done_at — фактический день закрытия: когда её отметили выполненной.
"""

import calendar
import json
import os
import sys
import time
import uuid
from datetime import date, datetime, timedelta

import paths

# Где лежит файл с данными. На Windows — рядом с программой (в собранном .exe
# это папка самого .exe, а не временная папка PyInstaller: иначе data.json
# пропадал бы при закрытии программы). На macOS программа живёт в бандле .app,
# а туда писать нельзя — поэтому данные уходят в Application Support.
paths.ensure_data_dir()
DATA_FILE = paths.data_file()

# Сутки в приложении начинаются не в полночь, а в 5 часов ночи: до пяти
# «сегодня» — это ещё вчерашний день. Так удобнее тем, кто ложится спать
# после полуночи: их день не заканчивается, пока они не спят.
DAY_START_HOUR = 5


def current_day(moment=None):
    """Текущий «день» приложения: до 5:00 ночи это ещё вчера."""
    moment = moment or datetime.now()
    if moment.hour < DAY_START_HOUR:
        return (moment - timedelta(days=1)).date()
    return moment.date()


def day_of_stamp(stamp):
    """День (по правилу 5 часов ночи) для метки времени вида «ГГГГ-ММ-ДДЧЧ:ММ:СС»."""
    if not stamp:
        return None
    try:
        moment = datetime.fromisoformat(stamp)
    except (TypeError, ValueError):
        return None
    return current_day(moment)


def new_id():
    """Короткий уникальный идентификатор для цели или задачи."""
    return uuid.uuid4().hex[:12]


def now():
    return datetime.now().isoformat(timespec="seconds")


def make_goal(title, note="", deadline=None, date_str=None, accepted=False):
    """Создать новую цель. date_str — день, к которому она относится."""
    return {
        "id": new_id(),
        "title": title,
        "note": note,
        "deadline": deadline,      # строка "ГГГГ-ММ-ДД" или None
        "done": False,
        "date": date_str,          # день цели: на каком она «лежит»
        "accepted": accepted,      # принята ли цель к выполнению
        "accepted_at": None,
        "paused_at": None,
        "created": now(),
        "tasks": [],
    }


def goal_accepted(goal):
    """
    Принята ли цель к выполнению.

    У целей, созданных до появления этого поля, его нет — такие цели
    считаются принятыми (иначе старые цели разом исчезли бы из списка).
    """
    return bool(goal.get("accepted", True))


def goal_hidden(goal):
    """
    Скрыта ли цель (поле `hidden`).

    Скрытая цель не показывается нигде, кроме блока «Скрытые цели», и не
    учитывается ни в одной статистике: скрыл — значит убрал из обзора.
    """
    return bool(goal.get("hidden"))


def make_task(title, date_str=None):
    """Создать подзадачу внутри цели. date_str — плановый день или None."""
    return {
        "id": new_id(),
        "title": title,
        "done": False,
        "done_at": None,
        "date": date_str,
        "created": now(),
    }


def parse_date(value):
    """'ГГГГ-ММ-ДД' -> date. None, если даты нет или она битая."""
    if not value:
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return None


def goal_progress(goal):
    """
    Прогресс цели по числу выполненных подзадач: от 0.0 до 1.0.
    Если у цели нет подзадач, она считается не начатой.
    """
    if goal.get("done"):
        return 1.0
    tasks = goal.get("tasks") or []
    if not tasks:
        return 0.0
    done = sum(1 for t in tasks if t.get("done"))
    return done / len(tasks)


def overall_progress(goals):
    """Средний прогресс по принятым целям (непринятые и скрытые не в счёт)."""
    started = [g for g in goals if goal_accepted(g) and not goal_hidden(g)]
    if not started:
        return 0.0
    return sum(goal_progress(g) for g in started) / len(started)


def task_stats(goals):
    """Всего задач и сколько из них выполнено (скрытые цели не в счёт)."""
    visible = [g for g in goals if not goal_hidden(g)]
    total = sum(len(g.get("tasks") or []) for g in visible)
    done = sum(1 for g in visible for t in (g.get("tasks") or []) if t.get("done"))
    return done, total


def task_done_date(task):
    """Дата, когда задача была закрыта (None — если не закрыта).

    Это «день приложения»: если закрыли в час ночи, день ещё вчерашний.
    """
    stamp = task.get("done_at")
    if not stamp:
        return None
    try:
        moment = datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%S")
    except (TypeError, ValueError):
        return None
    return current_day(moment)


def goal_done_date(goal):
    """Дата, когда цель была закрыта (None — если не закрыта)."""
    return task_done_date(goal)


def goal_locked(goal, today=None):
    """
    Закрытую цель трогать нельзя.

    Пока день закрытия — сегодняшний, отметку ещё можно снять, цель можно
    поставить на паузу или отклонить (страховка от промаха). На следующий
    день закрытие становится окончательным.
    """
    if not goal.get("done"):
        return False
    day = goal_done_date(goal)
    if day is None:
        return True
    return day != (today or current_day())


def tasks_for_date(goals, day_date):
    """Все задачи, запланированные на этот день: список пар (цель, задача)."""
    key = day_date.isoformat()
    result = []
    for goal in goals:
        if goal_hidden(goal):
            continue
        for task in goal.get("tasks") or []:
            if task.get("date") == key:
                result.append((goal, task))
    return result


def tasks_planned_in_month(goals, year, month):
    """Сколько задач запланировано в этом месяце."""
    count = 0
    for goal in goals:
        if goal_hidden(goal):
            continue
        for task in goal.get("tasks") or []:
            day = parse_date(task.get("date"))
            if day and day.year == year and day.month == month:
                count += 1
    return count


def day_progress(goals, day_date):
    """Сколько задач дня выполнено и сколько всего: (выполнено, всего)."""
    items = tasks_for_date(goals, day_date)
    done = sum(1 for _, t in items if t.get("done"))
    return done, len(items)


def month_closed_goals(goals, year, month):
    """Сколько целей закрыли за этот месяц (скрытые цели не в счёт)."""
    count = 0
    for g in goals:
        if goal_hidden(g):
            continue
        if not g.get("done"):
            continue
        day = goal_done_date(g)
        if day and day.year == year and day.month == month:
            count += 1
    return count


def week_range(day_date):
    """Понедельник и воскресенье недели, в которую попал день."""
    first = day_date - timedelta(days=day_date.weekday())
    return first, first + timedelta(days=6)


def week_closed_goals(goals, day_date):
    """Сколько целей закрыли за неделю выбранного дня (скрытые не в счёт)."""
    first, last = week_range(day_date)
    count = 0
    for g in goals:
        if goal_hidden(g):
            continue
        if not g.get("done"):
            continue
        day = goal_done_date(g)
        if day and first <= day <= last:
            count += 1
    return count


def carried_into(goals, day_date):
    """Сколько задач на этот день перенесено с прошлых дней."""
    key = day_date.isoformat()
    return sum(1 for g in goals for t in (g.get("tasks") or [])
               if t.get("date") == key and t.get("carried_from"))


def month_activity(goals, year, month):
    """Сколько задач закрыто в каждый день месяца: {номер дня: количество}."""
    activity = {}
    for goal in goals:
        if goal_hidden(goal):
            continue
        for task in goal.get("tasks") or []:
            done = task_done_date(task)
            if done and done.year == year and done.month == month:
                activity[done.day] = activity.get(done.day, 0) + 1
    return activity


def month_closed_per_day(goals, year, month):
    """
    Сколько всего закрыто в каждый день месяца — цели и задачи.

    По этому числу календарь красит ячейку дня: три и больше — ярко-красный,
    два — тусклее, одно — еле заметно.
    """
    counts = {}
    for goal in goals:
        if goal_hidden(goal):
            continue
        closed = goal_done_date(goal)
        if closed and closed.year == year and closed.month == month:
            counts[closed.day] = counts.get(closed.day, 0) + 1
    for day, amount in month_activity(goals, year, month).items():
        counts[day] = counts.get(day, 0) + amount
    return counts


def month_goals_stats(goals, year, month):
    """
    Цели месяца: всего, выполнено, не начато.

    Месяц считается по дню цели (`date`); у закрытой цели это день закрытия,
    у непринятой — день, когда её создали. Скрытые цели не считаются.
    """
    total = done = not_started = 0
    for goal in goals:
        if goal_hidden(goal):
            continue
        day = parse_date(goal.get("date"))
        if not day or (day.year, day.month) != (year, month):
            continue
        total += 1
        if goal.get("done"):
            done += 1
        elif not goal_accepted(goal):
            not_started += 1
    return total, done, not_started


def month_tasks_stats(goals, year, month):
    """Задачи месяца: сколько выполнено из запланированных на этот месяц."""
    done = total = 0
    for goal in goals:
        if goal_hidden(goal):
            continue
        for task in goal.get("tasks") or []:
            day = parse_date(task.get("date"))
            if not day or (day.year, day.month) != (year, month):
                continue
            total += 1
            if task.get("done"):
                done += 1
    return done, total


def closed_days(goals):
    """Дни, в которые что-то закрывали: цель или задачу."""
    days = set()
    for goal in goals:
        if goal_hidden(goal):
            continue
        day = goal_done_date(goal)
        if day:
            days.add(day)
        for task in goal.get("tasks") or []:
            day = task_done_date(task)
            if day:
                days.add(day)
    return days


def streak(goals, today=None):
    """
    Сколько дней подряд шли закрытия (цели или задачи).

    Сегодняшний день ещё не закончился: если сегодня ничего не закрыто,
    стрик не прерывается — он просто ждёт продолжения. Считаем по правилу
    5 часов ночи, как и все остальные дни в приложении.
    """
    today = today or current_day()
    days = closed_days(goals)
    start = today if today in days else today - timedelta(days=1)
    count = 0
    day = start
    while day in days:
        count += 1
        day -= timedelta(days=1)
    return count


def month_progress(goals, year, month):
    """
    Прогресс месяца: задачи, закрытые за месяц, делённые на все задачи.
    Возвращает (доля от 0 до 1, закрыто за месяц, всего задач).
    """
    visible = [g for g in goals if not goal_hidden(g)]
    total = sum(len(g.get("tasks") or []) for g in visible)
    done = sum(month_activity(visible, year, month).values())
    if not total:
        return 0.0, done, total
    return done / total, done, total


def week_day_numbers(year, month, week_index):
    """Номера дней месяца, попавших в неделю (0 — первая неделя)."""
    first, days = calendar.monthrange(year, month)
    result = []
    for i in range(7):
        day = week_index * 7 + i - first + 1
        if 1 <= day <= days:
            result.append(day)
    return result


def week_activity(goals, year, month, week_index):
    """Сколько задач закрыто в каждый день недели: {номер дня: количество}."""
    activity = month_activity(goals, year, month)
    return {day: activity.get(day, 0) for day in week_day_numbers(year, month, week_index)}


def tasks_done_on(goals, day_date):
    """Всё, что закрыто в этот день: список пар (цель, задача)."""
    result = []
    for goal in goals:
        for task in goal.get("tasks") or []:
            if task_done_date(task) == day_date:
                result.append((goal, task))
    return result


class Store:
    """Загрузка и сохранение данных в JSON."""

    def __init__(self, path=DATA_FILE):
        self.path = path
        self.data = {"version": 1, "goals": []}
        self.load()

    def load(self):
        if not os.path.exists(self.path):
            return
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except (json.JSONDecodeError, OSError) as exc:
            # Битый файл не должен ронять программу: отодвигаем его в .bak
            try:
                os.replace(self.path, self.path + ".bak")
            except OSError:
                pass
            print("Не удалось прочитать файл данных (%s). Создан новый." % exc)
            return
        if isinstance(data, dict) and isinstance(data.get("goals"), list):
            self.data = data
            self._migrate_task_dates()
            self._migrate_goal_dates()
            self._migrate_closed_goal_dates()

    def _migrate_task_dates(self):
        """
        Старые задачи (сделанные до появления планового дня) ставим на сегодня,
        чтобы они сразу появились в списке дня.
        """
        changed = False
        for goal in self.data.get("goals", []):
            for task in goal.get("tasks") or []:
                if "date" not in task:
                    task["date"] = current_day().isoformat()
                    changed = True
        if changed:
            print("Старые задачи поставлены на сегодняшний день.")
            self.save()

    def _migrate_goal_dates(self):
        """Старым целям ставим свой день — по дате создания."""
        changed = False
        for goal in self.data.get("goals", []):
            if "date" not in goal:
                day = day_of_stamp(goal.get("created"))
                goal["date"] = day.isoformat() if day else current_day().isoformat()
                changed = True
        if changed:
            self.save()

    def _migrate_closed_goal_dates(self):
        """
        Закрытая цель остаётся в том дне, когда её закрыли: свой день цели
        приводим к дню закрытия (день считается по правилу 5 часов ночи).
        """
        changed = False
        for goal in self.data.get("goals", []):
            if not goal.get("done"):
                continue
            day = day_of_stamp(goal.get("done_at"))
            if day is None:
                continue
            if goal.get("date") != day.isoformat():
                goal["date"] = day.isoformat()
                changed = True
        if changed:
            print("Закрытые цели поставлены в день, когда их закрыли.")
            self.save()

    def save(self):
        """Сохранить данные. Запись атомарная: сначала во временный файл."""
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.data, f, ensure_ascii=False, indent=2)
        # Windows на миг может придержать файл (на него смотрит наблюдатель за
        # изменениями), поэтому пробуем заменить файл несколько раз.
        last = None
        for attempt in range(8):
            try:
                os.replace(tmp, self.path)
                return
            except PermissionError as exc:
                last = exc
                time.sleep(0.05 * (attempt + 1))
        raise last

    # --- доступ к данным -------------------------------------------------

    @property
    def goals(self):
        return self.data.setdefault("goals", [])

    # --- план по месяцу ---------------------------------------------------

    def find_goal(self, goal_id):
        for g in self.goals:
            if g.get("id") == goal_id:
                return g
        return None

    def add_goal(self, title, note="", deadline=None, date_str=None, accepted=False):
        goal = make_goal(title, note, deadline, date_str, accepted)
        self.goals.append(goal)
        self.save()
        return goal

    def accept_goal(self, goal_id, date_str=None):
        """
        Принять цель к выполнению: она переезжает в рабочий список дня.

        date_str — день, на котором цель начинают выполнять (обычно
        выбранный в окне день). Незакрытые задачи цели тоже переезжают
        на этот день — иначе они остались бы в том дне, где цель ещё
        не работала.
        """
        goal = self.find_goal(goal_id)
        if not goal:
            return None
        goal["accepted"] = True
        goal["accepted_at"] = now()
        goal["paused_at"] = None
        if date_str:
            goal["date"] = date_str
            day = parse_date(date_str)
            if day:
                for task in goal.get("tasks") or []:
                    if task.get("done"):
                        continue
                    planned = parse_date(task.get("date"))
                    if not planned or planned < day:
                        task["date"] = date_str
        self.save()
        return goal

    def pause_goal(self, goal_id):
        """
        Поставить цель на паузу: она уходит обратно в непринятые.

        У неё остаётся метка паузы — в списке непринятых у неё вместо
        кнопки «Принять» будет синяя кнопка «Пауза». Пауза — это не отказ:
        задачи и вся история цели сохраняются, её можно принять снова.
        """
        goal = self.find_goal(goal_id)
        if not goal:
            return None
        if goal_locked(goal):
            # Закрытую в прошлом цель нельзя поставить на паузу.
            return None
        goal["accepted"] = False
        goal["accepted_at"] = None
        goal["paused_at"] = now()
        self.save()
        return goal

    def reject_goal(self, goal_id):
        """
        Отклонить цель: она уходит из рабочего списка дня обратно в
        непринятые, где у неё снова появляется кнопка «Принять».
        """
        goal = self.find_goal(goal_id)
        if not goal:
            return None
        if goal_locked(goal):
            # Закрытую в прошлом цель нельзя отклонить.
            return None
        goal["accepted"] = False
        goal["accepted_at"] = None
        goal["paused_at"] = None
        self.save()
        return goal

    def update_goal(self, goal_id, title, note, deadline):
        goal = self.find_goal(goal_id)
        if goal:
            goal["title"] = title
            goal["note"] = note
            goal["deadline"] = deadline
            self.save()

    def delete_goal(self, goal_id):
        self.data["goals"] = [g for g in self.goals if g.get("id") != goal_id]
        self.save()

    def hide_goal(self, goal_id):
        """
        Скрыть цель: она пропадает из списка дня и из статистики.

        Скрытая цель остаётся в данных — её можно вернуть из блока
        «Скрытые цели».
        """
        goal = self.find_goal(goal_id)
        if not goal:
            return None
        goal["hidden"] = True
        self.save()
        return goal

    def unhide_goal(self, goal_id, to_pending=True):
        """
        Вернуть скрытую цель.

        Открытая цель возвращается в непринятые: так её сразу видно в списке
        и можно снова принять к работе. Закрытая цель остаётся закрытой —
        у неё свой день закрытия.
        """
        goal = self.find_goal(goal_id)
        if not goal:
            return None
        goal["hidden"] = False
        if to_pending and not goal.get("done"):
            goal["accepted"] = False
            goal["accepted_at"] = None
            goal["paused_at"] = None
        self.save()
        return goal

    def add_task(self, goal_id, title, date_str=None):
        """Добавить подзадачу. date_str — плановый день «ГГГГ-ММ-ДД» или None."""
        goal = self.find_goal(goal_id)
        if goal:
            goal.setdefault("tasks", []).append(make_task(title, date_str))
            self.save()

    def carry_overdue(self, today=None):
        """
        Невыполненные задачи и цели с прошлых дней переносятся на сегодня.

        Задача, которую не сделали вчера, сама переезжает на текущий день
        (и так каждый день, пока её не выполнят). Дата, с которой задача
        пришла, сохраняется в carried_from — её видно в интерфейсе.

        С незакрытыми целями то же самое: цель, которую не закрыли вчера,
        переезжает на сегодняшний день (свой день цели — goal["date"]).
        """
        today = today or current_day()
        key = today.isoformat()
        moved = 0
        for goal in self.goals:
            for task in goal.get("tasks") or []:
                if task.get("done"):
                    continue
                planned = parse_date(task.get("date"))
                if not planned or planned >= today:
                    continue
                task.setdefault("carried_from", planned.isoformat())
                task["date"] = key
                moved += 1
        for goal in self.goals:
            if goal.get("done"):
                continue
            planned = parse_date(goal.get("date"))
            if not planned or planned >= today:
                continue
            goal.setdefault("carried_from", planned.isoformat())
            goal["date"] = key
            moved += 1
        if moved:
            self.save()
        return moved

    def set_task_date(self, goal_id, task_id, date_str):
        """Назначить задаче другой день (или None — день не назначен)."""
        goal = self.find_goal(goal_id)
        if not goal:
            return
        for t in goal.get("tasks", []):
            if t.get("id") == task_id:
                t["date"] = date_str
                break
        self.save()

    def toggle_task(self, goal_id, task_id, checked):
        """Поставить или снять галочку у задачи."""
        goal = self.find_goal(goal_id)
        if not goal:
            return
        for t in goal.get("tasks", []):
            if t.get("id") == task_id:
                was_done = bool(t.get("done"))
                t["done"] = checked
                if checked:
                    if not was_done:
                        stamp = now()
                        # Запоминаем, когда задача закрыта — из этого строится график.
                        t["done_at"] = stamp
                        # Закрытая задача остаётся на том дне, когда её закрыли
                        # (день считается по правилу 5 часов ночи).
                        t["date"] = day_of_stamp(stamp).isoformat()
                else:
                    t["done_at"] = None
                break
        self.save()

    def delete_task(self, goal_id, task_id):
        goal = self.find_goal(goal_id)
        if goal:
            goal["tasks"] = [t for t in goal.get("tasks", []) if t.get("id") != task_id]
            self.save()

    def toggle_goal_done(self, goal_id, done):
        goal = self.find_goal(goal_id)
        if goal:
            if goal.get("done") and not done:
                # Отметку «выполнено» можно снять только в тот день, когда цель
                # закрыли. В следующие дни закрытие остаётся навсегда.
                closed_day = day_of_stamp(goal.get("done_at"))
                if closed_day != current_day():
                    return
                self._reopen_goal(goal)
                self.save()
                return
            goal["done"] = done
            goal["done_at"] = now() if done else None
            if done:
                stamp = now()
                # Снимок прежнего состояния — чтобы в этот же день закрытие
                # можно было отменить одной кнопкой.
                goal["closed_snapshot"] = [
                    {"id": t.get("id"), "done": bool(t.get("done")),
                     "date": t.get("date"), "done_at": t.get("done_at")}
                    for t in goal.get("tasks") or []
                ]
                goal["planned_date"] = goal.get("date")
                # Цель остаётся в том дне, в котором её закрыли.
                day = day_of_stamp(stamp)
                goal["date"] = day.isoformat()
                for t in goal.get("tasks", []):
                    if t.get("done"):
                        # Уже закрыта — её день закрытия не меняем.
                        continue
                    t["done"] = True
                    t["done_at"] = stamp
                    t["date"] = day.isoformat()
            self.save()

    def _reopen_goal(self, goal):
        """Отменить закрытие цели: вернуть её в работу (только в день закрытия)."""
        snapshot = goal.get("closed_snapshot")
        if isinstance(snapshot, list):
            by_id = {s.get("id"): s for s in snapshot}
            for t in goal.get("tasks") or []:
                s = by_id.get(t.get("id"))
                if not s:
                    continue
                t["done"] = bool(s.get("done"))
                t["date"] = s.get("date")
                t["done_at"] = s.get("done_at")
        goal.pop("closed_snapshot", None)
        planned = goal.pop("planned_date", None)
        goal["date"] = planned or current_day().isoformat()
        goal["done"] = False
        goal["done_at"] = None
