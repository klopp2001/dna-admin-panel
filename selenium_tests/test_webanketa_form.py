import os
import socket
import time
from pathlib import Path

import pytest
from selenium import webdriver
from selenium.common.exceptions import StaleElementReferenceException, WebDriverException
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webelement import WebElement
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import Select, WebDriverWait

from excel_parser import RespondentData, normalize_for_match, parse_answers_xlsx

FORM_URL = "https://webanketa.com/forms/6rr34chk70qkgshqc8v66sk5/"
DEFAULT_DATA_FILE = Path(__file__).parent / "answers.xlsx"

# Соответствие сокращённых формулировок из Excel полным вариантам на сайте
VALUE_ALIASES: dict[str, str | tuple[str, ...]] = {
    "нет опыта": "нет, ни у меня, ни у моих близких такого опыта нет",
    "опыт у близких": "да, такой опыт есть у моих близких",
    "личный опыт": "да, у меня есть такой опыт",
    "личный и опыт близких": "да, такой опыт есть и у меня, и у моих близких",
    "полностью доверяю или совершенно уверен(а)": (
        "полностью уверен(а)",
        "совершенно уверен(а)",
        "полностью доверяю",
    ),
}


def load_test_cases() -> list[RespondentData]:
    data_path = Path(os.getenv("WEBANKETA_DATA_FILE", DEFAULT_DATA_FILE))
    if not data_path.exists():
        return []
    # По умолчанию берём 1-ю строку данных, чтобы тест не отправлял сотни анкет за раз.
    # WEBANKETA_START_ROW=16 задаёт номер записи (1-based), с которой начать;
    # WEBANKETA_MAX_ROWS=100 задаёт количество записей (0 — все оставшиеся).
    start_row = max(1, int(os.getenv("WEBANKETA_START_ROW", "1")))
    max_rows_env = int(os.getenv("WEBANKETA_MAX_ROWS", "1"))
    all_rows = parse_answers_xlsx(data_path)
    sliced = all_rows[start_row - 1 :]
    if max_rows_env > 0:
        sliced = sliced[:max_rows_env]
    return sliced


@pytest.fixture
def driver():
    options = Options()
    if os.getenv("HEADLESS", "0") == "1":
        options.add_argument("--headless=new")
    options.add_argument("--window-size=1280,900")
    try:
        ipv4 = socket.gethostbyname("webanketa.com")
        options.add_argument(f"--host-resolver-rules=MAP webanketa.com {ipv4}")
    except OSError:
        pass

    drv = webdriver.Chrome(options=options)
    drv.implicitly_wait(0)
    yield drv
    drv.quit()


def _single_match_score(opt_norm: str, tgt_norm: str) -> int:
    if not opt_norm or not tgt_norm:
        return 0
    if opt_norm == tgt_norm:
        return 4
    # Случай шкалы вида "1 - Полностью НЕ соблюдается" vs "1"
    if opt_norm.startswith(tgt_norm + " ") or tgt_norm.startswith(opt_norm + " "):
        return 3
    if opt_norm.startswith(tgt_norm) or tgt_norm.startswith(opt_norm):
        return 2
    if tgt_norm in opt_norm or opt_norm in tgt_norm:
        return 1
    return 0


def match_score(option_text: str, target_value: str) -> int:
    """Оценивает совпадение варианта ответа из HTML с ответом из Excel (чем выше, тем точнее)."""
    opt_norm = normalize_for_match(option_text)
    tgt_norm = normalize_for_match(target_value)
    aliases = VALUE_ALIASES.get(tgt_norm, tgt_norm)
    if isinstance(aliases, tuple):
        return max(_single_match_score(opt_norm, a) for a in aliases)
    return _single_match_score(opt_norm, aliases)


def is_value_match(option_text: str, target_value: str) -> bool:
    return match_score(option_text, target_value) > 0


