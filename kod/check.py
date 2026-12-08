from pathlib import Path
from tempfile import TemporaryDirectory

import pandas as pd

import storage
from predict import forecast, load_model
from data import FEATURES, ROOT


def main():
    model, metadata = load_model()
    rows = pd.read_csv(ROOT / "data/wheat_model.csv")
    parameters = rows[FEATURES].median().to_dict()
    result = forecast(model, parameters)
    assert model.feature_names_in_.tolist() == FEATURES
    assert len(rows) == metadata["train_rows"] + metadata["test_rows"]

    with TemporaryDirectory() as temp:
        storage.DB = Path(temp) / "wheat.db"
        storage.create_database()
        assert storage.get_predictions().empty
        storage.save_prediction(parameters, 5.0, "DEMO_TEST")
        row_id = storage.save_prediction(parameters, result, metadata["selected_model"])
        history = storage.get_predictions()
        assert len(storage.get_predictions(include_demo=True)) == 2
        assert len(history) == 1
        saved = history.iloc[0]
        assert saved["id"] == row_id and saved["created_at"]
        assert saved["predicted_yield"] == result
        assert saved["model_name"] == metadata["selected_model"]
        assert all(saved[name] == value for name, value in parameters.items())

    print(f"Модель → прогноз {result:.4f} т/га → SQLite. Проверка пройдена.")


if __name__ == "__main__":
    main()
