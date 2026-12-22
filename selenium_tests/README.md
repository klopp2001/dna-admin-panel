# Selenium-тест для анкеты WebAnketa с парсером Excel

## Установка зависимостей

```powershell
cd selenium_tests
pip install -r requirements.txt
```

## Подготовка данных

Положите ваш `.xlsx`-файл (с листом `Answers`) в папку `selenium_tests` под именем `answers.xlsx`.
(Либо укажите путь к файлу через переменную окружения `WEBANKETA_DATA_FILE`.)

## Запуск теста

По умолчанию тест:
- берёт **первую строку** данных из `answers.xlsx` (`WEBANKETA_MAX_ROWS=1`);
- работает в безопасном режиме `DRY_RUN=1` (останавливается перед финальной кнопкой отправки, чтобы не засорять статистику живого опроса).

Обычный запуск:
```powershell
pytest -v test_webanketa_form.py
```

Запуск с отправкой анкеты и прогоном первых 3 строк в headless-режиме:
```powershell
$env:DRY_RUN="0"; $env:WEBANKETA_MAX_ROWS="3"; $env:HEADLESS="1"; pytest -v test_webanketa_form.py
```