def find_matching_question(
    block_text: str, resp: RespondentData
) -> tuple[str | None, str | dict[str, str] | None]:
    """Ищет вопрос из Excel, соответствующий тексту блока .el на странице."""
    block_norm = normalize_for_match(block_text)

    # Сначала ищем среди составных вопросов (матрицы и мультивыбор)
    best_group_key = None
    for q_key in resp.grouped:
        q_norm = normalize_for_match(q_key)
        if q_norm and (q_norm in block_norm or block_norm.startswith(q_norm[:40])):
            if best_group_key is None or len(q_norm) > len(normalize_for_match(best_group_key)):
                best_group_key = q_key
    if best_group_key is not None:
        return "grouped", resp.grouped[best_group_key]

    # Затем среди простых вопросов
    best_simple_key = None
    for q_key in resp.simple:
        q_norm = normalize_for_match(q_key)
        if q_norm and (q_norm in block_norm or block_norm.startswith(q_norm[:40])):
            if best_simple_key is None or len(q_norm) > len(normalize_for_match(best_simple_key)):
                best_simple_key = q_key
    if best_simple_key is not None:
        return "simple", resp.simple[best_simple_key]

    return None, None


def get_label_for_input(block: WebElement, inp: WebElement) -> str:
    """Пытается получить текст подписи (<label> или соседней ячейки) для input."""
    inp_id = inp.get_attribute("id")
    if inp_id:
        labels = block.find_elements(By.CSS_SELECTOR, f"label[for='{inp_id}']")
        if labels:
            return labels[0].text.strip()
    parent_text = inp.find_element(By.XPATH, "./..").text.strip()
    if parent_text:
        return parent_text
    return inp.get_attribute("value") or ""


def fill_matrix_table(driver: webdriver.Chrome, table: WebElement, answers: dict[str, str]) -> None:
    """Заполняет матричный вопрос (таблицу с подвопросами в строках)."""
    rows = table.find_elements(By.TAG_NAME, "tr")
    if not rows:
        return

    # Заголовки столбцов из первой строки таблицы
    header_cells = rows[0].find_elements(By.CSS_SELECTOR, "th, td")
    col_headers = [c.text.strip() for c in header_cells]

    for row in rows[1:]:
        cells = row.find_elements(By.CSS_SELECTOR, "th, td")
        if not cells:
            continue
        row_label = cells[0].text.strip()
        if not row_label:
            continue

        # Ищем ответ для этого подвопроса
        target_val = None
        for sub_q, val in answers.items():
            if is_value_match(row_label, sub_q):
                target_val = val
                break
        if not target_val:
            continue

        # Ищем ячейку с наилучшим совпадением под target_val (по заголовку столбца или value input)
        best_inp = None
        best_score = 0
        fallback_inp = None
        last_inp = None
        for idx, cell in enumerate(cells[1:], start=1):
            inputs = [
                i for i in cell.find_elements(By.CSS_SELECTOR, "input[type='radio'], input[type='checkbox']")
                if i.is_displayed() and i.is_enabled()
            ]
            if not inputs:
                continue
            col_name = col_headers[idx] if idx < len(col_headers) else ""
            inp = inputs[0]
            last_inp = inp
            col_norm = normalize_for_match(col_name)
            if "не пользуюсь" in col_norm or "затрудняюсь" in col_norm:
                fallback_inp = inp
            score = max(
                match_score(col_name, target_val),
                match_score(inp.get_attribute("value") or "", target_val),
            )
            if score > best_score:
                best_score = score
                best_inp = inp

        chosen = best_inp if best_score > 0 else (fallback_inp or last_inp)
        if chosen is not None and not chosen.is_selected():
            driver.execute_script("arguments[0].click();", chosen)


OTHER_DIRECTION_EXAMPLES = [
    "лечебное дело",
    "педагогика",
    "туризм и сервис",
    "гос и мун управление",
    "стоматология",
    "информационная безопасность",
    "журналистика",
    "дизайн среды",
    "архитектура",
    "фармация",
    "международные отношения",
    "физкультура и спорт",
    "таможенное дело",
    "бизнес-информатика",
    "экология и природопользование",
    "гостиничное дело",
    "ветеринария",
    "востоковедение",
    "прикладная информатика",
    "политология",
]


def pick_realistic_other_text(block_text: str, raw_val: str, row_number: int) -> str:
    """Возвращает осмысленный текст для поля «Другое» вместо заглушек."""
    norm = normalize_for_match(raw_val)
    if norm and "друг" not in norm and "прочие направления" not in norm and "свой" not in norm:
        return raw_val
    b_norm = normalize_for_match(block_text)
    if "направление подготовки" in b_norm or "области относится" in b_norm:
        return OTHER_DIRECTION_EXAMPLES[row_number % len(OTHER_DIRECTION_EXAMPLES)]
    if "действия предпринимались" in b_norm:
        opts = ["Обращение в прокуратуру", "Досудебная претензия", "Консультация у нотариуса"]
        return opts[row_number % len(opts)]
    if "ассоциируется правосудие" in b_norm:
        opts = ["Охрана правопорядка", "Установление истины по закону"]
        return opts[row_number % len(opts)]
    if "реальная практика работы" in b_norm:
        opts = ["Высокая нагрузка на судей", "Длительные сроки рассмотрения дел"]
        return opts[row_number % len(opts)]
    return "Индивидуальная ситуация"


