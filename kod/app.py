import sqlite3

import numpy as np
import pandas as pd
import plotly.express as px
import streamlit as st

from storage import DB, get_predictions, save_prediction
from predict import forecast, load_model
from data import FEATURES, ROOT, TARGET

LABELS = {
    "avg_temp_c": ("Средняя температура, °C", -100.0, 70.0),
    "precipitation_mm": ("Осадки, мм", 0.0, None),
    "sunshine_hours": ("Продолжительность солнечного сияния, ч", 0.0, 8784.0),
    "humidity_pct": ("Влажность воздуха, %", 0.0, 100.0),
    "soil_moisture_pct": ("Влажность почвы, %", 0.0, 100.0),
    "nitrogen_kg_ha": ("Азот, кг/га", 0.0, None),
    "phosphorus_kg_ha": ("Фосфор, кг/га", 0.0, None),
    "potassium_kg_ha": ("Калий, кг/га", 0.0, None),
    "soil_ph": ("Кислотность почвы, pH", 0.0, 14.0),
    "organic_matter_pct": ("Органическое вещество, %", 0.0, 100.0),
}
MODEL_LABELS = {"LinearRegression": "Линейная регрессия", "RandomForestRegressor": "Random Forest"}


@st.cache_resource
def cached_model(model_mtime, metrics_mtime):
    # esli fayly obnovilis, zagruzhaem model zanovo
    return load_model()


@st.cache_data
def read_project_data():
    return pd.read_csv(ROOT / "data/wheat_clean.csv")


def forecast_page(data, model, metadata):
    st.subheader("Погодные и почвенные показатели")
    st.caption("Начальные значения — медианы по проектному набору данных.")
    with st.form("forecast"):
        weather, moisture, soil = st.columns(3, gap="medium")
        weather.markdown("**Погода**")
        moisture.markdown("**Состояние почвы**")
        soil.markdown("**Питательные элементы**")
        parameters = {}
        for index, name in enumerate(FEATURES):
            label, lower, upper = LABELS[name]
            if index < 4:
                column = weather
            elif name in {"soil_moisture_pct", "soil_ph", "organic_matter_pct"}:
                column = moisture
            else:
                column = soil
            parameters[name] = column.number_input(
                label, min_value=lower, max_value=upper, value=float(data[name].median()),
                step=0.1, format="%.2f", key=name,
            )
        submitted = st.form_submit_button("Рассчитать прогноз", type="primary")

    if submitted:
        try:
            result = forecast(model, parameters)
            row_id = save_prediction(parameters, result, metadata["selected_model"])
        except (ValueError, sqlite3.Error) as error:
            st.error(f"Расчёт не сохранён. {error}")
            return
        outside = [
            LABELS[name][0] for name in FEATURES
            if not data[name].min() <= parameters[name] <= data[name].max()
        ]
        st.session_state["last_forecast"] = (result, row_id, outside)

    if "last_forecast" in st.session_state:
        result, row_id, outside = st.session_state["last_forecast"]
        st.metric("Прогнозируемая урожайность", f"{result:.2f} т/га")
        st.caption(f"Расчёт №{row_id} сохранён в истории.")
        if outside:
            st.warning("Вне диапазона проектных данных: " + ", ".join(outside))


def history_page():
    st.subheader("История расчётов")
    try:
        history = get_predictions()
    except sqlite3.Error as error:
        st.error(f"SQLite недоступна. {error}")
        return
    if history.empty:
        st.info("История появится после первого расчёта.")
        return
    columns = ["id", "created_at", "predicted_yield", "model_name", *FEATURES]
    st.dataframe(history[columns].rename(columns={
        "id": "№", "created_at": "Дата и время, UTC", "model_name": "Модель",
        "predicted_yield": "Прогноз, т/га",
        **{name: label[0] for name, label in LABELS.items()},
    }), hide_index=True)
    st.download_button("Скачать историю CSV", history.to_csv(index=False).encode("utf-8-sig"),
                       file_name="wheat_predictions.csv", mime="text/csv")


