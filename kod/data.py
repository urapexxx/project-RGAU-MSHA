from pathlib import Path
import pandas as pd

ROOT = Path(__file__).resolve().parent
FEATURES = ['avg_temp_c', 'precipitation_mm', 'sunshine_hours', 'humidity_pct',
            'soil_moisture_pct', 'nitrogen_kg_ha', 'phosphorus_kg_ha',
            'potassium_kg_ha', 'soil_ph', 'organic_matter_pct']
TARGET = 'yield_t_ha'

def prepare():
    df = pd.read_csv(ROOT / 'data/wheat_yield_v2.csv')
    print('Исходный размер:', df.shape)
    print('Пропуски:', df.isna().sum().sum())
    print('Дубликаты:', df.duplicated().sum())
    print('Типы данных:\n', df.dtypes)
    df = df.drop_duplicates().copy()
    assert df.id.is_unique, 'Повторяющиеся ID'
    for col in FEATURES + [TARGET]:
        df[col] = pd.to_numeric(df[col], errors='raise')
    assert not df.isna().any().any(), 'Есть пропуски: требуется проверка'
    assert df[['humidity_pct','soil_moisture_pct','organic_matter_pct']].apply(lambda s:s.between(0,100)).all().all()
    assert df.soil_ph.between(0,14).all()
    assert (df[['precipitation_mm','sunshine_hours','nitrogen_kg_ha','phosphorus_kg_ha','potassium_kg_ha',TARGET]] >= 0).all().all()
    print('Проверка допустимых значений пройдена.')
    print('Потенциальные выбросы (правило 1.5 IQR):')
    for col in FEATURES + [TARGET]:
        q1,q3 = df[col].quantile([.25,.75]); iqr=q3-q1
        count = (~df[col].between(q1-1.5*iqr,q3+1.5*iqr)).sum()
        print(f'{col}: {count}')
    # redkie znacheniya v diapazone ostavlyaem
    df.to_csv(ROOT / 'data/wheat_clean.csv', index=False)
    df[FEATURES + [TARGET]].to_csv(ROOT / 'data/wheat_model.csv', index=False)
    print('Итоговый размер:', df.shape)
    return df

if __name__ == '__main__':
    prepare()