def fill_visible_questions_from_data(driver: webdriver.Chrome, resp: RespondentData) -> None:
    """Заполняет все видимые вопросы на текущей странице анкеты данными из Excel."""
    blocks = driver.find_elements(By.CSS_SELECTOR, "#designer .el")

    for block in blocks:
        if not block.is_displayed():
            continue

        block_text = block.text.strip()
        if not block_text:
            continue

        q_type, answer_data = find_matching_question(block_text, resp)
        if q_type is None or answer_data is None:
            # Если в Excel ячейка пустая для вопроса с вариантом «Нет» (например, «Есть ли конкретное судебное дело...»), выбираем «Нет»
            radios = [
                r for r in block.find_elements(By.CSS_SELECTOR, "input[type='radio']")
                if r.is_displayed() and r.is_enabled()
            ]
            if radios and not any(r.is_selected() for r in radios):
                no_radio = next(
                    (r for r in radios if normalize_for_match(get_label_for_input(block, r)) == "нет"),
                    None,
                )
                if no_radio is not None:
                    driver.execute_script("arguments[0].click();", no_radio)
                elif "*" in block_text:
                    driver.execute_script("arguments[0].click();", radios[0])
            continue

        # 1. Матрица (таблица внутри .el)
        tables = [t for t in block.find_elements(By.TAG_NAME, "table") if t.is_displayed()]
        if tables and q_type == "grouped" and isinstance(answer_data, dict):
            fill_matrix_table(driver, tables[0], answer_data)
            continue

        # 2. Выпадающие списки <select>
        selects = [s for s in block.find_elements(By.TAG_NAME, "select") if s.is_displayed()]
        if selects and q_type == "simple" and isinstance(answer_data, str):
            sel = Select(selects[0])
            best_opt = max(sel.options, key=lambda o: match_score(o.text, answer_data), default=None)
            if best_opt and match_score(best_opt.text, answer_data) > 0:
                sel.select_by_visible_text(best_opt.text)
            continue

        # 2.5. Звёздный рейтинг (div.stars_list a)
        stars = block.find_elements(By.CSS_SELECTOR, "div.stars_list a")
        if stars and q_type == "simple" and isinstance(answer_data, str) and answer_data.isdigit():
            idx = int(answer_data) - 1
            if 0 <= idx < len(stars):
                driver.execute_script(
                    "var a = arguments[0];"
                    "if (window.starMouseDown) starMouseDown(a);"
                    "if (window.starClick) starClick(a);"
                    "var r = a.querySelector(\"input[type='radio']\");"
                    "if (r) { r.checked = true; r.dispatchEvent(new Event('change', {bubbles: true})); }",
                    stars[idx],
                )
            continue

        # 3. Радиокнопки (одиночный выбор)
        radios = [
            r for r in block.find_elements(By.CSS_SELECTOR, "input[type='radio']")
            if r.is_displayed() and r.is_enabled()
        ]
        if radios and q_type == "simple" and isinstance(answer_data, str):
            best_radio = max(
                radios,
                key=lambda r: match_score(get_label_for_input(block, r), answer_data),
                default=None,
            )
            best_score = match_score(get_label_for_input(block, best_radio), answer_data) if best_radio else 0
            if best_radio and best_score > 0:
                if not best_radio.is_selected():
                    driver.execute_script("arguments[0].click();", best_radio)
                continue
            # Если точного варианта нет (например, «Прочие направления подготовки» -> «Другое»),
            # выбираем радиокнопку «Другое» и заполняем текстовое поле реальным значением.
            other_radio = next(
                (r for r in radios if "друг" in normalize_for_match(get_label_for_input(block, r))),
                None,
            )
            if other_radio is not None and not other_radio.is_selected():
                driver.execute_script("arguments[0].click();", other_radio)

        # 4. Чекбоксы (множественный выбор)
        checkboxes = [
            c for c in block.find_elements(By.CSS_SELECTOR, "input[type='checkbox']")
            if c.is_displayed() and c.is_enabled()
        ]
        if checkboxes and q_type == "grouped" and isinstance(answer_data, dict):
            for cb in checkboxes:
                label = get_label_for_input(block, cb)
                should_select = any(is_value_match(label, sub_q) for sub_q in answer_data)
                if should_select and not cb.is_selected():
                    driver.execute_script("arguments[0].click();", cb)

        # 5. Текстовые поля и textarea (для открытых вопросов и полей "Другое")
        text_fields = [
            el for el in block.find_elements(
                By.CSS_SELECTOR,
                "input[type='text'], input[type='number'], input:not([type]), textarea",
            )
            if el.is_displayed() and el.is_enabled()
        ]
        for field in text_fields:
            if field.get_attribute("value"):
                continue
            if q_type == "simple" and isinstance(answer_data, str):
                field.send_keys(pick_realistic_other_text(block_text, answer_data, resp.row_number))
            elif q_type == "grouped" and isinstance(answer_data, dict):
                # Если выбран вариант "Другое (впишите)" / "Свой вариант", дописываем осмысленный текст
                other_vals = [v for k, v in answer_data.items() if "друг" in k.lower() or "свой" in k.lower()]
                if other_vals:
                    field.send_keys(pick_realistic_other_text(block_text, other_vals[0], resp.row_number))


