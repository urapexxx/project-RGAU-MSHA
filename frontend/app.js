import { containSatellite } from "./map-limits.js";
import { createMapWorkspace } from "./map-workspace.js";
import renderCropControl from "./crop.js";
const root = document.getElementById("potato-flow-prototype"),
  win = root.querySelector(".ps-window"),
  main = root.querySelector(".ps-main");
let CFG = null,
  METRICS = null,
  MODEL = null;
const ASSETS = { shapes: [] };
const icon = (name) => `<i data-lucide="${name}" aria-hidden="true"></i>`;
const esc = (x) =>
  String(x ?? "").replace(
    /[&<>"']/g,
    (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        c
      ],
  );
const newKey = () =>
  crypto.randomUUID?.() ||
  "10000000-1000-4000-8000-100000000000".replace(/[018]/g, (c) =>
    (
      Number(c) ^
      (crypto.getRandomValues(new Uint8Array(1))[0] & (15 >> (Number(c) / 4)))
    ).toString(16),
  );
let s = {
  screen: "capture",
  metricDataset: "AgML",
  pendingRepeat: null,
  photo: false,
  draft: null,
  point: null,
  note: "",
  records: [],
  selected: null,
  filter: "all",
  search: "",
  gpsError: false,
  gpsBusy: false,
  tempPoint: null,
  returnScreen: "capture",
  mapRecord: null,
  groupIds: [],
  error: "",
  busy: false,
  requestKey: newKey(),
  cropTarget: null,
};
let nativeMap = null,
  pickMarker = null,
  lastMaps = {},
  uploadSerial = 0;
const mapWorkspace = createMapWorkspace({
  getState: () => s,
  getConfig: () => CFG,
  esc,
  icon,
  fieldName: (p) => fieldName(p),
  statusText: (r) => statusText(r),
  predictionTitle: (r) => predictionTitle(r),
  render: () => render(),
  go: (x) => go(x),
  startRepeat: (r) => startRepeat(r),
  loadRecords: () => loadRecords(),
});
const design = { layout: "Компьютер", accent: "#2859df" };
const statusText = (r) =>
  ({ new: "На проверке", reviewed: "Проверено", repeat: "Нужен повтор" })[
    r.status
  ] || "На проверке";
const status = (r) =>
  `<span class="ps-status ${r.status === "reviewed" ? "ps-checked" : ""}">${r.status === "reviewed" ? icon("check") : ""}${statusText(r)}</span>`;
const record = () => s.records.find((r) => r.id === s.selected) || s.records[0];
const fieldName = (p) => ASSETS.shapes[p?.field]?.name || "Точка осмотра";
const coords = (p) => ({ lat: p.lat, lon: p.lon });
function closestField(p) {
  function ring(r) {
    let hit = false;
    for (let i = 0, j = r.length - 1; i < r.length; j = i++) {
      const a = r[i],
        b = r[j];
      if (
        a[1] > p.lat !== b[1] > p.lat &&
        p.lon < ((b[0] - a[0]) * (p.lat - a[1])) / (b[1] - a[1]) + a[0]
      )
        hit = !hit;
    }
    return hit;
  }
  return CFG.fields.findIndex((f) => {
    const polys =
      f.geometry.type === "Polygon"
        ? [f.geometry.coordinates]
        : f.geometry.coordinates;
    return polys.some((poly) => ring(poly[0]) && !poly.slice(1).some(ring));
  });
}
function predictionTitle(r) {
  if (r.predicted) return CFG.labels[r.predicted] || "Нужна проверка";
  return (
    {
      uncertain: "Фото на ручную проверку",
      screen: "Фото на ручную проверку",
      unavailable: "Анализ недоступен",
    }[r.analysis_state] || "Нужна проверка"
  );
}
function predictionDetail(r) {
  if (r.predicted === "healthy")
    return "Это не подтверждает полное здоровье растения";
  if (r.predicted)
    return "Предварительная подсказка. Требуется проверка агрономом";
  return (
    {
      uncertain: "Фильтр не подтвердил лист картофеля",
      screen: "Фото не подходит для автоматического анализа",
      unavailable: "Осмотр сохранён для ручной проверки",
    }[r.analysis_state] || "Болезнь не определена"
  );
}
function compact() {
  win.classList.toggle(
    "ps-header-compact",
    root.getBoundingClientRect().width < 880,
  );
  win.classList.toggle("ps-compact", root.getBoundingClientRect().width < 680);
}
function icons() {
  window.lucide?.createIcons({ attrs: { width: 22, height: 22 } });
}
function persist() {
  try {
    localStorage.setItem(
      "potato-preferences",
      JSON.stringify({ metricDataset: s.metricDataset }),
    );
  } catch {}
}
function title(text, back) {
  return `<div class="ps-title"><div class="ps-nav-back">${back ? `<button class="ps-icon" aria-label="Назад" data-action="${back}">${icon("arrow-left")}</button>` : ""}<h1>${esc(text)}</h1></div></div>`;
}
async function api(url, options = {}) {
  let response;
  try {
    response = await fetch(url, options);
  } catch {
    throw new Error(
      "Нет связи с сервером. Фото остаётся в черновике. Повторите попытку.",
    );
  }
  if (!response.ok) {
    let data;
    try {
      data = await response.json();
    } catch {}
    const error = new Error(
      typeof data?.detail === "string"
        ? data.detail
        : "Не удалось выполнить действие. Повторите попытку.",
    );
    error.status = response.status;
    throw error;
  }
  return response.status === 204 ? null : response.json();
}
const jsonPost = (url, data) =>
  api(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  });
