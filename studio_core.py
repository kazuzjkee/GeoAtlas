"""Small, pure validation and cartographic calculations for Map Studio."""

from __future__ import annotations

import csv
import io
import math
import re
from typing import Any, Iterable

from timeline_core import breaks as timeline_breaks, finite

MAX_CSV_BYTES = 256 * 1024
MAX_ROWS = 200
OKTMO = re.compile(r"\d{8}\Z")
HEX = re.compile(r"#[0-9a-fA-F]{6}\Z")
PALETTES = {
    "blue": ["#eff6ff", "#bfdbfe", "#60a5fa", "#2563eb", "#1e3a8a"],
    "green": ["#f0fdf4", "#bbf7d0", "#4ade80", "#16a34a", "#14532d"],
    "orange": ["#fff7ed", "#fed7aa", "#fb923c", "#ea580c", "#9a3412"],
    "diverging": ["#b2182b", "#ef8a62", "#f7f7f7", "#67a9cf", "#2166ac"],
}


def parse_csv(content: bytes, known_oktmo: set[str], column: str) -> dict[str, Any]:
    """Read a user table without name matching or numeric coercion of identifiers."""
    if not content or len(content) > MAX_CSV_BYTES:
        raise ValueError("Размер CSV должен быть от 1 до 262144 байт")
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError("CSV должен быть в UTF-8") from exc
    if "\x00" in text:
        raise ValueError("CSV содержит недопустимые символы")
    header_line = text.splitlines()[0] if text.splitlines() else ""
    delimiter = ";" if header_line.count(";") > header_line.count(",") else ","
    reader = csv.DictReader(io.StringIO(text, newline=""), delimiter=delimiter)
    fields = reader.fieldnames or []
    if len(fields) != len(set(fields)) or not fields or "ОКТМО" not in fields or column not in fields:
        raise ValueError("Нужны уникальные столбцы ОКТМО и выбранного показателя")
    values: dict[str, float | None] = {}
    preview: list[dict[str, Any]] = []
    issues: list[dict[str, Any]] = []
    for number, row in enumerate(reader, 2):
        if number > MAX_ROWS + 1:
            raise ValueError("CSV содержит слишком много строк")
        if None in row:
            raise ValueError(f"Строка {number} содержит больше столбцов, чем заголовок")
        code = (row.get("ОКТМО") or "").strip()
        raw = (row.get(column) or "").strip()
        problem = None
        value = None
        if not OKTMO.fullmatch(code):
            problem = "ОКТМО должен содержать ровно 8 цифр; проверьте ведущие нули"
        elif code not in known_oktmo:
            problem = "Неизвестный ОКТМО выбранного региона"
        elif code in values:
            problem = "Дубликат ОКТМО"
        elif raw:
            normalized = raw.replace(" ", "").replace(",", ".")
            if not re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)", normalized):
                problem = "Некорректное десятичное число"
            else:
                value = finite(float(normalized))
                if value is None:
                    problem = "Число вне допустимого диапазона"
        if problem:
            issues.append({"row": number, "oktmo": code, "reason": problem})
        else:
            values[code] = value
        if len(preview) < 12:
            preview.append({"row": number, "oktmo": code, "raw": raw,
                            "value": value, "status": problem or ("Пропуск" if value is None else "OK")})
    return {"columns": fields, "delimiter": delimiter, "values": values,
            "matched": len(values), "with_data": sum(v is not None for v in values.values()),
            "issues": issues, "preview": preview}