TEST_CASES = load_test_cases()


@pytest.mark.parametrize("resp", TEST_CASES, ids=[f"row_{r.row_number}_nr_{r.nr}" for r in TEST_CASES])
def test_webanketa_from_excel(driver: webdriver.Chrome, resp: RespondentData):
    if not TEST_CASES:
        pytest.skip(f"Не найден файл с данными: {DEFAULT_DATA_FILE}")

    wait = WebDriverWait(driver, 15, ignored_exceptions=(StaleElementReferenceException,))
    for attempt in range(3):
        try:
            driver.get(FORM_URL)
            break
        except WebDriverException:
            if attempt == 2:
                raise
            time.sleep(2)

    assert "правосудии" in driver.title.lower()
    form = wait.until(EC.presence_of_element_located((By.ID, "designer")))
    assert form.is_displayed()

    dry_run = os.getenv("DRY_RUN", "1") == "1"
    max_pages = 30

    for step in range(1, max_pages + 1):
        forms = driver.find_elements(By.ID, "designer")
        if not forms:
            break

        page_inputs = driver.find_elements(By.CSS_SELECTOR, "input[name='form_page']")
        current_page = page_inputs[0].get_attribute("value") if page_inputs else str(step)

        fill_visible_questions_from_data(driver, resp)

        submit_btn = wait.until(
            EC.element_to_be_clickable((By.CSS_SELECTOR, "#designer div.button_holder input[type='submit']"))
        )
        btn_text = (submit_btn.get_attribute("value") or "").strip()

        # В режиме DRY_RUN=1 не нажимаем финальную кнопку отправки, чтобы не портить статистику живого опроса
        if dry_run and btn_text.lower() in {"отправить", "завершить", "готово"}:
            break

        submit_btn.click()

        def page_changed_or_error(drv):
            try:
                attn = drv.find_elements(By.CSS_SELECTOR, "#designer div.message.attention")
                if attn and attn[0].is_displayed():
                    return "validation_error"
                if not drv.find_elements(By.ID, "designer"):
                    return "completed"
                new_page_inputs = drv.find_elements(By.CSS_SELECTOR, "input[name='form_page']")
                if new_page_inputs and new_page_inputs[0].get_attribute("value") != current_page:
                    return "next_page"
                return False
            except (StaleElementReferenceException, WebDriverException):
                return False

        result = wait.until(page_changed_or_error)
        if result == "validation_error":
            err_blocks = [
                el.text.splitlines()[0]
                for el in driver.find_elements(By.CSS_SELECTOR, "#designer .el")
                if el.is_displayed() and el.find_elements(By.CSS_SELECTOR, ".component_error")
            ]
            pytest.fail(
                f"Ошибка валидации на странице form_page={current_page} (строка Excel #{resp.row_number}): {err_blocks}"
            )

        if result == "completed":
            break
    else:
        pytest.fail(f"Анкета не завершилась за {max_pages} шагов")