function normalize(r) {
  const field = CFG.fields.findIndex((f) => f.id === r.field_id);
  return {
    ...r,
    field,
    time: new Date(r.captured_at.replace(" ", "T") + "Z").toLocaleString(
      "ru-RU",
      {
        day: "2-digit",
        month: "2-digit",
        year: "numeric",
        hour: "2-digit",
        minute: "2-digit",
      },
    ),
    parent: r.parent_id,
    conclusion: CFG.review_labels[r.confirmed_label] || null,
  };
}
function replaceRecord(raw) {
  const r = normalize(raw),
    i = s.records.findIndex((x) => x.id === r.id);
  if (i < 0) s.records.unshift(r);
  else s.records[i] = r;
  s.selected = r.id;
  return r;
}
async function loadRecords() {
  s.records = (await api("/api/inspections")).map(normalize);
}
function go(screen) {
  s.screen = screen;
  s.error = "";
  root.querySelector(".ps-menu").hidden = true;
  root.querySelector(".ps-more").setAttribute("aria-expanded", "false");
  render();
  persist();
  window.scrollTo({ top: 0, behavior: "auto" });
}
function destroyMap() {
  mapWorkspace.destroy();
  if (nativeMap) {
    const kind = s.renderedMapKind;
    if (kind)
      lastMaps[kind] = {
        center: nativeMap.getCenter(),
        zoom: nativeMap.getZoom(),
      };
    nativeMap.remove();
    nativeMap = null;
    pickMarker = null;
  }
}
function mapMarkup(picker = false) {
  return `<div class="ps-map ${picker ? "" : "ps-map-large"}" data-map="${picker ? "location" : "map"}"><div class="ps-leaflet" role="region" aria-label="Карта полей и осмотров"></div>${picker ? `<div class="ps-map-gps"><button class="ps-icon" aria-label="Моё местоположение" data-action="gps">${icon("locate-fixed")}</button></div>` : ""}</div>`;
}
function analysisResult(report) {
  if (!report) return "";
  const prediction =
    report.prediction ??
    (report.predicted ? [report.predicted, report.score] : null);
  const state = report.state || report.analysis_state;
  const crop = report.crop_box;
  const heading = prediction
    ? CFG.labels[prediction[0]]
    : {
        ambiguous: "Болезнь не определена",
        uncertain: "Лист картофеля не подтверждён",
        screen: "Фото не подходит для автоанализа",
        unavailable: "Анализ временно недоступен",
      }[state] || "Нужна проверка";
  const detail = prediction
    ? prediction[0] === "healthy"
      ? "Это не подтверждает полное здоровье растения."
      : "Предварительная подсказка модели."
    : state === "uncertain"
      ? "Выделите один лист или сохраните фото для проверки."
      : "Можно сохранить на ручную проверку.";
  const version = report.version || report.model_version;
  return `<section class="ps-analysis-result" data-analysis-result aria-live="polite"><p class="ps-analysis-scope">Ответ модели · ${crop ? "Выделенный участок" : "Всё фото"}</p><h2>${esc(heading)}</h2><p class="ps-analysis-detail">${detail}</p>${prediction ? `<details><summary>Оценка модели</summary><p class="ps-subtle">${Math.round(prediction[1] * 100)}% — внутренняя оценка, не вероятность диагноза.${version ? " Версия: " + esc(version) + "." : ""}</p></details>` : ""}</section>`;
}
function renderCapture() {
  const has = s.photo,
    located = !!s.point;
  if (!has)
    return `${title(s.parent ? "Повторный осмотр" : "Новый осмотр")}<section class="ps-first-photo"><div class="ps-photo-empty"><button class="ps-primary" data-action="camera">${icon("camera")}Снять фото</button><button class="ps-text-button" data-action="gallery">Из галереи</button></div></section>`;
  return `${title(s.parent ? "Повторный осмотр" : "Новый осмотр")}<div class="ps-capture-grid"><section><div class="ps-step"><span>1</span>Фото листа</div>${has ? `<div class="ps-photo"><img src="${s.draft?.photo_url || s.localPhoto}" alt="Снимок листьев картофеля"><div class="ps-photo-tools"><button class="ps-icon" aria-label="Переснять фото" data-action="camera">${icon("camera")}</button><button class="ps-icon" aria-label="Выделить лист" data-action="crop-draft">${icon("crop")}</button><button class="ps-icon" aria-label="Удалить фото" data-action="remove-photo">${icon("x")}</button></div></div>` : `<div class="ps-photo-empty"><button class="ps-primary" data-action="camera">${icon("camera")}Снять фото</button><button class="ps-text-button" data-action="gallery">Из галереи</button></div>`}${analysisResult(s.draft)}</section><section><div class="ps-step"><span>2</span>Место осмотра</div><div class="ps-location"><div class="ps-location-top"><span class="ps-location-icon">${icon(located ? "map-pin-check" : "map-pin")}</span><div><div class="ps-location-title">${located ? fieldName(s.point) : "Добавьте геометку"}</div><div class="ps-location-sub">${located ? "Геометка установлена" : "GPS или точка на карте"}</div></div></div><button class="${has && !located ? "ps-primary" : "ps-button"} ps-block" data-action="location">${icon(located ? "map" : "map-pin")}${located ? "Изменить место" : "Поставить геометку"}</button></div><details class="ps-options" ${s.note ? "open" : ""}><summary>Добавить заметку</summary><textarea class="ps-input" data-note="draft" aria-label="Заметка к осмотру" maxlength="500" placeholder="Необязательно">${esc(s.note)}</textarea></details><button class="ps-primary ps-block" data-action="save" ${!has || !located ? "disabled" : ""}>${icon("check")}Сохранить осмотр</button></section></div>`;
}