def data_page(data):
    st.subheader("Исходные наблюдения")
    upload = st.file_uploader("Открыть CSV для просмотра", type="csv",
                              help="Ожидаются десять входных признаков и yield_t_ha.")
    if upload is not None:
        try:
            uploaded = pd.read_csv(upload)
            required = FEATURES + [TARGET]
            if uploaded.empty or not set(required).issubset(uploaded.columns):
                raise ValueError("CSV пуст или не содержит все 10 признаков и yield_t_ha.")
            uploaded[required] = uploaded[required].apply(pd.to_numeric, errors="raise")
            if not np.isfinite(uploaded[required].to_numpy(dtype=float)).all():
                raise ValueError("В CSV есть пропуски или бесконечные значения.")
        except (ValueError, UnicodeError) as error:
            st.error(str(error))
            return
        data = uploaded

    feature = st.selectbox("Показатель для графика", FEATURES, format_func=lambda name: LABELS[name][0])
    figure = px.scatter(data, x=feature, y=TARGET,
                        labels={feature: LABELS[feature][0], TARGET: "Урожайность, т/га"},
                        color_discrete_sequence=["#237454"])
    st.plotly_chart(figure)
    st.dataframe(data, hide_index=True)


def quality_page(metadata):
    st.subheader("Сравнение моделей")
    assessment = st.radio(
        "Способ оценки", ["Отложенный тест", "Кросс-валидация", "Проверка по годам"],
        horizontal=True,
    )
    group, explanation = {
        "Отложенный тест": ("holdout", f"Общая отложенная выборка: {metadata['test_rows']} строк."),
        "Кросс-валидация": ("cv_mean", "Среднее по пяти разбиениям обучающей выборки."),
        "Проверка по годам": ("yearly_mean", "Среднее по годам. Для обучения брались предыдущие годы."),
    }[assessment]
    st.caption(explanation)
    scores = pd.DataFrame(metadata[group]).T.rename(index=MODEL_LABELS,
                                    columns={"MAE": "MAE, т/га", "RMSE": "RMSE, т/га", "R2": "R²"})
    st.dataframe(scores.round(4))

    if group == "holdout":
        test = pd.read_csv(ROOT / "evaluation/holdout_predictions.csv")
        name = st.selectbox("Модель", list(MODEL_LABELS), format_func=MODEL_LABELS.get)
        low, high = test[[TARGET, name]].min().min(), test[[TARGET, name]].max().max()
        figure = px.scatter(test, x=TARGET, y=name, hover_data=["id", "year"],
                            labels={TARGET: "Урожайность в CSV, т/га", name: "Прогноз, т/га"})
        figure.add_shape(type="line", x0=low, y0=low, x1=high, y1=high, line_dash="dash")
    elif group == "yearly_mean":
        yearly = pd.read_csv(ROOT / "evaluation/yearly_metrics.csv").replace({"model": MODEL_LABELS})
        figure = px.line(yearly, x="test_year", y="MAE", color="model", markers=True,
                         labels={"test_year": "Год проверки", "MAE": "MAE, т/га", "model": "Модель"})
    else:
        folds = pd.read_csv(ROOT / "evaluation/cv_folds.csv").replace({"model": MODEL_LABELS})
        figure = px.bar(folds, x="fold", y="MAE", color="model", barmode="group",
                        labels={"fold": "Разбиение", "MAE": "MAE, т/га", "model": "Модель"})
    figure.update_layout(height=350, margin=dict(t=20, b=34, l=50, r=20))
    st.plotly_chart(figure)


def main():
    st.set_page_config(page_title="Урожайность пшеницы", page_icon="🌾", layout="wide")
    st.html(
        "<style>"
        ".stMainBlockContainer {padding-top: 2.75rem; padding-bottom: 1.5rem}"
        "[data-testid='stVerticalBlock'] {row-gap: 0.65rem}"
        "</style>"
    )
    st.title("Прогноз урожайности пшеницы")
    try:
        model, metadata = cached_model((ROOT / "model.joblib").stat().st_mtime_ns,
                                       (ROOT / "evaluation/metrics.json").stat().st_mtime_ns)
        data = read_project_data()
        if not DB.is_file():
            raise FileNotFoundError(DB)
    except FileNotFoundError:
        st.error("Подготовьте данные, SQLite и модель по командам из README.md.")
        st.stop()
    st.caption(f"{MODEL_LABELS[metadata['selected_model']]} · "
               f"{metadata['rows']} синтетических наблюдений · результат в т/га")
    page = st.radio("Раздел", ["Прогноз", "История", "Качество модели", "Данные"],
                    horizontal=True, label_visibility="collapsed")
    if page == "Прогноз":
        forecast_page(data, model, metadata)
    elif page == "История":
        history_page()
    elif page == "Качество модели":
        quality_page(metadata)
    else:
        data_page(data)


if __name__ == "__main__":
    main()
