import json

import joblib
import matplotlib
import numpy as np
import pandas as pd
import sklearn
from sklearn.base import clone
from sklearn.ensemble import RandomForestRegressor
from sklearn.linear_model import LinearRegression
from sklearn.metrics import mean_absolute_error, r2_score, root_mean_squared_error
from sklearn.model_selection import KFold, train_test_split
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from data import FEATURES, ROOT, TARGET

matplotlib.use("Agg")
from matplotlib import pyplot as plt

SEED = 42
RESULTS = ROOT / "evaluation"
MODELS = {
    "LinearRegression": make_pipeline(StandardScaler(), LinearRegression()),
    "RandomForestRegressor": RandomForestRegressor(
        n_estimators=300, min_samples_leaf=2, random_state=SEED, n_jobs=-1
    ),
}


def scores(truth, predictions):
    return {
        "MAE": float(mean_absolute_error(truth, predictions)),
        "RMSE": float(root_mean_squared_error(truth, predictions)),
        "R2": float(r2_score(truth, predictions)),
    }


def save_plots(test, yearly):
    fig, axes = plt.subplots(1, 2, figsize=(10.5, 4.7), layout="constrained")
    low = test[[TARGET, *MODELS]].min().min() - 0.2
    high = test[[TARGET, *MODELS]].max().max() + 0.2
    for ax, (name, color) in zip(axes, zip(MODELS, ["#18735b", "#2d63a5"])):
        ax.plot([low, high], [low, high], "--", color="#586774", lw=1.2)
        ax.scatter(test[TARGET], test[name], color=color, alpha=0.75, s=24)
        ax.set(xlim=(low, high), ylim=(low, high), title=name,
               xlabel="Урожайность в CSV, т/га", ylabel="Предсказание, т/га")
        ax.set_aspect("equal")
        ax.grid(alpha=0.2)
    fig.suptitle(f"Прогноз на отложенной выборке · {len(test)} синтетических наблюдений")
    fig.savefig(RESULTS / "actual_vs_predicted.png", dpi=170)
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(9, 4.0), layout="constrained")
    for (name, group), color in zip(yearly.groupby("model", sort=False), ["#18735b", "#2d63a5"]):
        ax.plot(group["test_year"], group["MAE"], marker="o", color=color, label=name)
    ax.set(title="Проверка по годам · обучение только на более ранних годах",
           xlabel="Год проверки", ylabel="MAE, т/га", xticks=sorted(yearly["test_year"].unique()))
    ax.grid(axis="y", alpha=0.25)
    ax.legend()
    fig.savefig(RESULTS / "yearly_mae.png", dpi=170)
    plt.close(fig)


def train():
    observations = pd.read_csv(ROOT / "data/wheat_model.csv").loc[:, FEATURES + [TARGET]]
    clean = pd.read_csv(ROOT / "data/wheat_clean.csv")
    pd.testing.assert_frame_equal(observations, clean[FEATURES + [TARGET]])
    if not np.isfinite(observations.to_numpy(dtype=float)).all():
        raise ValueError("В данных есть пропуски или бесконечные значения.")
    if clean["year"].isna().any() or not clean["id"].is_unique:
        raise ValueError("Проверьте годы и уникальность идентификаторов наблюдений.")

    train_set, test_set = train_test_split(observations, test_size=0.2, random_state=SEED)
    test = clean.loc[test_set.index, ["id", "year", TARGET]].copy()
    yearly, folds = [], []
    fitted = {}
    splits = list(KFold(n_splits=5, shuffle=True, random_state=SEED).split(train_set))
    years = sorted(clean["year"].unique())

    for name, estimator in MODELS.items():
        for number, (left, right) in enumerate(splits, start=1):
            fit_rows, validation = train_set.iloc[left], train_set.iloc[right]
            model = clone(estimator).fit(fit_rows[FEATURES], fit_rows[TARGET])
            prediction = model.predict(validation[FEATURES])
            folds.append({"model": name, "fold": number, "train_n": len(fit_rows),
                          "test_n": len(validation), **scores(validation[TARGET], prediction)})

        for year in years[3:]:
            earlier, current = clean[clean.year < year], clean[clean.year == year]
            model = clone(estimator).fit(earlier[FEATURES], earlier[TARGET])
            prediction = model.predict(current[FEATURES])
            yearly.append({"model": name, "test_year": int(year), "train_n": len(earlier),
                           "test_n": len(current), **scores(current[TARGET], prediction)})

        fitted[name] = clone(estimator).fit(train_set[FEATURES], train_set[TARGET])

    folds, yearly = pd.DataFrame(folds), pd.DataFrame(yearly)
    cv_mean = folds.groupby("model")[["MAE", "RMSE", "R2"]].mean()
    cv_std = folds.groupby("model")[["MAE", "RMSE", "R2"]].std(ddof=0)
    selected = str(cv_mean["MAE"].idxmin())

    for name, model in fitted.items():
        test[name] = model.predict(test_set[FEATURES])
    holdout = {name: scores(test[TARGET], test[name]) for name in MODELS}

    summary = {
        "selected_model": selected,
        "selection_metric": "5-fold training CV mean MAE",
        "sklearn_version": sklearn.__version__,
        "rows": len(clean),
        "seed": SEED,
        "train_rows": len(train_set),
        "test_rows": len(test_set),
        "holdout": holdout,
        "cv_mean": cv_mean.to_dict("index"),
        "cv_std": cv_std.to_dict("index"),
        "yearly_mean": yearly.groupby("model")[["MAE", "RMSE", "R2"]].mean().to_dict("index"),
        "yearly_test_years": [int(year) for year in years[3:]],
        "features": FEATURES,
        "target": TARGET,
        "unit": "т/га",
    }

    RESULTS.mkdir(exist_ok=True)
    folds.to_csv(RESULTS / "cv_folds.csv", index=False)
    yearly.to_csv(RESULTS / "yearly_metrics.csv", index=False)
    test.to_csv(RESULTS / "holdout_predictions.csv", index=False)
    (RESULTS / "metrics.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2),
                                         encoding="utf-8")
    save_plots(test, yearly)
    joblib.dump(fitted[selected], ROOT / "model.joblib", compress=3)

    print(f"Обучение: {len(train_set)} строк · тест: {len(test_set)} строк")
    print("\nОтложенный тест:\n" + pd.DataFrame(holdout).T.round(4).to_string())
    print("\n5-fold CV, среднее:\n" + cv_mean.round(4).to_string())
    print("\nПроверка по годам, среднее:\n" +
          pd.DataFrame(summary["yearly_mean"]).T.round(4).to_string())
    print(f"\nВыбрана {selected}. Сохранена модель, обученная на {len(train_set)} строках.")


if __name__ == "__main__":
    train()
