import math

import pytest

from studio_core import classify, parse_csv, safe_csv_cell, symbol_radius, validate_studio_state


def test_csv_bom_semicolon_decimal_missing_and_strict_oktmo():
    known = {"01601000", "01602000"}
    content = ("\ufeffОКТМО;Индекс\n01601000;1,25\n01602000;\n"
               "01601000;3\n1601000;4\n99999999;5\n").encode()
    result = parse_csv(content, known, "Индекс")
    assert result["values"] == {"01601000": 1.25, "01602000": None}
    assert result["matched"] == 2 and result["with_data"] == 1
    assert [item["row"] for item in result["issues"]] == [4, 5, 6]
    assert "ведущие нули" in result["issues"][1]["reason"]


def test_csv_rejects_executable_numbers_and_size():
    result = parse_csv(b"OKTMO,value\n12345678,=1+1\n".replace(b"OKTMO", "ОКТМО".encode()),
                       {"12345678"}, "value")
    assert result["matched"] == 0 and result["issues"][0]["reason"] == "Некорректное десятичное число"
    with pytest.raises(ValueError, match="Размер"):
        parse_csv(b"x" * (256 * 1024 + 1), {"12345678"}, "value")
    with pytest.raises(ValueError, match="больше столбцов"):
        parse_csv("ОКТМО;Индекс\n12345678;1;лишний\n".encode(), {"12345678"}, "Индекс")


def test_classification_equal_quantile_jenks_manual_and_nodata():
    data = [1, 2, 2, 3, 4, 40, None, float("nan")]
    assert classify(data, "equal", 2) == [1, 20.5, 40]
    assert classify(data, "quantile", 2)[-1] == 40
    jenks = classify(data, "jenks", 2)
    assert len(jenks) == 3 and 4 < jenks[1] < 40
    assert classify(data, "manual", 2, [0, 5, 50]) == [0, 5, 50]
    assert classify([None, float("nan")]) == []
    assert classify([7, 7, 7], "jenks", 5) == [7, 7]
    with pytest.raises(ValueError):
        classify(data, "manual", 2, [0, 5, 5])
    assert classify([-8, 2], "equal", 4, center=0) == [-8, -4, 0, 4, 8]


def test_symbol_area_and_palette_state_validation():
    small = symbol_radius(25, 100, 0, 20)
    large = symbol_radius(100, 100, 0, 20)
    assert math.isclose((large / small) ** 2, 4)
    assert symbol_radius(-1, 100) is None
    assert symbol_radius(None, 100) is None
    assert symbol_radius(1, 100, 3, 20) is None  # do not enlarge tiny circles
    assert safe_csv_cell("=HYPERLINK('x')").startswith("'")
    good = {"studio": {"version": 1, "region": "rostov", "source": "custom", "indicator": "custom",
                       "custom": {"60601000": 0.0},
                       "colors": ["#112233"]}}
    validate_studio_state(good, "rostov", {"60601000"})
    good["studio"]["custom"] = {"99999999": 1}
    with pytest.raises(ValueError):
        validate_studio_state(good, "rostov", {"60601000"})
    good["studio"]["custom"] = {"60601000": 1}
    good["studio"]["snapshot"] = {"values": {"99999999": 2}}
    with pytest.raises(ValueError):
        validate_studio_state(good, "rostov", {"60601000"})