function renderLocation() {
  let point = s.tempPoint;
  let where = point ? fieldName(point) : "Выберите место на карте";
  return `${title("Геометка", "cancel-location")}${s.gpsError ? `<div class="ps-alert" role="alert">${esc(s.gpsError)}</div>` : ""}${mapMarkup(true)}<div class="ps-location-footer"><div><h2 data-place-name>${s.gpsBusy ? "Определяю местоположение…" : where}</h2>${point?.accuracy > 30 ? `<p class="ps-subtle">Точность GPS: около ${Math.round(point.accuracy)} м</p>` : ""}<button class="ps-text-button" data-action="gps">${icon("locate-fixed")}Я здесь</button></div><button class="ps-primary" data-action="apply-location" ${!point ? "disabled" : ""}>${icon("check")}Выбрать это место</button></div><details><summary>Ввести координаты</summary><div class="ps-coords"><label>Широта<input class="ps-input" name="lat" inputmode="decimal" value="${point ? coords(point).lat.toFixed(6) : ""}"></label><label>Долгота<input class="ps-input" name="lon" inputmode="decimal" value="${point ? coords(point).lon.toFixed(6) : ""}"></label></div><button class="ps-button" data-action="manual-location">Применить</button><p class="ps-error" data-coordinate-error hidden></p></details>`;
}
function renderSuccess() {
  const r = record();
  return `<div class="ps-success"><div class="ps-success-mark">${icon("check")}</div><h1>Осмотр сохранён</h1><p class="ps-subtle">№ ${r.id} · ${fieldName(r)}</p><div class="ps-saved-summary"><img src="${r.photo_url}" alt="Фото сохранённого осмотра"><div><h2>${predictionTitle(r)}</h2><p class="ps-subtle">${predictionDetail(r)}</p></div></div><button class="ps-primary ps-block" data-action="new">${icon("camera")}Новый осмотр</button><button class="ps-button ps-block" data-action="detail">Открыть запись</button></div>`;
}
function renderJournal() {
  return `${title("Журнал")}<div class="ps-journal-tools"><div class="ps-search">${icon("search")}<input class="ps-input" aria-label="Поиск осмотра" data-search placeholder="Найти осмотр" value="${esc(s.search)}"></div><select class="ps-input" aria-label="Статус осмотра" data-filter><option value="all">Все осмотры</option><option value="new">На проверке</option><option value="reviewed">Проверено</option><option value="repeat">Нужен повтор</option></select></div><div class="ps-list" data-journal-list>${journalRows()}</div><div class="ps-journal-footer"><button class="ps-text-button" data-action="export">${icon("download")}Скачать журнал</button></div>`;
}
function journalRows() {
  const list = s.records.filter(
    (r) =>
      (s.filter === "all" || r.status === s.filter) &&
      (!s.search ||
        (fieldName(r) + " " + r.id + " " + (r.note || ""))
          .toLowerCase()
          .includes(s.search.toLowerCase())),
  );
  return list.length
    ? list
        .map(
          (r) =>
            `<div class="ps-journal-item"><button class="ps-list-row" data-open="${r.id}"><img src="${r.photo_url}" alt=""><span class="ps-row-main"><span class="ps-row-title">${fieldName(r)}</span><span class="ps-subtle">№ ${r.id} · ${r.time}</span></span>${status(r)}</button><button class="ps-icon ps-delete-button" data-delete="${r.id}" aria-label="Удалить осмотр № ${r.id}">${icon("trash-2")}</button></div>`,
        )
        .join("")
    : '<p class="ps-empty">Осмотров не найдено</p>';
}
function renderMap() {
  return mapWorkspace.render();
}
function renderDetail() {
  const r = record();
  return `${title("Осмотр № " + r.id, "journal")}<div class="ps-detail"><div><div class="ps-photo"><img class="ps-detail-image" src="${r.photo_url}" alt="Фото осмотра"></div><button class="ps-text-button" data-action="record-map">${icon("map-pin")}${fieldName(r)}</button><p class="ps-subtle">${r.time}</p>${r.parent ? `<details><summary>Предыдущий осмотр № ${r.parent}</summary><img class="ps-detail-image" src="/api/inspections/${r.parent}/photo" alt="Предыдущий осмотр"><button class="ps-text-button" data-open="${r.parent}">Открыть запись</button></details>` : ""}</div><div><section class="ps-result">${status(r)}<h2>${r.status === "reviewed" ? "Проверено агрономом" : predictionTitle(r)}</h2><p class="ps-subtle">${r.conclusion ? esc(r.conclusion) : predictionDetail(r)}</p>${r.note ? `<p style="margin-top:14px">${esc(r.note)}</p>` : ""}${r.review && r.review !== r.note ? `<p style="margin-top:14px">${esc(r.review)}</p>` : ""}${r.status !== "reviewed" ? `<div class="ps-action-stack"><button class="ps-primary ps-block" data-action="review">${icon("clipboard-check")}Записать решение</button><button class="ps-button ps-block" data-action="repeat">${icon("camera")}Повторить осмотр</button></div>` : `<div class="ps-action-stack"><button class="ps-button ps-block" data-action="review">Изменить решение</button><button class="ps-button ps-block" data-action="repeat">Повторить осмотр</button></div>`}</section><details style="margin-top:12px"><summary>Подробнее</summary><p class="ps-subtle">${predictionTitle(r)}${r.score !== null ? ` · оценка ${(r.score * 100).toFixed(0)}%` : ""}. Решение записывает агроном.</p><button class="ps-text-button" data-action="crop">${icon("crop")}Выделить лист</button>${r.model_version ? `<p class="ps-subtle">Версия модели: ${esc(r.model_version)}</p>` : ""}</details><details data-history><summary>История решений</summary><div class="ps-history ps-subtle">Загружаю…</div></details><button class="ps-text-button ps-delete-button" data-delete="${r.id}">${icon("trash-2")}Удалить осмотр</button></div></div>`;
}
function renderReview() {
  const r = record();
  return `${title("Решение по осмотру", "detail")}<form class="ps-review" data-review-form><div class="ps-review-summary"><img src="${r.photo_url}" alt=""><div><h2>${fieldName(r)}</h2><p class="ps-subtle">Осмотр № ${r.id}</p></div></div><label class="ps-label" for="ps-conclusion">Результат осмотра</label><select class="ps-input" id="ps-conclusion" name="conclusion" required><option value="">Выберите результат</option>${Object.entries(
    CFG.review_labels,
  )
    .map(
      ([key, label]) =>
        `<option value="${key}" ${r.confirmed_label === key ? "selected" : ""}>${label}</option>`,
    )
    .join(
      "",
    )}</select><label class="ps-label" for="ps-review-note">Комментарий</label><textarea class="ps-input" id="ps-review-note" name="note" maxlength="500" placeholder="Необязательно">${esc(r.review || "")}</textarea><div class="ps-action-stack"><button type="button" data-action="save-review" class="ps-primary ps-block">${icon("check")}Сохранить решение</button><button type="button" class="ps-button ps-block" data-action="need-repeat">Нужен повторный осмотр</button></div></form>`;
}
function renderMetrics() {
  const d = METRICS.test[s.metricDataset];
  const rejected = d.gate_matrix[1][0],
    passed = d.gate_matrix[1][1];
  const other = d.gate_matrix[0].reduce((a, b) => a + b, 0);
  const fmt = (x) =>
    new Intl.NumberFormat("en-US", {
      minimumFractionDigits: 1,
      maximumFractionDigits: 1,
    }).format(x);
  const names = {
    early: "Альтернариоз",
    healthy: "Без признаков двух болезней",
    late: "Фитофтороз",
  };
  const note = {
    AgML: "Внешний тест: здоровые листья и фитофтороз. Эти фото не использовались для обучения.",
    PlantDoc:
      "Полевые фото: альтернариоз и фитофтороз. Небольшой тест — 16 листьев.",
    IrishPotato: "Поля в обучении и тесте могут совпадать.",
    PlantVillage: "Лабораторные фото с однородным фоном.",
  }[s.metricDataset];
  const card = (name, value, detail) =>
    `<section class="ps-metric"><h2>${name}</h2><strong>${value}</strong><p>${detail}</p></section>`;
  const ratio = (n, total) => `${n}<small>/ ${total}</small>`;
  const matrix = d.confusion
    .map(
      (row, i) =>
        `<tr><th scope="row">${names[d.labels[i]]}</th>${row.map((v, j) => `<td class="${i === j ? "ps-matrix-right" : ""}">${row.reduce((a, b) => a + b, 0) === 0 ? "—" : v}</td>`).join("")}</tr>`,
    )
    .join("");
  const summary = Object.entries(METRICS.test)
    .map(
      ([name, v]) =>
        `<tr><th scope="row">${name === "IrishPotato" ? "Irish Potato" : name}</th><td>${fmt(v.accuracy * 100)}%</td><td>${v.macro_f1.toFixed(3)}</td><td>${v.test_leaf}</td></tr>`,
    )
    .join("");
  return `${title("Качество модели")}
 <section class="ps-quality">
  <div class="ps-quality-top"><label class="ps-quality-select">Проверочная выборка<select class="ps-input" data-dataset aria-label="Проверочная выборка">${[
    "AgML",
    "IrishPotato",
    "PlantDoc",
    "PlantVillage",
  ]
    .filter((name) => METRICS.test[name])
    .map(
      (name) =>
        `<option value="${name}" ${s.metricDataset === name ? "selected" : ""}>${name === "IrishPotato" ? "Irish Potato" : name}</option>`,
    )
    .join(
      "",
    )}</select></label><span class="ps-version">Рабочая модель</span></div>
  <p class="ps-subtle ps-dataset-note">${note}</p>
  <div class="ps-metric-grid" data-classifier-metrics>
   ${card("Accuracy", fmt(d.accuracy * 100) + "%", "Точность классификатора до фильтров")}
   ${card("Macro F1", d.macro_f1.toFixed(3), "Среднее F1 по классам")}
   ${card("Test Samples", d.test_leaf, "Фото картофеля в тесте")}
  </div>
  <p class="ps-subtle ps-quality-method">Baseline Accuracy: ${fmt(d.baseline_accuracy * 100)}%${d.previous_accuracy != null ? ` · Previous Model Accuracy: ${fmt(d.previous_accuracy * 100)}%` : ""}</p>
  <section class="ps-confusion-section" aria-labelledby="ps-confusion-title">
   <h2 class="ps-matrix-title" id="ps-confusion-title">Confusion Matrix</h2>
   <p class="ps-subtle">Строки: класс из разметки. Столбцы: ответ модели.</p>
   <div class="ps-table-scroll"><table class="ps-quality-table ps-matrix"><thead><tr><th aria-label="Класс из разметки"></th>${d.labels.map((label) => `<th scope="col">${names[label]}</th>`).join("")}</tr></thead><tbody>${matrix}</tbody></table></div>
   <p class="ps-subtle ps-matrix-note">— нет фото этого класса</p>
  </section>
  <div class="ps-metric-grid" data-gate-metrics>
   ${card("Rejected Leaves", ratio(rejected, d.test_leaf), "Настоящих листьев отклонено")}
   ${card("Correct Predictions", ratio(d.displayed_correct, d.displayed), "Верных подсказок среди показанных")}
   ${card("False Acceptances", other ? ratio(d.gate_matrix[0][1], other) : "—", other ? "Посторонних фото принято" : "В выборке нет посторонних фото")}
  </div>
  <p class="ps-subtle ps-quality-method">Фильтр принял ${passed} из ${d.test_leaf} листьев. Подсказка показана для ${d.displayed} из ${d.test_leaf}. Посторонние фото считаются отдельно.</p>
  <details class="ps-quality-details"><summary>Сравнение с прежним фильтром</summary><p class="ps-subtle">Accepted Leaves: ${passed} / ${d.test_leaf} · Previous Gate: ${d.old_gate_matrix[1][1]} / ${d.test_leaf}</p><p class="ps-subtle">Это сохранённые результаты сравнения. Анализ использует рабочую модель.</p></details>
  <details class="ps-quality-details"><summary>Все тестовые наборы</summary><div class="ps-table-scroll"><table class="ps-quality-table"><thead><tr><th>Dataset</th><th>Accuracy</th><th>Macro F1</th><th>Test Samples</th></tr></thead><tbody>${summary}</tbody></table></div></details>
  <details class="ps-quality-details"><summary>Пороги подсказок</summary><dl class="ps-metric-list"><div><dt>Gate Threshold</dt><dd>${METRICS.thresholds.photo}</dd></div><div><dt>Classification Threshold</dt><dd>${METRICS.thresholds.class}</dd></div></dl><p class="ps-subtle">Внутренние оценки модели, не вероятность диагноза.</p></details>
 </section>`;
}

