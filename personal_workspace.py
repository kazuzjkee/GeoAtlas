"""Private, account-bound read model. Only trusted server events qualify for awards."""
from collections import Counter, defaultdict, deque
from contextlib import closing
from datetime import datetime, timezone
import hashlib

import db


# id, icon, title, description, rule, target
AWARDS = (
    ("first_steps", "🌱", "Первые шаги", "Точность в практикуме",
     "В одной серии из пяти разных заданий региона дать не менее четырёх верных ответов или получить от 80% на проверенном экзамене.", 5),
    ("geo_erudite", "🧠", "Краевед-отличник", "Разные способы изучения территории",
     "Верно решить задания четырёх разных типов практикума или сдать проверенный комплексный экзамен на 100%.", 4),
    ("sniper", "🎯", "Снайпер по райцентрам", "Точность на карте",
     "В завершённой дуэли три раунда подряд указать центр с погрешностью менее 15 км.", 3),
    ("hydrologist", "🌊", "Мастер топонимики", "Знание речной сети",
     "Набрать 100% на проверенном тесте по рекам. Учитывается только подтверждённая история.", 100),
    ("speedrunner", "⚡", "Быстрый ум", "Скорость без потери точности",
     "Ответить во всех раундах завершённой дуэли по центрам за половину общего лимита с точностью выше 80%.", 1),
    ("steel_nerves", "🛡", "Неудержимый", "Безупречный экзамен",
     "Сдать проверенный экзамен на 100% без зарегистрированных нарушений. Только подтверждённая история.", 100),
    ("don_master", "🏆", "Абсолютный триумф", "Знание Ростовской области",
     "Верно решить пять разных заданий подряд по Ростовской области или сдать проверенный экзамен региона на 100%.", 5),
    ("cartographer", "🧩", "Картографический гроссмейстер", "Сборка территории",
     "Собрать все части в дуэли-пазле без зарегистрированных штрафов.", 1),
    ("duel_master", "⚔", "Гладиатор дуэлей", "Географическое состязание",
     "Выиграть завершённую дуэль у другого пользователя.", 1),
    ("researcher", "🔎", "Исследователь", "Самостоятельная работа",
     "Получить проверку преподавателя по отправленному учебному заданию.", 1),
)
TARGETS = {key: target for key, *_, target in AWARDS}


def _award(conn, uid, key, ts):
    if ts and ts > 0:
        conn.execute("""INSERT INTO user_achievements(user_id,achievement_id,earned_at)
            VALUES(?,?,?) ON CONFLICT(user_id,achievement_id) DO NOTHING""", (uid, key, ts))


