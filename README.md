# Прогнозирование урожайности пшеницы

Учебное веб-приложение оценивает урожайность пшеницы в тоннах на гектар по показателям погоды и почвы. Оно сохраняет расчёты и показывает результаты сравнения моделей.

**Группа ДЭ-17-24**

## Как запустить

Понадобится Python 3.11 или новее. Откройте терминал в корне проекта, где лежат этот README и папка `kod`. Зависимости устанавливаются из [kod/requirements.txt](kod/requirements.txt).

**Linux и macOS**

```bash
cd kod
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python storage.py
.venv/bin/python -m streamlit run app.py
```

**Windows PowerShell**

```powershell
cd kod
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe storage.py
.\.venv\Scripts\python.exe -m streamlit run app.py
```

Модель уже есть в проекте. Команда `storage.py` создаёт базу SQLite для истории расчётов. Откройте [http://localhost:8501](http://localhost:8501) и нажмите «Рассчитать прогноз». С начальными значениями получится **7,37 т/га**.

Остановить приложение можно через `Ctrl+C`. Для повторного запуска выполните последнюю команду из папки `kod`.

| Файл | Назначение |
|---|---|
| **`kod/data.py`** | Читает, проверяет и подготавливает CSV |
| **`kod/train.py`** | Обучает и сравнивает модели |
| **`kod/predict.py`** | Загружает модель и считает прогноз |
| **`kod/storage.py`** | Создаёт базу SQLite, сохраняет и читает историю |
| **`kod/app.py`** | Показывает форму, историю, графики и метрики |
| **`kod/check.py`** | Проверяет модель и сохранение расчёта во временной базе |
