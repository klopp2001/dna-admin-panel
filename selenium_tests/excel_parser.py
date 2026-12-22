from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import openpyxl


def normalize_text(text: Any) -> str:
    """Нормализует пробелы, переносы строк и числа вида '3.0' -> '3'."""
    if text is None:
        return ""
    if isinstance(text, float) and text.is_integer():
        return str(int(text))
    s = str(text).strip()
    if re.fullmatch(r"\d+\.0", s):
        s = s[:-2]
    s = re.sub(r"\s+", " ", s)
    return s


def normalize_for_match(text: str) -> str:
    """Приводит текст к нижнему регистру без лишней пунктуации на концах для надёжного сравнения."""
    s = normalize_text(text).lower()
    s = s.replace("ё", "е")
    return s.strip(" :;.,—–-")


@dataclass
class RespondentData:
    row_number: int
    nr: str
    # Простые вопросы: question_text -> answer_text
    simple: dict[str, str] = field(default_factory=dict)
    # Составные вопросы (чекбоксы или матрица): main_question -> {subquestion: answer_text}
    grouped: dict[str, dict[str, str]] = field(default_factory=dict)


def parse_answers_xlsx(
    xlsx_path: str | Path,
    sheet_name: str = "Answers",
    limit: int | None = None,
) -> list[RespondentData]:
    """Парсит лист Answers из Excel-файла в список объектов RespondentData."""
    path = Path(xlsx_path)
    if not path.exists():
        raise FileNotFoundError(f"Файл с данными не найден: {path}")

    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    if sheet_name not in wb.sheetnames:
        wb.close()
        raise ValueError(f"Лист '{sheet_name}' не найден в {path.name}. Доступны: {wb.sheetnames}")

    ws = wb[sheet_name]
    rows_iter = ws.iter_rows(values_only=True)

    try:
        raw_headers = next(rows_iter)
    except StopIteration:
        wb.close()
        return []

    # Разбираем заголовки колонок: либо простой вопрос, либо "Основной вопрос:\nПодвопрос"
    parsed_headers: list[tuple[str, str | None]] = []
    for raw_h in raw_headers:
        h_str = "" if raw_h is None else str(raw_h).strip()
        if ":\n" in h_str:
            main_q, sub_q = h_str.split(":\n", 1)
            parsed_headers.append((normalize_text(main_q), normalize_text(sub_q)))
        else:
            parsed_headers.append((normalize_text(h_str), None))

    respondents: list[RespondentData] = []
    for row_idx, row_values in enumerate(rows_iter, start=2):
        # Пропускаем полностью пустые строки
        if not row_values or all(v is None or str(v).strip() == "" for v in row_values):
            continue

        nr_val = normalize_text(row_values[0]) if len(row_values) > 0 else str(row_idx - 1)
        resp = RespondentData(row_number=row_idx, nr=nr_val)

        for col_idx, (main_q, sub_q) in enumerate(parsed_headers):
            if not main_q or main_q.lower() == "nr":
                continue
            val = normalize_text(row_values[col_idx]) if col_idx < len(row_values) else ""
            if not val:
                continue

            if sub_q is None:
                resp.simple[main_q] = val
            else:
                resp.grouped.setdefault(main_q, {})[sub_q] = val

        respondents.append(resp)
        if limit is not None and len(respondents) >= limit:
            break

    wb.close()
    return respondents