function renderDiscard() {
  return `<section class="ps-discard">${title("Заменить черновик?")}<p>Несохранённое фото будет удалено.</p><div class="ps-action-stack"><button class="ps-primary" data-action="keep-draft">Продолжить черновик</button><button class="ps-button" data-action="replace-draft">Создать повторный осмотр</button></div></section>`;
}
function renderAbout() {
  return `${title("О проекте", "home")}<section class="ps-about"><p>Фото листа, геометка и история осмотров в одном месте.</p><p>Проект сделали Денис, Даша и Саша.</p><p class="ps-subtle">Подсказку модели проверяет агроном.</p><button class="ps-button" data-action="metrics">${icon("chart-no-axes-combined")}Качество модели</button></section>`;
}
function renderCrop() {
  return `${title("Участок листа", "cancel-crop")}<section class="ps-crop-editor"><svg role="group" aria-label="Выбор участка на фото"><image/><path class="crop-shade" fill-rule="evenodd"/><rect class="crop-frame" tabindex="0" role="group" aria-label="Переместить рамку"/><circle class="crop-corner" tabindex="0" role="group" aria-label="Изменить размер рамки"/></svg><p class="ps-subtle">Выделите один лист.</p><p class="crop-draft ps-subtle" role="status" hidden>Рамка изменена — нажмите «Проверить участок».</p><div class="crop-actions"><button class="ps-primary crop-apply">Проверить участок</button><button class="ps-button crop-reset">Всё фото</button>${s.cropChecked ? '<button class="ps-button" data-action="cancel-crop">Готово</button>' : ""}</div><div data-crop-feedback>${s.cropChecked ? analysisResult(s.cropResult) : ""}</div></section>`;
}