def classify(values: Iterable[object], method: str = "equal", bins: int = 5,
             manual: list[float] | None = None, center: float | None = None) -> list[float]:
    numbers = sorted(v for raw in values if (v := finite(raw)) is not None)
    if not 2 <= bins <= 9:
        raise ValueError("Число классов должно быть от 2 до 9")
    if not numbers:
        return []
    if method == "manual":
        if not manual or len(manual) != bins + 1 or any(finite(x) is None for x in manual):
            raise ValueError("Укажите все числовые границы классов")
        if any(a >= b for a, b in zip(manual, manual[1:])) or manual[0] > numbers[0] or manual[-1] < numbers[-1]:
            raise ValueError("Границы должны строго возрастать и охватывать значения")
        return list(manual)
    if method in {"equal", "quantile"}:
        if center is not None:
            extent = max(abs(numbers[0] - center), abs(numbers[-1] - center))
            return [center - extent + 2 * extent * i / bins for i in range(bins + 1)]
        return timeline_breaks(numbers, method, bins)
    if method != "jenks":
        raise ValueError("Неизвестный метод классификации")
    unique = sorted(set(numbers))
    if len(unique) == 1:
        return [unique[0], unique[0]]
    k = min(bins, len(unique))
    # Exact dynamic programming on sorted observations; <= 99 municipal values.
    n = len(numbers)
    sums = [0.0]
    squares = [0.0]
    for x in numbers:
        sums.append(sums[-1] + x)
        squares.append(squares[-1] + x * x)
    def variance(lo: int, hi: int) -> float:
        count = hi - lo
        total = sums[hi] - sums[lo]
        return max(0.0, squares[hi] - squares[lo] - total * total / count)
    costs = [[math.inf] * (n + 1) for _ in range(k + 1)]
    cuts = [[0] * (n + 1) for _ in range(k + 1)]
    costs[0][0] = 0.0
    for classes in range(1, k + 1):
        for end in range(classes, n + 1):
            for start in range(classes - 1, end):
                score = costs[classes - 1][start] + variance(start, end)
                if score < costs[classes][end]:
                    costs[classes][end] = score
                    cuts[classes][end] = start
    boundaries = [numbers[-1]]
    end = n
    for classes in range(k, 1, -1):
        start = cuts[classes][end]
        boundaries.append((numbers[start - 1] + numbers[start]) / 2)
        end = start
    return [numbers[0], *reversed(boundaries[1:]), numbers[-1]]


def symbol_radius(value: object, maximum: float, min_px: float = 3, max_px: float = 30) -> float | None:
    number = finite(value)
    if number is None or number < 0 or maximum <= 0 or not 0 <= min_px < max_px <= 80:
        return None
    radius = max_px * math.sqrt(number / maximum) if number else 0.0
    return radius if radius >= min_px else None


def safe_csv_cell(value: object) -> str:
    text = "" if value is None else str(value)
    return "'" + text if text.lstrip().startswith(("=", "+", "-", "@", "\t", "\r")) else text


def validate_studio_state(state: dict[str, Any], region: str, known_oktmo: set[str]) -> None:
    studio = state.get("studio")
    if studio is None:
        return
    if not isinstance(studio, dict) or studio.get("version") != 1 or studio.get("region") != region:
        raise ValueError("Некорректное состояние конструктора карт")
    if studio.get("source") not in {"history", "terrain", "landcover", "custom"} or not isinstance(studio.get("indicator"), str):
        raise ValueError("Некорректный источник или показатель карты")
    custom = studio.get("custom") or {}
    if not isinstance(custom, dict) or len(custom) > 100:
        raise ValueError("Слишком большой пользовательский набор")
    if any(not isinstance(code, str) or code not in known_oktmo or
           (value is not None and finite(value) is None) for code, value in custom.items()):
        raise ValueError("Некорректные значения или ОКТМО пользовательского набора")
    snapshot = studio.get("snapshot") or {}
    if not isinstance(snapshot, dict):
        raise ValueError("Некорректный снимок карты")
    values = snapshot.get("values") or {}
    if not isinstance(values, dict) or len(values) > 100 or any(
        not isinstance(code, str) or code not in known_oktmo or
        (value is not None and finite(value) is None) for code, value in values.items()
    ):
        raise ValueError("Некорректные значения снимка карты")
    colors = studio.get("colors") or []
    if not isinstance(colors, list) or len(colors) > 9 or any(not isinstance(c, str) or not HEX.fullmatch(c) for c in colors):
        raise ValueError("Некорректная цветовая палитра")
