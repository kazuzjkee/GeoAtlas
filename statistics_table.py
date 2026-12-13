"""Bounded CSV and XLSX import. No workbook code or external references run."""
import csv
import io
import re
import zipfile

from defusedxml import ElementTree as xml
from openpyxl import Workbook
from openpyxl.utils import column_index_from_string

MAX_BYTES = 5 * 1024**2
MAX_XLSX_UNPACKED = 24 * 1024**2
MAX_XLSX_PART_BYTES = 512000
MAX_ROWS = 50000
MAX_COLS = 64
MAX_CELLS = 400000
MAX_OBS = 100000


class _BoundedZipStream:
    """Counts actual decompressed bytes across XLSX parts to block spoofed ZIP headers."""

    def __init__(self, stream, budget: list[int]):
        self._stream = stream
        self._budget = budget

    def read(self, size: int = -1) -> bytes:
        data = self._stream.read(size)
        if data:
            self._budget[0] += len(data)
            if self._budget[0] > MAX_XLSX_UNPACKED:
                raise ValueError("Превышен лимит распаковки XLSX (24 МиБ, 256 частей)")
        return data

    def close(self) -> None:
        self._stream.close()


def check(ok, message):
    if not ok:
        raise ValueError(message)


def xlsx(content, sheet, info):
    with zipfile.ZipFile(io.BytesIO(content)) as z:
        names = z.namelist()
        check(len(names) <= 256 and len(set(names)) == len(names)
              and sum(max(0, i.file_size) for i in z.infolist()) <= MAX_XLSX_UNPACKED,
              "Превышен лимит распаковки XLSX (24 МиБ, 256 частей)")
        check(not any(n.lower().endswith((".bin", ".exe"))
                      or any(tok in n.lower() for tok in ("macro", "activex", "externallink"))
                      for n in names),
              "Макросы и вложения запрещены")
        budget = [0]

        def read_bounded(name: str, limit: int, err: str) -> bytes:
            with z.open(name) as raw_stream:
                bounded = _BoundedZipStream(raw_stream, budget)
                data = bounded.read(limit + 1)
            check(len(data) <= limit, err)
            return data

        check(b"macroenabled" not in read_bounded("[Content_Types].xml", MAX_XLSX_PART_BYTES, "Слишком сложная структура книги").lower(),
              "Макросы и вложения запрещены")

        def small(name):
            check(0 <= z.getinfo(name).file_size <= MAX_XLSX_PART_BYTES, "Слишком сложная структура книги")
            return xml.fromstring(read_bounded(name, MAX_XLSX_PART_BYTES, "Слишком сложная структура книги"))
        rel = {r.get("Id"): r.get("Target") for r in small("xl/_rels/workbook.xml.rels")
               if r.get("Type", "").endswith("/worksheet") and not r.get("TargetMode")}
        sheets = {s.get("name"): rel.get(next((v for k, v in s.items() if k.endswith("}id")), ""))
                  for s in small("xl/workbook.xml").findall(".//{*}sheet")}
        info["sheets"] = list(sheets)
        if sheet == "" and len(sheets) > 1 and info.get("list_sheets"):
            return
        sheet = sheet or next(iter(sheets))
        path = (sheets.get(sheet) or "").lstrip("/")
        check(re.fullmatch(r"(?:xl/)?worksheets/[A-Za-z0-9_-]+\.xml", path), "Выберите лист с таблицей")
        info["sheet"] = sheet

        def records(name, tag):
            with z.open(name) as raw_stream:
                stream = _BoundedZipStream(raw_stream, budget)
                root = None
                for event, elem in xml.iterparse(stream, events=("start", "end")):
                    if root is None:
                        root = elem
                    if event == "end" and elem.tag.split("}")[-1] == tag:
                        yield elem
                        elem.clear()
                        root.clear()
        def string(cell):
            return "".join(t.text or "" for t in cell.iterfind(".//{*}t"))
        strings = []
        if "xl/sharedStrings.xml" in names:
            for cell in records("xl/sharedStrings.xml", "si"):
                check(len(strings) < MAX_CELLS, "Слишком много строк XLSX")
                strings.append(string(cell))
        previous = 0
        for row in records(path if path.startswith("xl/") else "xl/" + path, "row"):
            number = int(row.get("r", previous + 1))
            check(previous < number <= MAX_ROWS + 10, "Недопустимый номер строки XLSX")
            for _ in range(previous + 1, number):
                yield []
            previous = number
            values = []
            for cell in row.findall("{*}c"):
                pos = column_index_from_string(re.match("[A-Z]+", cell.get("r", ""))[0])
                check(len(values) < pos <= MAX_COLS, "Неверная позиция или более 64 столбцов")
                if cell.find("{*}f") is not None:
                    suffix = " без сохранённого результата" if not cell.findtext("{*}v") else ""
                    raise ValueError(f"Строка {number} содержит формулу{suffix}. Вставьте результаты как значения.")
                kind = cell.get("t", "n")
                value = cell.findtext("{*}v") or ""
                if kind == "s":
                    check(value.isdigit(), "Ошибка индекса строки XLSX")
                    value = strings[int(value)]
                elif kind == "inlineStr":
                    value = string(cell)
                elif kind not in ("str", "n"):
                    raise ValueError(f"Строка {number} содержит ошибку или неподдерживаемый тип ячейки")
                values.extend([""] * (pos - len(values) - 1))
                values.append(value)
            yield values


