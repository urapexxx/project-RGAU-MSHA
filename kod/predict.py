import json

import joblib
import numpy as np
import pandas as pd

from data import FEATURES, ROOT


def load_model():
    metadata = json.loads((ROOT / "evaluation/metrics.json").read_text(encoding="utf-8"))
    model = joblib.load(ROOT / "model.joblib")
    if list(model.feature_names_in_) != FEATURES or metadata["features"] != FEATURES:
        raise ValueError("Порядок признаков модели не совпадает со схемой приложения.")
    return model, metadata


def forecast(model, parameters):
    if set(parameters) != set(FEATURES):
        raise ValueError("Для расчёта нужны все 10 входных признаков.")
    frame = pd.DataFrame([parameters], columns=FEATURES, dtype=float)
    if not np.isfinite(frame.to_numpy()).all():
        raise ValueError("Параметры должны быть конечными числами.")
    result = float(model.predict(frame)[0])
    if not np.isfinite(result) or result < 0:
        raise ValueError("Для этих параметров получен некорректный прогноз.")
    return result