def record_duel(room):
    """Snapshot both perspectives once. Never store opponent identity or invite codes."""
    players = list(room.players.values())
    if room.status != "finished" or len(players) != 2 or not room.start_time:
        return
    if room.winner not in (*room.players, "draw"):
        return
    ids = {p.owner_user_id for p in players}
    if len(ids) != 2 or not all(isinstance(uid, int) and uid > 0 for uid in ids):
        return
    finished = room.end_time or max(p.finish_time or 0 for p in players)
    if finished < room.start_time:
        return
    key = hashlib.sha256(f"{room.room_id}:{room.created_at}".encode()).hexdigest()
    with closing(db._conn()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        for p, other in (players, players[::-1]):
            uid = p.owner_user_id
            if not conn.execute("SELECT 1 FROM users WHERE id=?", (uid,)).fetchone():
                continue
            outcome = "draw" if room.winner == "draw" else "win" if room.winner == p.player_id else "loss"
            streak = best = correct = answered = 0
            n = len(room.questions)
            if room.mode == "center":
                for i in range(n):
                    answer = room.round_answers.get(str(i), {}).get(p.player_id, {})
                    if answer and not answer.get("timed_out"):
                        answered += 1
                        correct += int(bool(answer.get("correct")))
                    streak = streak + 1 if answer.get("distance", 9999) < 15 else 0
                    best = max(best, streak)
            fast = (answered == n and n > 0 and correct * 5 > n * 4 and p.finish_time is not None
                    and 0 <= p.finish_time - room.start_time <= n * room.round_duration / 2)
            puzzle = (room.mode == "puzzle" and not p.mistakes and p.total > 0
                      and len(set(p.placed_ids) & set(room.puzzle_piece_ids)) == p.total)
            saved = conn.execute("""INSERT INTO personal_duels
                (user_id,match_key,mode,region,outcome,score,opponent_score,finished_at,streak,fast,perfect_puzzle)
                VALUES(?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(user_id,match_key) DO NOTHING""",
                (uid, key, room.mode, room.region, outcome, p.score, other.score, finished, best, fast, puzzle))
            if saved.rowcount:
                for award, met in (("sniper", best >= 3), ("speedrunner", fast),
                                   ("cartographer", puzzle), ("duel_master", outcome == "win")):
                    if met:
                        _award(conn, uid, award, finished)


def _progress(attempts, results, reviewed, duels):
    values, dates = Counter(), {}

    def track(key, value, ts):
        target = TARGETS[key]
        values[key] = max(values[key], min(value, target))
        if value >= target and ts and ts > 0:
            dates[key] = min(dates.get(key, ts), ts)

    series = defaultdict(lambda: deque(maxlen=5))
    types = set()
    for row in attempts:
        region, ts = row["region"], row["created_at"]
        if row["is_correct"]:
            types.add(row["task_type"])
            track("geo_erudite", len(types), ts)
        window = series[region]
        window.append((row["task_id"], row["is_correct"]))
        # Repeated answers to one task never count as multiple tasks.
        distinct = dict(window)
        correct = sum(distinct.values())
        # Count eligible tasks, including at most one incorrect answer.
        track("first_steps", min(len(distinct), correct + 1), ts)
        if region == "rostov":
            run = set()
            for task, ok in reversed(window):
                if not ok or task in run:
                    break
                run.add(task)
            track("don_master", len(run), ts)
    for row in results:
        if row["verification_status"] != "verified_exam" or not row["is_exam"]:
            continue
        score, total, ts = row["score"], row["max_score"], row["created_at"]
        if score is None or not total or not 0 <= score <= total:
            continue
        pct = score * 100 // total
        category = (row["quiz_type"] or "").lower()
        track("first_steps", 5 if pct >= 80 else 0, ts)
        if category == "mixed" or "комплекс" in category:
            track("geo_erudite", 4 if pct == 100 else 0, ts)
        if category in ("river", "rivers", "реки", "поиск рек"):
            track("hydrologist", pct, ts)
        if row["violations"] == 0:
            track("steel_nerves", pct, ts)
        if row["region"] == "rostov" and pct == 100:
            track("don_master", 5, ts)
    for row in duels:
        for key, value in (("sniper", row["streak"]), ("speedrunner", row["fast"]),
                           ("cartographer", row["perfect_puzzle"]), ("duel_master", row["outcome"] == "win")):
            track(key, int(value), row["finished_at"])
    if reviewed:
        track("researcher", 1, reviewed)
    return values, dates


def workspace(uid):
    # No e-mail fallback: legacy rows without a stable owner remain unassigned.
    with db._read_conn() as conn:
        def rows(sql):
            return [dict(row) for row in conn.execute(sql, (uid,))]

        account = rows("""SELECT full_name,grp,role,created_at,university_verified
            FROM users WHERE id=?""")[0]
        attempts = rows("""SELECT task_id,task_type,region,is_correct,target_object_name,created_at
            FROM practice_attempts WHERE user_id=? ORDER BY created_at,id""")
        results = rows("""SELECT region,quiz_type,score,max_score,accuracy,created_at,is_exam,
            verification_status,violations FROM results WHERE user_id=? ORDER BY created_at""")
        duels = rows("""SELECT mode,region,outcome,score,opponent_score,finished_at,streak,fast,perfect_puzzle
            FROM personal_duels WHERE user_id=? ORDER BY finished_at DESC""")
        projects = rows("""SELECT id,title,region,updated_at,CASE
            WHEN NOT json_valid(state_json) THEN 'laboratory'
            WHEN json_type(state_json,'$.studio')='object' THEN 'studio'
            WHEN json_type(state_json,'$.hydrology')='object' THEN 'hydrology'
            ELSE 'laboratory' END AS module FROM lab_projects WHERE user_id=?""")
        projects += rows("""SELECT id,title,region,updated_at,'atlases' AS module FROM edu_atlases
            WHERE owner_id=? AND is_system=0""")
        reviews = rows("""SELECT s.assignment_id, r.score, r.created_at,
            json_extract(a.specification_json,'$.title') AS title
            FROM edu_reviews r JOIN edu_submissions s ON s.id=r.submission_id
            JOIN edu_assignment_versions a ON a.assignment_id=s.assignment_id AND a.version=s.assignment_version
            WHERE s.student_id=? AND r.action='reviewed' ORDER BY r.created_at DESC""")
        earned = {r["achievement_id"]: r["earned_at"] for r in rows(
            "SELECT achievement_id,earned_at FROM user_achievements WHERE user_id=?")}

    # Reconcile trusted history on first access, including accounts created before v11.
    progress, dates = _progress(attempts, results, reviews[-1]["created_at"] if reviews else None, duels)
    if dates.keys() - earned.keys():
        with closing(db._conn()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            for key, ts in dates.items():
                _award(conn, uid, key, ts)
            earned = dict(conn.execute(
                "SELECT achievement_id,earned_at FROM user_achievements WHERE user_id=?", (uid,)))
    awards = [
        dict(id=key, icon=icon, title=title, description=description, rule=rule,
             progress=target if key in earned else progress[key], target=target, earned_at=earned.get(key))
        for key, icon, title, description, rule, target in AWARDS
    ]
    regions, daily, outcomes = defaultdict(Counter), defaultdict(Counter), Counter()
    for row in attempts:
        date = datetime.fromtimestamp(row["created_at"], timezone.utc).date().isoformat()
        for bucket in (daily[date], regions[row["region"]]):
            bucket["answers"] += 1
            bucket["correct"] += row["is_correct"]
    for row in duels:
        outcomes[row["outcome"]] += 1
    terms = db.get_student_terms_progress(uid)
    mistakes = db.get_student_mistakes_heatmap("", user_id=uid)["by_object"]
    weak = sorted((dict(name=name, errors=r["errors"], term=r.get("term_slug"))
                   for name, r in mistakes.items() if r["errors"]), key=lambda obj: -obj["errors"])[:6]
    projects.sort(key=lambda project: project["updated_at"], reverse=True)
    return {
        "account": account, "achievements": awards, "projects": projects,
        "practice": {
            "answers": len(attempts), "correct": sum(a["is_correct"] for a in attempts),
            "tasks": len({(a["region"], a["task_id"]) for a in attempts}),
            "regions": regions, "daily": [dict(day=d, **v) for d, v in list(daily.items())[-30:]],
            "recent": attempts[-6:][::-1], "weak": weak,
            "terms": {k: terms[k] for k in ("viewed_count", "due_count", "verified_count")},
        },
        "tests": {"total": len(results), "recent": results[-10:][::-1],
                  "best": max((r["accuracy"] for r in results if r["accuracy"] is not None), default=None)},
        "education": {"completed": len({r["assignment_id"] for r in reviews}), "reviews": reviews[:6]},
        "duels": {"total": len(duels), "wins": outcomes["win"], "losses": outcomes["loss"],
                  "draws": outcomes["draw"], "history": duels, "rating": None},
    }
