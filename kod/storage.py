from contextlib import closing
from pathlib import Path
import math
import sqlite3
import pandas as pd
from data import FEATURES

ROOT = Path(__file__).resolve().parent
DB = ROOT / 'database/wheat.db'

def create_database():
    DB.parent.mkdir(exist_ok=True)
    df = pd.read_csv(ROOT / 'data/wheat_clean.csv')
    with closing(sqlite3.connect(DB)) as conn, conn:
        conn.execute('''CREATE TABLE IF NOT EXISTS wheat_data (
            id INTEGER PRIMARY KEY, year INTEGER NOT NULL, region TEXT NOT NULL,
            crop_type TEXT NOT NULL, avg_temp_c REAL NOT NULL, precipitation_mm REAL NOT NULL,
            sunshine_hours REAL NOT NULL, humidity_pct REAL NOT NULL, soil_moisture_pct REAL NOT NULL,
            nitrogen_kg_ha REAL NOT NULL, phosphorus_kg_ha REAL NOT NULL, potassium_kg_ha REAL NOT NULL,
            soil_ph REAL NOT NULL, organic_matter_pct REAL NOT NULL, yield_t_ha REAL NOT NULL,
            is_synthetic INTEGER NOT NULL CHECK(is_synthetic IN (0,1)))''')
        conn.execute('DELETE FROM wheat_data')
        conn.executemany('INSERT INTO wheat_data VALUES (' + ','.join(['?']*16) + ')', df.itertuples(index=False,name=None))
        fields = ', '.join(f'{name} REAL NOT NULL' for name in FEATURES)
        conn.execute(f'''CREATE TABLE IF NOT EXISTS predictions (
            id INTEGER PRIMARY KEY, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            {fields}, predicted_yield REAL NOT NULL, model_name TEXT NOT NULL)''')
        for table in ['wheat_data','predictions']:
            print(table, ':', conn.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0], 'записей')
        print('Проверка базы:', conn.execute('PRAGMA integrity_check').fetchone()[0])

def save_prediction(parameters, result, model_name):
    if set(parameters) != set(FEATURES):
        raise ValueError("Ожидаются все 10 входных признаков.")
    values = [float(parameters[name]) for name in FEATURES]
    result = float(result)
    if not all(map(math.isfinite, values + [result])) or result < 0:
        raise ValueError("Прогноз и входные значения должны быть корректными числами.")
    if not isinstance(model_name, str) or not model_name.strip():
        raise ValueError("Укажите название модели.")
    columns = ", ".join(FEATURES + ["predicted_yield", "model_name"])
    markers = ", ".join("?" for _ in range(len(FEATURES) + 2))
    with closing(sqlite3.connect(DB)) as conn, conn:
        row = conn.execute(
            f"INSERT INTO predictions ({columns}) VALUES ({markers})",
            [*values, result, model_name],
        )
        return row.lastrowid


def get_predictions(include_demo=False):
    query = "SELECT * FROM predictions"
    if not include_demo:
        query += " WHERE model_name <> 'DEMO_TEST'"
    query += " ORDER BY id DESC"
    with closing(sqlite3.connect(DB)) as conn:
        return pd.read_sql_query(query, conn)


if __name__ == '__main__':
    create_database()