function render() {
  destroyMap();
  compact();
  const active = [
    "capture",
    "camera",
    "location",
    "success",
    "discard",
  ].includes(s.screen)
    ? "capture"
    : ["detail", "review", "crop"].includes(s.screen)
      ? s.cropTarget?.kind === "draft" && s.screen === "crop"
        ? "capture"
        : "journal"
      : s.screen;
  root
    .querySelectorAll("[data-nav]")
    .forEach((n) =>
      n.setAttribute(
        "aria-current",
        n.dataset.nav === active ? "page" : "false",
      ),
    );
  if (!CFG) {
    main.innerHTML = `${title("Осмотр картофеля")}<p class="ps-subtle">Загружаю…</p>`;
    return;
  }
  if (["detail", "review"].includes(s.screen) && !record())
    s.screen = "journal";
  const views = {
    capture: renderCapture,
    location: renderLocation,
    success: renderSuccess,
    journal: renderJournal,
    map: renderMap,
    detail: renderDetail,
    review: renderReview,
    about: renderAbout,
    metrics: renderMetrics,
    discard: renderDiscard,
    crop: renderCrop,
  };
  main.innerHTML =
    `${s.error ? `<div class="ps-alert" role="alert">${esc(s.error)}<button class="ps-text-button" data-action="refresh">Обновить</button></div>` : ""}${s.busy ? `<div class="ps-loading" role="status">${esc(s.busyLabel || "Сохраняю…")}</div>` : ""}` +
    (views[s.screen] || renderCapture)();
  const filter = main.querySelector("[data-filter]");
  if (filter) filter.value = s.filter;
  if (s.busy)
    main.querySelectorAll("button").forEach((b) => (b.disabled = true));
  icons();
  mountMap();
  if (s.screen === "crop") mountCrop();
}
function mountMap() {
  if (s.screen === "map") {
    mapWorkspace.mount();
    return;
  }
  const holder = main.querySelector("[data-map]");
  if (!holder) return;
  const picker = holder.dataset.map === "location";
  s.renderedMapKind = holder.dataset.map;
  nativeMap = L.map(holder.querySelector(".ps-leaflet"), {
    zoomControl: false,
    scrollWheelZoom: true,
    maxZoom: 20,
    minZoom: 2,
    worldCopyJump: true,
  });
  L.control
    .zoom({
      position: "topright",
      zoomInTitle: "Увеличить масштаб",
      zoomOutTitle: "Уменьшить масштаб",
    })
    .addTo(nativeMap);
  nativeMap.attributionControl.setPrefix(false);
  L.control.scale({ imperial: false, position: "bottomleft" }).addTo(nativeMap);
  const b = CFG.satellite,
    bounds = [
      [b.south, b.west],
      [b.north, b.east],
    ];
  const street = L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxNativeZoom: 19,
    maxZoom: 20,
    referrerPolicy: "strict-origin-when-cross-origin",
    attribution:
      '© <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a>',
  });
  let streetError = false;
  street.on("tileerror", () => {
    if (!streetError) {
      streetError = true;
      const el = document.createElement("span");
      el.className = "ps-map-offline";
      el.textContent = "Подложка недоступна";
      holder.append(el);
    }
  });
  const image = L.imageOverlay(b.url, bounds, {
    attribution: "GloCAB · Contains modified Copernicus Sentinel data (2025)",
  }).addTo(nativeMap);
  const fields = L.geoJSON(
    { type: "FeatureCollection", features: CFG.fields },
    {
      style: {
        color: "#fff",
        weight: 2,
        fillColor: "#2859df",
        fillOpacity: 0.08,
      },
      onEachFeature: (f, layer) => {
        const label = document.createElement("span");
        label.textContent = f.properties.name;
        layer.bindTooltip(label, {
          permanent: true,
          direction: "center",
          className: "ps-field-label",
        });
      },
    },
  ).addTo(nativeMap);
  function updateBase() {}
  const saved = lastMaps[holder.dataset.map];
  const point = picker ? s.tempPoint : null;
  if (saved) nativeMap.setView(saved.center, saved.zoom);
  else if (point) nativeMap.setView([point.lat, point.lon], 17);
  else if (!picker && s.records.some((r) => r.lat !== null)) {
    const pts = s.records
      .filter((r) => r.lat !== null)
      .map((r) => [r.lat, r.lon]);
    nativeMap.fitBounds(L.latLngBounds(pts), {
      padding: [35, 35],
      maxZoom: 17,
    });
  } else
    nativeMap.fitBounds(fields.getBounds(), { padding: [30, 30], maxZoom: 16 });
  if (picker) {
    if (point) showPick(point);
    nativeMap.on("click", (e) => {
      s.tempPoint = { lat: e.latlng.lat, lon: e.latlng.lng };
      s.tempPoint.lon = ((((s.tempPoint.lon + 180) % 360) + 360) % 360) - 180;
      s.tempPoint.field = closestField(s.tempPoint);
      s.gpsError = false;
      showPick(s.tempPoint);
      main.querySelector("[data-place-name]").textContent = fieldName(
        s.tempPoint,
      );
      main.querySelector("[data-action=apply-location]").disabled = false;
      main.querySelectorAll(".ps-alert").forEach((e) => e.remove());
    });
  } else {
    const cluster = L.markerClusterGroup({
      maxClusterRadius: 48,
      showCoverageOnHover: false,
      spiderfyOnMaxZoom: true,
      iconCreateFunction: (group) =>
        L.divIcon({
          html: `<span>${group.getChildCount()} осм.</span>`,
          className: "ps-leaf-cluster",
          iconSize: [78, 44],
        }),
    });
    for (const r of s.records) {
      if (r.lat === null) continue;
      const marker = L.marker([r.lat, r.lon], {
        title: `Открыть осмотр №${r.id}`,
        alt: `Открыть осмотр №${r.id}`,
        icon: L.divIcon({
          html: `<span>${r.id}</span>`,
          className: `ps-leaf-pin ${r.id === s.mapRecord ? "ps-pin-selected" : ""}`,
          iconSize: [44, 44],
          iconAnchor: [22, 22],
        }),
      });
      marker.on("click", () => {
        s.mapRecord = r.id;
        s.groupIds = [];
        render();
      });
      cluster.addLayer(marker);
    }
    cluster.addTo(nativeMap);
  }
  if (point && !L.latLngBounds(bounds).contains([point.lat, point.lon])) {
    image.remove();
    street.addTo(nativeMap);
  } else containSatellite(nativeMap, bounds);
  setTimeout(() => nativeMap?.invalidateSize(), 0);
  updateBase();
}
function showPick(p) {
  if (!nativeMap) return;
  if (pickMarker) pickMarker.remove();
  pickMarker = L.marker([p.lat, p.lon], {
    draggable: true,
    alt: "Геометка осмотра",
    title: "Геометка осмотра",
    icon: L.divIcon({
      html: "<span></span>",
      className: "ps-pick-pin",
      iconSize: [44, 44],
      iconAnchor: [22, 22],
    }),
  }).addTo(nativeMap);
  pickMarker.on("dragend", () => {
    const p = pickMarker.getLatLng();
    s.tempPoint = {
      lat: p.lat,
      lon: p.lng,
      field: closestField({ lat: p.lat, lon: p.lng }),
    };
    main.querySelector("[data-place-name]").textContent = fieldName(
      s.tempPoint,
    );
  });
}
async function openCrop(kind) {
  s.cropChecked = false;
  s.cropResult = null;
  s.cropTarget = { kind };
  if (kind === "draft") {
    if (!s.draft) return;
    s.cropTarget.data = s.draft;
  } else {
    const r = record();
    s.cropTarget.recordId = r.id;
    const img = new Image();
    await new Promise((resolve, reject) => {
      img.onload = resolve;
      img.onerror = () => reject(new Error("Не удалось открыть фото"));
      img.src = r.photo_url;
    });
    s.cropTarget.data = {
      id: String(r.id),
      photo_url: r.photo_url,
      width: img.naturalWidth,
      height: img.naturalHeight,
      crop_box: r.crop_box,
    };
  }
  go("crop");
}
function mountCrop() {
  const target = s.cropTarget;
  if (!target) return;
  const data = target.data;
  renderCropControl({
    data: {
      photoId: data.id,
      src: data.photo_url,
      width: data.width,
      height: data.height,
      minWidth: Math.min(64, data.width),
      minHeight: Math.min(64, data.height),
      applied:
        target.pendingBox === undefined ? data.crop_box : target.pendingBox,
    },
    parentElement: main.querySelector(".ps-crop-editor"),
    setTriggerValue: async (name, value) => {
      if (name !== "selection" || s.busy) return;
      target.pendingBox = value.box;
      const controls = [...root.querySelectorAll("button")].map((button) => [
        button,
        button.disabled,
      ]);
      controls.forEach(([button]) => (button.disabled = true));
      const editor = main.querySelector(".ps-crop-editor");
      editor?.classList.add("is-processing");
      const checkingFull =
        value.box[0] === 0 &&
        value.box[1] === 0 &&
        value.box[2] === data.width &&
        value.box[3] === data.height;
      const activeButton = editor?.querySelector(
        checkingFull ? ".crop-reset" : ".crop-apply",
      );
      if (activeButton) activeButton.textContent = "Проверяю…";
      main.querySelector("[data-crop-feedback]").innerHTML =
        '<div class="ps-analysis-wait" role="status">Проверяю фото…</div>';
      s.busy = true;
      s.error = "";
      try {
        const body = { box: value.box };
        if (target.kind === "draft") {
          const result = await jsonPost(`/api/drafts/${s.draft.id}/crop`, body);
          s.draft = result;
          target.data = result;
          s.cropResult = result;
        } else {
          const current = s.records.find((row) => row.id === target.recordId);
          body.revision = current.revision;
          const result = await jsonPost(
            `/api/inspections/${target.recordId}/crop`,
            body,
          );
          replaceRecord(result);
          target.data = { ...target.data, crop_box: result.crop_box };
          s.cropResult = result;
        }
        delete target.pendingBox;
        s.cropChecked = true;
      } catch (error) {
        s.error = error.message;
        if (error.status === 409) await loadRecords().catch(() => {});
      } finally {
        controls.forEach(([button, disabled]) => {
          if (button.isConnected) button.disabled = disabled;
        });
        s.busy = false;
        s.busyLabel = "";
        render();
        main
          .querySelector(s.error ? "[role=alert]" : "[data-crop-feedback]")
          ?.scrollIntoView({ block: "nearest", behavior: "auto" });
      }
    },
  });
}