def parse(content, filename, options, *, inspect=False):
    check(0 < len(content) <= MAX_BYTES, "Допустим непустой файл до 5 МиБ")
    header = options.header
    info = {"header": header, "list_sheets": inspect}
    if filename.lower().endswith(".csv"):
        check(b"\0" not in content and not content.startswith((b"MZ", b"PK\x03\x04")), "Ожидается текст CSV")
        enc = options.encoding
        if not enc:
            try:
                content.decode("utf-8-sig")
                enc = "utf-8-sig"
            except UnicodeDecodeError:
                enc = "cp1251"
        text = content.decode(enc)
        lines = text.splitlines()
        check(len(lines) >= header, "Недостаточно строк для заголовка")
        sample = lines[header - 1]
        sep = options.separator or csv.Sniffer().sniff(sample, delimiters=",;\t").delimiter
        info.update(encoding=enc, separator=sep, bom=content.startswith(b"\xef\xbb\xbf"))
        reader = csv.reader(io.StringIO(text, newline=""), delimiter=sep, strict=True)
    else:
        check(filename.lower().endswith(".xlsx") and content.startswith(b"PK\x03\x04"), "Допустимы только CSV и XLSX")
        reader = xlsx(content, options.sheet, info)
    rows, columns, volume = [], [], 0
    for number, row in enumerate(reader, 1):
        if number < header:
            continue
        row = [v.strip() for v in row]
        if number == header:
            columns = row
            check(1 < len(row) <= MAX_COLS and all(row) and len(set(row)) == len(row),
                  "Нужны уникальные непустые заголовки (2–64). Проверьте разделитель и строку заголовков.")
            check(all(len(v) <= 120 for v in row), "Слишком длинные заголовки")
            check(not any(re.search(r"фио|фамилия|телефон|e-?mail|снилс|паспорт|студент|преподаватель", v, re.I)
                          for v in row), "Не загружайте персональные данные")
        elif any(row):
            check(len(row) <= len(columns), f"Строка {number} длиннее заголовка")
            volume += sum(map(len, row))
            check(len(rows) < MAX_ROWS and (len(rows)+1)*len(columns) <= MAX_CELLS
                  and volume <= 10000000 and all(len(v) <= 512 for v in row), "Превышены лимиты таблицы")
            rows.append((number, dict(zip(columns, row + [""] * (len(columns)-len(row))))))
    if info.pop("list_sheets") and len(info.get("sheets", [])) > 1 and not options.sheet:
        return info, []
    check(rows, "Нет строк данных")
    return {**info, "columns": columns, "rows": len(rows), "sample": [row for _, row in rows[:8]]}, rows


def template(wide, excel):
    rows = ([["oktmo", "name", "year", "example_a", "example_b"], ["00000001", "Синтетический пример", 2024, 0, None]]
            if wide else [["oktmo", "year", "indicator", "value"], ["00000001", 2024, "synthetic_example", 0],
                          ["00000001", 2025, "synthetic_example", None]])
    if excel:
        book = Workbook()
        book.active.title = "Синтетический пример"
        for row in rows:
            book.active.append(row)
        output = io.BytesIO()
        book.save(output)
        return output.getvalue()
    output = io.StringIO()
    csv.writer(output, delimiter=";").writerows(rows)
    return output.getvalue().encode("utf-8-sig")
