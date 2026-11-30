"""
GeoAtlas — Interactive Map Practicum Engine (Stage 2 & 3 of Educational System).

Generates and verifies real-data geographical tasks across 4 categories:
  1. search_indicator: find municipality by real passport indicator (max/min)
  2. nomenclature: identify municipality / administrative center on real boundaries
  3. interpret_map: interpret spatial distribution patterns from real data
  4. land_cover: analyze real ESA WorldCover 10m municipal structures

Every answer check returns a structured 6-part explanation grounded in actual
datasets, units, observation years, sources, and validated dictionary terms.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

BASE_DIR = Path(__file__).resolve().parent


def _load_json(rel_path: str) -> Dict[str, Any]:
    p = BASE_DIR / rel_path
    if not p.is_file():
        return {}
    return json.loads(p.read_text(encoding="utf-8"))


def _dict_titles() -> Dict[str, str]:
    data = _load_json("public/dictionary.json")
    return {t["slug"]: t["title"] for t in (data.get("terms") or []) if t.get("slug")}


def _fmt_num(v: Any, unit: str = "") -> str:
    if v is None:
        return "Нет данных"
    num = float(v)
    if abs(num - round(num)) < 1e-6:
        s = f"{int(round(num)):,}".replace(",", " ")
    else:
        s = f"{num:,.2f}".replace(",", " ").replace(".", ",")
    return f"{s} {unit}".strip()


def _build_tasks_for_region(region: str, difficulty: str = "all") -> List[Dict[str, Any]]:
    rk = "krasnodar" if region == "krasnodar" else "rostov"
    reg_title = "Краснодарский край" if rk == "krasnodar" else "Ростовская область"
    pass_data = _load_json(f"public/maps/{rk}_passports.json")
    lc_all = _load_json("public/maps/land_cover_summary.json")
    lc_reg = ((lc_all.get("regions") or {}).get(rk) or {}).get("territories") or {}
    terrs = pass_data.get("territories") or {}
    ind_meta = (pass_data.get("metadata") or {}).get("indicators") or {}
    dict_titles = _dict_titles()

    tasks: List[Dict[str, Any]] = []

    # 1. Search by indicator (max/min from real passports)
    specs = [
        ("population_avg", "2024", "max", "basic", "chislennost-naseleniya",
         f"Найдите муниципальное образование с наибольшей среднегодовой численностью населения в регионе ({reg_title}, 2024 г.)."),
        ("population_density", "2024", "max", "basic", "plotnost-naseleniya",
         f"Найдите муниципальное образование с наибольшей расчётной плотностью населения ({reg_title}, 2024 г.)."),
        ("housing_commissioned", "2024", "max", "advanced", "vvod-zhilya",
         f"Найдите муниципальное образование — лидер по вводу жилых домов ({reg_title}, 2024 г.)."),
        ("natural_growth", "2023", "max", "advanced", "estestvennyy-prirost",
         f"Найдите территорию с наилучшим показателем естественного прироста (наименьшей убылью или наибольшим приростом, {reg_title}, 2023 г.)."),
    ]
    for ind_key, yr, agg, diff, slug, prompt in specs:
        if difficulty in ("basic", "advanced") and diff != difficulty:
            continue
        candidates = []
        for ok, t in terrs.items():
            val = ((t.get("indicators") or {}).get(ind_key) or {}).get("series", {}).get(yr)
            if val is not None:
                candidates.append((ok, t["name"], float(val)))
        if not candidates:
            continue
        best_ok, best_name, best_val = max(candidates, key=lambda x: x[2]) if agg == "max" else min(candidates, key=lambda x: x[2])
        im = ind_meta.get(ind_key) or {}
        tasks.append({
            "task_id": f"{rk}:search:{ind_key}:{yr}:{agg}",
            "task_type": "search_indicator",
            "task_type_label": "Поиск по характеристике",
            "interaction": "map_click",
            "region": rk,
            "region_title": reg_title,
            "difficulty": diff,
            "prompt": prompt,
            "hint": f"Обратите внимание на крупные городские округа или пригородные агломерации ({im.get('name', ind_key)}).",
            "indicator": ind_key,
            "year": yr,
            "unit": im.get("unit", ""),
            "correct_oktmo": best_ok,
            "correct_name": best_name,
            "correct_value": best_val,
            "term_slug": slug if slug in dict_titles else "chislennost-naseleniya",
            "term_title": dict_titles.get(slug, "Численность населения"),
            "source": "БД ПМО Росстата / «Если быть точным» (CC BY 4.0)",
            "geo_context": f"В {reg_title} концентрация населения и строительства максимальна в крупнейших городских округах.",
        })

    # 2. Nomenclature (real municipal center / boundary identification)
    nom_targets = (
        [("60601000", "basic"), ("60740000", "basic"), ("60658000", "advanced")]
        if rk == "rostov"
        else [("03701000", "basic"), ("03715000", "basic"), ("03501000", "advanced")]
    )
    for ok_target, diff in nom_targets:
        if difficulty in ("basic", "advanced") and diff != difficulty:
            continue
        t_obj = terrs.get(ok_target)
        if not t_obj:
            continue
        tasks.append({
            "task_id": f"{rk}:nomenclature:{ok_target}",
            "task_type": "nomenclature",
            "task_type_label": "Картографическая номенклатура",
            "interaction": "map_click",
            "region": rk,
            "region_title": reg_title,
            "difficulty": diff,
            "prompt": f"Укажите на карте муниципальное образование: «{t_obj['name']}» ({reg_title}).",
            "hint": f"Площадь территории: {_fmt_num(t_obj.get('area_km2'), 'км²')}.",
            "indicator": "area_km2",
            "year": "2026",
            "unit": "км²",
            "correct_oktmo": ok_target,
            "correct_name": t_obj["name"],
            "correct_value": t_obj.get("area_km2"),
            "term_slug": "oktmo" if "oktmo" in dict_titles else "chislennost-naseleniya",
            "term_title": dict_titles.get("oktmo", "ОКТМО"),
            "source": "Границы МО OpenStreetMap (ODbL 1.0) / код ОКТМО",
            "geo_context": f"Территория с кодом ОКТМО {ok_target} входит в состав субъекта РФ «{reg_title}».",
        })

    # 3. Land cover (ESA WorldCover 10m real shares)
    lc_specs = [
        ("10", "Деревья", "2021", "basic", "zemnoy-pokrov",
         f"Найдите муниципальное образование с наибольшей долей класса «Деревья» (код 10) от валидного покрытия по данным ESA WorldCover 10m ({reg_title}, 2021 г., v200)."),
        ("50", "Застроенные территории", "2021", "advanced", "gorod",
         f"Найдите территорию с наибольшей долей класса «Застроенные территории» (код 50) от валидного покрытия по данным ESA WorldCover 10m ({reg_title}, 2021 г., v200)."),
    ]
    for cid, cname, yr, diff, slug, prompt in lc_specs:
        if difficulty in ("basic", "advanced") and diff != difficulty:
            continue
        lc_cands = []
        for ok, t in lc_reg.items():
            cobj = (((t.get("years") or {}).get(yr) or {}).get("classes") or {}).get(cid) or {}
            if cobj.get("share_pct") is not None:
                lc_cands.append((ok, t["name"], float(cobj["share_pct"])))
        if not lc_cands:
            continue
        best_ok, best_name, best_val = max(lc_cands, key=lambda x: x[2])
        tasks.append({
            "task_id": f"{rk}:land_cover:{cid}:{yr}",
            "task_type": "land_cover",
            "task_type_label": "Анализ земного покрова",
            "interaction": "map_click",
            "region": rk,
            "region_title": reg_title,
            "difficulty": diff,
            "prompt": prompt,
            "hint": f"Класс {cid} ({cname}) в продукте ESA WorldCover отражает физический покров поверхности.",
            "indicator": f"lc_{cid}",
            "year": yr,
            "unit": "%",
            "correct_oktmo": best_ok,
            "correct_name": best_name,
            "correct_value": best_val,
            "term_slug": slug if slug in dict_titles else "zemnoy-pokrov",
            "term_title": dict_titles.get(slug, "Земной покров"),
            "source": "ESA WorldCover 10m 2021 v200 (CC BY 4.0)",
            "geo_context": f"Физический земной покров отражает реальную структуру ландшафта и хозяйственного освоения в {reg_title}.",
        })

    # 4. Thematic map interpretation (multiple choice grounded in real statistics)
    if difficulty in ("all", "basic", "advanced"):
        if rk == "rostov":
            tasks.append({
                "task_id": "rostov:interpret:density_contrast",
                "task_type": "interpret_map",
                "task_type_label": "Интерпретация тематической карты",
                "interaction": "choice",
                "region": "rostov",
                "region_title": reg_title,
                "difficulty": "basic",
                "prompt": "Почему на карте плотности населения Ростовской области (2024 г.) городские округа имеют значения в десятки раз выше, чем восточные сельские районы (например, Заветинский и Ремонтненский)?",
                "hint": "Сравните площадь и численность населения компактного городского округа и обширного степного района.",
                "options": [
                    {"id": "a", "text": "В городских округах высокая численность населения сочетается с малой площадью территории, тогда как восточные районы имеют большую площадь и редкое аграрно-пастбищное расселение."},
                    {"id": "b", "text": "В восточных районах отсутствуют данные о площади территории, поэтому плотность автоматически занижена."},
                    {"id": "c", "text": "Плотность населения рассчитывается только для городских округов без учёта сельских жителей."},
                    {"id": "d", "text": "Восточные районы имеют наибольшую плотность застройки по данным ESA WorldCover."},
                ],
                "correct_option": "a",
                "correct_name": "Концентрация населения в городских округах",
                "correct_value": None,
                "unit": "",
                "year": "2024",
                "term_slug": "plotnost-naseleniya",
                "term_title": dict_titles.get("plotnost-naseleniya", "Плотность населения"),
                "source": "БД ПМО Росстата (2024) + равновеликая площадь Альберса",
                "geo_context": "Плотность населения равна отношению численности населения к площади территории (чел./км²).",
            })
        else:
            tasks.append({
                "task_id": "krasnodar:interpret:forest_relief",
                "task_type": "interpret_map",
                "task_type_label": "Интерпретация тематической карты",
                "interaction": "choice",
                "region": "krasnodar",
                "region_title": reg_title,
                "difficulty": "basic",
                "prompt": "Чем объясняется резкий контраст между высокой долей класса «Деревья» (ESA WorldCover 10m) на юге Краснодарского края и преобладанием класса «Сельскохозяйственные земли» на севере края?",
                "hint": "Сопоставьте предгорно-горную зону Большого Кавказа с Азово-Кубанской равниной.",
                "options": [
                    {"id": "a", "text": "Переходом от равнинных чернозёмных степей Приазовья и Кубани (интенсивное земледелие) к лесистым предгорьям и хребтам Большого Кавказа."},
                    {"id": "b", "text": "На севере края спутниковые снимки 2021 года полностью закрыты облачностью (NoData)."},
                    {"id": "c", "text": "Классификатор WorldCover относит все населённые пункты на севере к сельскохозяйственным землям."},
                    {"id": "d", "text": "Южные районы не имеют муниципальных границ в базе ОКТМО."},
                ],
                "correct_option": "a",
                "correct_name": "Высотная и зональная дифференциация ландшафтов",
                "correct_value": None,
                "unit": "",
                "year": "2021",
                "term_slug": "zemnoy-pokrov",
                "term_title": dict_titles.get("zemnoy-pokrov", "Земной покров"),
                "source": "ESA WorldCover 10m 2021 v200 (CC BY 4.0)",
                "geo_context": "Равнинная часть края распахана под агроландшафты (класс 40), а горно-черноморская — покрыта широколиственными и горными лесами (класс 10).",
            })

    return tasks


def list_practicum_tasks(region: str = "rostov", task_type: str = "all", difficulty: str = "all") -> List[Dict[str, Any]]:
    tasks = _build_tasks_for_region(region, difficulty=difficulty)
    if task_type and task_type != "all":
        tasks = [t for t in tasks if t["task_type"] == task_type]
    public_fields = (
        "task_id", "task_type", "task_type_label", "interaction", "region", "region_title",
        "difficulty", "prompt", "hint", "options", "indicator", "year", "unit",
        "term_slug", "term_title", "source",
    )
    return [{key: task[key] for key in public_fields if key in task} for task in tasks]


def evaluate_practicum_answer(task_id: str, user_answer: str) -> Optional[Dict[str, Any]]:
    parts = (task_id or "").split(":")
    rk = parts[0] if parts and parts[0] in ("rostov", "krasnodar") else "rostov"
    all_tasks = _build_tasks_for_region(rk, difficulty="all")
    task = next((t for t in all_tasks if t["task_id"] == task_id), None)
    if not task:
        return None

    ans = (user_answer or "").strip()
    pass_data = _load_json(f"public/maps/{rk}_passports.json")
    terrs = pass_data.get("territories") or {}
    lc_all = _load_json("public/maps/land_cover_summary.json")
    lc_reg = ((lc_all.get("regions") or {}).get(rk) or {}).get("territories") or {}

    if task["interaction"] == "choice":
        is_correct = ans == task["correct_option"]
        chosen_opt = next((o["text"] for o in task["options"] if o["id"] == ans), ans or "Не выбрано")
        correct_opt_text = next((o["text"] for o in task["options"] if o["id"] == task["correct_option"]), "")
        why_correct = correct_opt_text
        why_wrong = "Ваш ответ совпадает с верным объяснением." if is_correct else f"Выбранный вариант («{chosen_opt}») не подтверждается фактическими данными."
        user_obj_name = chosen_opt[:120]
        analytics_url = f"/analytics?region={rk}"
    else:
        is_correct = ans == task["correct_oktmo"]
        val_str = _fmt_num(task["correct_value"], task["unit"])
        why_correct = f"«{task['correct_name']}» (ОКТМО {task['correct_oktmo']}) имеет подтверждённое значение {val_str} ({task['year']} г.)."

        u_terr = terrs.get(ans)
        if is_correct:
            why_wrong = "Вы выбрали верную территорию."
            user_obj_name = task["correct_name"]
        elif u_terr:
            user_obj_name = u_terr["name"]
            if task["task_type"] == "search_indicator":
                u_val = ((u_terr.get("indicators") or {}).get(task["indicator"]) or {}).get("series", {}).get(task["year"])
                why_wrong = f"У выбранной территории «{u_terr['name']}» значение составляет {_fmt_num(u_val, task['unit'])} ({task['year']} г.), что уступает лидеру."
            elif task["task_type"] == "land_cover":
                cid = task["indicator"].replace("lc_", "")
                u_val = ((((lc_reg.get(ans) or {}).get("years") or {}).get(task["year"]) or {}).get("classes") or {}).get(cid, {}).get("share_pct")
                why_wrong = f"У «{u_terr['name']}» доля данного класса составляет {_fmt_num(u_val, '%')} ({task['year']} г.)."
            else:
                why_wrong = f"Выбрана другая территория — «{u_terr['name']}» (ОКТМО {ans})."
        else:
            user_obj_name = ans or "Не выбрано"
            why_wrong = "Выбранный объект не соответствует эталонному коду ОКТМО."

        analytics_url = f"/analytics?region={rk}&oktmo={task['correct_oktmo']}"

    return {
        "task_id": task["task_id"],
        "task_type": task["task_type"],
        "region": rk,
        "difficulty": task["difficulty"],
        "is_correct": is_correct,
        "target_object_id": task.get("correct_oktmo") or task.get("correct_option", ""),
        "target_object_name": task["correct_name"],
        "user_answer": user_obj_name,
        "correct_answer": task["correct_name"],
        "explanation": {
            "correct_answer": f"{task['correct_name']}" + (f" ({_fmt_num(task['correct_value'], task['unit'])}, {task['year']} г.)" if task.get("correct_value") is not None else ""),
            "why_correct": why_correct,
            "why_user_wrong": why_wrong,
            "geo_context": task["geo_context"],
            "term_slug": task["term_slug"],
            "term_title": task["term_title"],
            "term_url": f"/dictionary/{task['term_slug']}",
            "source": task["source"],
            "analytics_url": analytics_url,
        },
    }