async function upload(file) {
  if (!file) return;
  if (file.size > 12 * 1024 * 1024) {
    s.error = "Выберите фото размером до 12 МБ.";
    render();
    return;
  }
  const ticket = ++uploadSerial;
  const form = new FormData();
  form.append("file", file);
  s.busy = true;
  s.busyLabel = "Проверяю фото…";
  s.error = "";
  main.innerHTML = `${title("Фото листа")}<div class="ps-photo-empty" role="status">Проверяю фото…</div>`;
  try {
    const draft = await api("/api/drafts", { method: "POST", body: form });
    if (ticket !== uploadSerial) return;
    s.draft = draft;
    s.photo = true;
    s.requestKey = newKey();
  } catch (error) {
    s.error = error.message;
  } finally {
    if (ticket === uploadSerial) {
      s.busy = false;
      s.busyLabel = "";
      render();
    }
  }
}
function openLocation() {
  s.returnScreen = "capture";
  s.tempPoint = s.point ? { ...s.point } : null;
  s.gpsError = "";
  delete lastMaps.location;
  go("location");
}
function newDraft() {
  s.photo = false;
  s.draft = null;
  s.point = null;
  s.note = "";
  s.parent = null;
  s.cropTarget = null;
  s.pendingRepeat = null;
  s.requestKey = newKey();
  go("capture");
}
function startRepeat(r) {
  s.photo = false;
  s.draft = null;
  s.point = r.lat === null ? null : { lat: r.lat, lon: r.lon, field: r.field };
  s.parent = r.id;
  s.note = "";
  s.pendingRepeat = null;
  s.requestKey = newKey();
  go("capture");
}
async function guarded(fn) {
  const ownsBusy = !s.busy;
  try {
    await fn();
  } catch (error) {
    s.error = error.message;
    if (error.status === 409) {
      await loadRecords().catch(() => {});
    }
    render();
  } finally {
    if (ownsBusy && s.busy) {
      s.busy = false;
      s.busyLabel = "";
      render();
    }
  }
}
async function doAction(a) {
  if (await mapWorkspace.action(a)) return;
  const r = record();
  switch (a) {
    case "home":
      go("capture");
      break;
    case "menu": {
      const menu = root.querySelector(".ps-menu");
      menu.hidden = !menu.hidden;
      root
        .querySelector(".ps-more")
        .setAttribute("aria-expanded", String(!menu.hidden));
      break;
    }
    case "about":
      go("about");
      break;
    case "metrics":
      go("metrics");
      break;
    case "camera":
      document.getElementById("camera-file").click();
      break;
    case "gallery":
      document.getElementById("gallery-file").click();
      break;
    case "remove-photo":
      s.photo = false;
      s.draft = null;
      go("capture");
      break;
    case "location":
      openLocation();
      break;
    case "cancel-location":
      s.gpsBusy = false;
      go("capture");
      break;
    case "gps": {
      if (!window.isSecureContext || !navigator.geolocation) {
        s.gpsError = "GPS требует HTTPS. Поставьте точку на карте.";
        render();
        break;
      }
      s.gpsBusy = true;
      s.gpsError = "";
      render();
      navigator.geolocation.getCurrentPosition(
        (position) => {
          if (s.screen !== "location") return;
          s.tempPoint = {
            lat: position.coords.latitude,
            lon: position.coords.longitude,
            accuracy: position.coords.accuracy,
          };
          s.tempPoint.field = closestField(s.tempPoint);
          s.gpsBusy = false;
          lastMaps.location = {
            center: [s.tempPoint.lat, s.tempPoint.lon],
            zoom: 17,
          };
          go("location");
        },
        (error) => {
          if (s.screen !== "location") return;
          s.gpsBusy = false;
          s.gpsError =
            error.code === 1
              ? "Доступ к GPS закрыт. Поставьте точку на карте."
              : "Не удалось получить GPS. Поставьте точку на карте.";
          render();
        },
        { enableHighAccuracy: true, timeout: 12000, maximumAge: 10000 },
      );
      break;
    }
    case "apply-location":
      if (!s.tempPoint) return;
      s.point = { ...s.tempPoint };
      go("capture");
      break;
    case "manual-location": {
      const a = main.querySelector("[name=lat]").value,
        b = main.querySelector("[name=lon]").value,
        lat = Number(a.replace(",", ".")),
        lon = Number(b.replace(",", "."));
      const error = main.querySelector("[data-coordinate-error]");
      if (
        !a.trim() ||
        !b.trim() ||
        !Number.isFinite(lat) ||
        !Number.isFinite(lon) ||
        Math.abs(lat) > 85 ||
        Math.abs(lon) > 180
      ) {
        error.hidden = false;
        error.textContent =
          "Введите широту от −85 до 85 и долготу от −180 до 180.";
        break;
      }
      s.tempPoint = { lat, lon, field: closestField({ lat, lon }) };
      lastMaps.location = { center: [lat, lon], zoom: 17 };
      go("location");
      break;
    }
    case "save":
      if (!s.photo || !s.point || s.busy) return;
      s.busy = true;
      render();
      replaceRecord(
        await jsonPost("/api/inspections", {
          draft_id: s.draft.id,
          request_key: s.requestKey,
          lat: s.point.lat,
          lon: s.point.lon,
          note: s.note,
          parent_id: s.parent || null,
        }),
      );
      s.photo = false;
      s.draft = null;
      s.point = null;
      s.note = "";
      s.parent = null;
      s.busy = false;
      go("success");
      break;
    case "new":
      newDraft();
      break;
    case "detail":
      go("detail");
      break;
    case "journal":
      await loadRecords();
      go("journal");
      break;
    case "review":
      go("review");
      break;
    case "save-review":
    case "need-repeat": {
      const form = main.querySelector("[data-review-form]"),
        conclusion = form.querySelector("[name=conclusion]").value,
        note = form.querySelector("[name=note]").value;
      if (a === "save-review" && !conclusion) {
        form.querySelector("[name=conclusion]").reportValidity();
        return;
      }
      s.busy = true;
      const row = await jsonPost(`/api/inspections/${r.id}/review`, {
        status: a === "need-repeat" ? "repeat" : "reviewed",
        conclusion: conclusion || null,
        note,
        revision: r.revision,
      });
      replaceRecord(row);
      s.busy = false;
      go("detail");
      break;
    }
    case "repeat":
      if (s.photo) {
        s.pendingRepeat = r.id;
        go("discard");
      } else startRepeat(r);
      break;
    case "keep-draft":
      s.pendingRepeat = null;
      go("capture");
      break;
    case "replace-draft":
      startRepeat(s.records.find((x) => x.id === s.pendingRepeat) || r);
      break;
    case "record-map":
      s.mapRecord = r.id;
      if (r.lat !== null) lastMaps.map = { center: [r.lat, r.lon], zoom: 17 };
      go("map");
      break;
    case "crop-draft":
      await openCrop("draft");
      break;
    case "crop":
      await openCrop("saved");
      break;
    case "cancel-crop":
      go(s.cropTarget?.kind === "draft" ? "capture" : "detail");
      break;
    case "export": {
      const params = new URLSearchParams();
      if (s.filter !== "all") params.set("status", s.filter);
      if (s.search) params.set("q", s.search);
      window.location.href = "/api/export.csv?" + params;
      break;
    }
    case "refresh":
      await loadRecords();
      s.error = "";
      render();
      break;
  }
}
async function deleteInspection(id) {
  const r = s.records.find((r) => r.id === id);
  if (!r || s.busy) return;
  if (
    !window.confirm(
      `Удалить осмотр № ${id}?\nФото и запись будут удалены. Повторные осмотры сохранятся.`,
    )
  )
    return;
  s.busy = true;
  s.busyLabel = "Удаляю…";
  render();
  try {
    await api(`/api/inspections/${id}?revision=${r.revision}`, {
      method: "DELETE",
    });
  } catch (error) {
    if (error.status !== 404) throw error;
  }
  await loadRecords();
  if (s.mapRecord === id) s.mapRecord = null;
  if (s.selected === id) s.selected = null;
  if (s.parent === id) s.parent = null;
  s.busy = false;
  s.busyLabel = "";
  if (["detail", "review", "success"].includes(s.screen)) go("journal");
  else render();
}
root.addEventListener("click", (e) => {
  const del = e.target.closest("[data-delete]");
  if (del) {
    e.preventDefault();
    if (!s.busy) guarded(() => deleteInspection(Number(del.dataset.delete)));
    return;
  }
  const nav = e.target.closest("[data-nav]");
  if (nav) {
    guarded(async () => {
      if (nav.dataset.nav === "journal" || nav.dataset.nav === "map")
        await loadRecords();
      go(nav.dataset.nav);
    });
    return;
  }
  const open = e.target.closest("[data-open]");
  if (open) {
    s.selected = Number(open.dataset.open);
    go("detail");
    return;
  }
  const action = e.target.closest("[data-action]");
  if (action) {
    e.preventDefault();
    if (!s.busy) guarded(() => doAction(action.dataset.action));
  }
});
root.addEventListener("input", (e) => {
  if (e.target.matches("[data-note=draft]")) s.note = e.target.value;
  if (e.target.matches("[data-search]")) {
    s.search = e.target.value;
    main.querySelector("[data-journal-list]").innerHTML = journalRows();
    icons();
  }
});
root.addEventListener("change", (e) => {
  if (mapWorkspace.change(e.target)) return;
  if (e.target.matches("[data-filter]")) {
    s.filter = e.target.value;
    main.querySelector("[data-journal-list]").innerHTML = journalRows();
    icons();
  }
  if (e.target.matches("[data-dataset]")) {
    s.metricDataset = e.target.value;
    render();
    persist();
  }
});
root.addEventListener(
  "toggle",
  (e) => {
    if (e.target.matches("[data-history]") && e.target.open) {
      const node = e.target.querySelector(".ps-history"),
        id = record().id;
      api(`/api/inspections/${id}/history`)
        .then((events) => {
          node.innerHTML = events.length
            ? events
                .map(
                  (h) =>
                    `<div class="ps-history-event"><strong>${esc(CFG.statuses[h.status])}</strong><p>${esc(CFG.review_labels[h.confirmed_label] || "")}</p><p>${esc(h.note)}</p></div>`,
                )
                .join("")
            : "Решений пока нет";
        })
        .catch((error) => (node.textContent = error.message));
    }
  },
  true,
);
for (const id of ["camera-file", "gallery-file"])
  document.getElementById(id).addEventListener("change", (e) => {
    upload(e.target.files[0]);
    e.target.value = "";
  });
window.addEventListener("beforeunload", (event) => {
  if (s.photo) {
    event.preventDefault();
    event.returnValue = "";
  }
});
new ResizeObserver(() => {
  compact();
  nativeMap?.invalidateSize();
}).observe(root);
async function boot() {
  render();
  try {
    [CFG, METRICS, MODEL] = await Promise.all([
      api("/api/config"),
      api("/api/metrics"),
      api("/api/health"),
    ]);
    ASSETS.shapes = CFG.fields.map((f) => ({
      name: f.properties.name,
      id: f.id,
    }));
    try {
      const pref = JSON.parse(
        localStorage.getItem("potato-preferences") || "{}",
      );
      if (METRICS.test[pref.metricDataset])
        s.metricDataset = pref.metricDataset;
    } catch {}
    await loadRecords();
    render();
  } catch (error) {
    main.innerHTML = `${title("Не удалось открыть сайт")}<p class="ps-alert" role="alert">${esc(error.message)}</p><button class="ps-primary" id="retry-boot">Повторить</button>`;
    document.getElementById("retry-boot").onclick = boot;
  }
}
boot();
