import { containSatellite } from "./map-limits.js";
/* Inspection map: filters, repeat visits and navigation. No disease zones inferred. */
export function createMapWorkspace(ctx) {
  const {
    getState,
    getConfig,
    esc,
    icon,
    fieldName,
    statusText,
    predictionTitle,
    render,
    go,
    startRepeat,
  } = ctx;
  let map = null,
    cluster = null,
    fields = null,
    saved = null,
    base = "image",
    filter = "all",
    field = "all",
    selected = null,
    message = "",
    gpsBusy = false,
    gpsPoint = null;
  const colors = { new: "#a85c08", repeat: "#b54135", reviewed: "#168069" };
  const hasPoint = (r) => Number.isFinite(r.lat) && Number.isFinite(r.lon);
  const rows = () =>
    getState().records.filter(
      (r) =>
        (filter === "all" || r.status === filter) &&
        (field === "all" || r.field_id === field),
    );
  function destroy() {
    if (map) {
      saved = { center: map.getCenter(), zoom: map.getZoom() };
      map.stop();
      map.remove();
      map = null;
    }
  }
  function chosen() {
    return rows().find((r) => r.id === (getState().mapRecord ?? selected));
  }
  function renderView() {
    const state = getState(),
      all = state.records,
      list = rows(),
      r = chosen();
    const counts = (k) =>
      all.filter((r) => k === "all" || r.status === k).length;
    return `<div class="ps-map-heading"><div><h1>Карта осмотров</h1><p class="ps-subtle">Найдите точку и вернитесь на осмотр</p></div><button class="ps-button" data-action="map-refresh" aria-label="Обновить осмотры">${icon("refresh-cw")}</button></div>
  <div class="ps-map-filters" role="group" aria-label="Фильтр осмотров">${[
    ["all", "Все"],
    ["new", "На проверке"],
    ["repeat", "Нужен повтор"],
    ["reviewed", "Проверено"],
  ]
    .map(
      ([key, label]) =>
        `<button data-action="map-filter-${key}" aria-pressed="${filter === key}" class="ps-map-filter ${filter === key ? "is-active" : ""}"><span class="ps-map-dot" style="background:${colors[key] || "#2859df"}"></span>${label}<b>${counts(key)}</b></button>`,
    )
    .join("")}</div>
  <div class="ps-map-workspace"><section class="ps-map-stage"><div class="ps-map ps-map-large" data-map="workspace"><div class="ps-leaflet" role="region" aria-label="Карта сохранённых осмотров"></div><div class="ps-map-base" role="group" aria-label="Подложка карты"><button data-action="map-base-image" aria-pressed="${base === "image"}">Спутник</button><button data-action="map-base-street" aria-pressed="${base === "street"}">Карта</button></div><div class="ps-map-utilities"><button class="ps-icon" data-action="map-fit" aria-label="Показать выбранные осмотры" title="Все точки">${icon("scan")}</button><button class="ps-icon" data-action="map-gps" aria-label="Моё местоположение" title="Я здесь">${icon("locate-fixed")}</button><button class="ps-icon" data-action="map-fields" aria-label="Показать демонстрационные поля" title="Демонстрационные поля">${icon("layers")}</button></div><div class="ps-map-message" role="status" ${message || gpsBusy ? "" : "hidden"}>${esc(gpsBusy ? "Определяю местоположение…" : message)}</div></div></section>
  <aside class="ps-map-sidebar" aria-label="Осмотры на карте"><div class="ps-map-list-head"><strong>${list.length} осм.</strong><select class="ps-input" data-map-field aria-label="Поле на карте"><option value="all">Все поля</option>${getConfig()
    .fields.map(
      (f) =>
        `<option value="${esc(f.id)}" ${field === f.id ? "selected" : ""}>${esc(f.properties.name)}</option>`,
    )
    .join(
      "",
    )}<option value="unassigned" ${field === "unassigned" ? "selected" : ""}>Вне контуров</option></select></div>
  ${r ? `<section class="ps-map-card"><div class="ps-map-card-photo"><img src="${esc(r.photo_url)}" alt="Фото осмотра № ${r.id}"><button class="ps-icon" data-action="map-close" aria-label="Закрыть карточку">${icon("x")}</button></div><div class="ps-map-card-body"><span class="ps-map-card-status" style="color:${colors[r.status] || colors.new}">${esc(statusText(r))}</span><h2>${esc(fieldName(r))} · № ${r.id}</h2><p class="ps-subtle">${esc(r.time)}</p><p class="ps-map-verdict">${esc(r.conclusion || predictionTitle(r))}</p><button class="ps-primary ps-block" data-open="${r.id}">Открыть осмотр${icon("arrow-up-right")}</button><button class="ps-button ps-block" data-action="map-repeat">${icon("camera")}Повторить осмотр</button>${hasPoint(r) ? `<div class="ps-map-card-links"><a class="ps-text-button" href="https://www.google.com/maps/dir/?${new URLSearchParams({ api: "1", destination: `${r.lat},${r.lon}` })}" target="_blank" rel="noopener">${icon("navigation")}Маршрут</a><button class="ps-text-button" data-action="map-copy" aria-label="Скопировать координаты">${icon("copy")}Координаты</button></div>` : '<p class="ps-subtle">В записи нет геометки</p>'}<button class="ps-text-button ps-delete-button" data-delete="${r.id}">${icon("trash-2")}Удалить осмотр</button></div></section>` : ""}
  <div class="ps-map-record-list">${list.length ? list.map((x) => `<button class="ps-map-record ${r?.id === x.id ? "is-selected" : ""}" data-action="map-select-${x.id}" aria-pressed="${r?.id === x.id}"><img src="${esc(x.photo_url)}" alt=""><span><strong>${esc(fieldName(x))} · № ${x.id}</strong><small>${esc(x.time)}</small><small style="color:${colors[x.status] || colors.new}">${esc(statusText(x))}${hasPoint(x) ? "" : " · без геометки"}</small></span>${icon("chevron-right")}</button>`).join("") : '<div class="ps-map-empty">' + icon("map-pin") + '<h2>Пока нет осмотров</h2><p>Сохраните фото с геометкой — здесь появится точка.</p><button class="ps-primary" data-nav="capture">' + icon("camera") + "Снять фото</button></div>"}</div>
  <button class="ps-text-button ps-map-download" data-action="map-export" ${list.some(hasPoint) ? "" : "disabled"}>${icon("download")}Скачать точки</button></aside></div>`;
  }
  function fit() {
    const pts = rows().filter(hasPoint);
    const bounds = pts.length
      ? L.latLngBounds(pts.map((r) => [r.lat, r.lon]))
      : fields.getBounds();
    if (fields.getBounds().intersects(bounds))
      bounds.extend(fields.getBounds());
    map.fitBounds(bounds, { padding: [40, 40], maxZoom: 16, animate: false });
  }
  function mount() {
    const holder = document.querySelector("[data-map=workspace]");
    if (!holder) return;
    const cfg = getConfig(),
      b = cfg.satellite,
      bounds = [
        [b.south, b.west],
        [b.north, b.east],
      ];
    map = L.map(holder.querySelector(".ps-leaflet"), {
      zoomControl: false,
      zoomAnimation: false,
      fadeAnimation: false,
      markerZoomAnimation: false,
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
      .addTo(map);
    map.attributionControl.setPrefix(false);
    L.control.scale({ imperial: false }).addTo(map);
    const street = L.tileLayer(
      "https://tile.openstreetmap.org/{z}/{x}/{y}.png",
      {
        maxNativeZoom: 19,
        maxZoom: 20,
        referrerPolicy: "strict-origin-when-cross-origin",
        attribution:
          '© <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a>',
      },
    );
    street.on("tileerror", () => {
      const el = holder.querySelector(".ps-map-message");
      if (el) {
        el.hidden = false;
        el.textContent =
          "Карта не загрузилась. Спутник доступен без интернета.";
      }
    });
    const image = L.imageOverlay(b.url, bounds, {
      attribution: "GloCAB · Contains modified Copernicus Sentinel data (2025)",
    });
    if (base === "image") {
      image.addTo(map);
    } else street.addTo(map);
    fields = L.geoJSON(
      { type: "FeatureCollection", features: cfg.fields },
      {
        style: {
          color: base === "image" ? "#fff" : "#2859df",
          weight: 2,
          fillColor: "#2859df",
          fillOpacity: 0.04,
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
    ).addTo(map);
    cluster = L.markerClusterGroup({
      maxClusterRadius: 42,
      showCoverageOnHover: false,
      spiderfyOnMaxZoom: true,
      iconCreateFunction: (g) =>
        L.divIcon({
          html: `<span>${g.getChildCount()}</span>`,
          className: "ps-leaf-cluster",
          iconSize: [48, 48],
        }),
    });
    for (const r of rows().filter(hasPoint)) {
      const marker = L.marker([r.lat, r.lon], {
        title: `№ ${r.id} · ${statusText(r)}`,
        alt: `Осмотр № ${r.id}: ${statusText(r)}`,
        icon: L.divIcon({
          html: `<span style="background:${colors[r.status] || colors.new}">${r.status === "reviewed" ? "✓" : r.status === "repeat" ? "↻" : "·"}</span><small>${r.id}</small>`,
          className: `ps-work-pin ${chosen()?.id === r.id ? "is-selected" : ""}`,
          iconSize: [44, 52],
          iconAnchor: [22, 44],
        }),
      });
      marker.on("click", () => select(r.id, false));
      cluster.addLayer(marker);
    }
    cluster.addTo(map);
    const external = chosen();
    if (external && external.id !== selected && hasPoint(external)) {
      selected = external.id;
      if (
        !L.latLngBounds(bounds).contains([external.lat, external.lon]) &&
        base === "image"
      ) {
        base = "street";
        render();
        return;
      }
      saved = { center: [external.lat, external.lon], zoom: 17 };
    }
    if (saved) map.setView(saved.center, saved.zoom, { animate: false });
    else fit();
    if (gpsPoint) {
      L.circle([gpsPoint.lat, gpsPoint.lon], {
        radius: Math.min(gpsPoint.accuracy, 10000),
        color: "#2859df",
        weight: 1,
        fillOpacity: 0.08,
      }).addTo(map);
      L.circleMarker([gpsPoint.lat, gpsPoint.lon], {
        radius: 8,
        color: "#fff",
        weight: 3,
        fillColor: "#2859df",
        fillOpacity: 1,
      })
        .bindTooltip("Вы здесь")
        .addTo(map);
    }
    if (base === "image") containSatellite(map, bounds);
    setTimeout(() => map?.invalidateSize(), 0);
  }
  function select(id, focus = true) {
    selected = id;
    getState().mapRecord = id;
    const target = rows().find((x) => x.id === id),
      b = getConfig().satellite;
    if (
      target &&
      hasPoint(target) &&
      !(
        target.lat >= b.south &&
        target.lat <= b.north &&
        target.lon >= b.west &&
        target.lon <= b.east
      )
    )
      base = "street";
    if (focus) {
      const r = target;
      if (r && hasPoint(r)) saved = { center: [r.lat, r.lon], zoom: 18 };
      destroy();
      if (r && hasPoint(r)) saved = { center: [r.lat, r.lon], zoom: 18 };
    }
    render();
  }
  async function action(a) {
    if (!a.startsWith("map-")) return false;
    if (a.startsWith("map-filter-")) {
      filter = a.slice(11);
      getState().mapRecord = null;
      selected = null;
      destroy();
      saved = null;
      render();
    } else if (a.startsWith("map-select-")) select(Number(a.slice(11)));
    else if (a === "map-close") {
      getState().mapRecord = null;
      selected = null;
      render();
    } else if (a === "map-fit") fit();
    else if (a === "map-fields") {
      map.fitBounds(fields.getBounds(), {
        padding: [30, 30],
        maxZoom: 16,
        animate: false,
      });
    } else if (a.startsWith("map-base-")) {
      base = a.slice(9);
      render();
    } else if (a === "map-refresh") {
      await ctx.loadRecords();
      render();
    } else if (a === "map-repeat") {
      const r = chosen();
      if (r) {
        getState().selected = r.id;
        if (getState().photo) {
          getState().pendingRepeat = r.id;
          go("discard");
        } else startRepeat(r);
      }
    } else if (a === "map-copy") {
      const r = chosen();
      if (r && hasPoint(r)) {
        const value = `${r.lat.toFixed(6)}, ${r.lon.toFixed(6)}`;
        try {
          await navigator.clipboard.writeText(value);
          message = "Координаты скопированы";
        } catch {
          message = value;
        }
        render();
      }
    } else if (a === "map-export") {
      const data = {
        type: "FeatureCollection",
        features: rows()
          .filter(hasPoint)
          .map((r) => ({
            type: "Feature",
            geometry: { type: "Point", coordinates: [r.lon, r.lat] },
            properties: {
              id: r.id,
              field: fieldName(r),
              status: statusText(r),
              verdict: r.conclusion || predictionTitle(r),
              captured_at: r.captured_at,
            },
          })),
      };
      const url = URL.createObjectURL(
        new Blob([JSON.stringify(data, null, 2)], {
          type: "application/geo+json",
        }),
      );
      const a = document.createElement("a");
      a.href = url;
      a.download = "potato-inspections.geojson";
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } else if (a === "map-gps") {
      if (!window.isSecureContext || !navigator.geolocation) {
        message = "GPS требует HTTPS. Найдите место на карте.";
        render();
        return true;
      }
      if (gpsBusy) return true;
      gpsBusy = true;
      message = "";
      render();
      navigator.geolocation.getCurrentPosition(
        (p) => {
          gpsBusy = false;
          gpsPoint = {
            lat: p.coords.latitude,
            lon: p.coords.longitude,
            accuracy: p.coords.accuracy,
          };
          const b = getConfig().satellite;
          if (!(
            gpsPoint.lat >= b.south &&
            gpsPoint.lat <= b.north &&
            gpsPoint.lon >= b.west &&
            gpsPoint.lon <= b.east
          ))
            base = "street";
          message = `Вы здесь · точность около ${Math.round(p.coords.accuracy)} м`;
          destroy();
          saved = { center: [gpsPoint.lat, gpsPoint.lon], zoom: 17 };
          if (getState().screen === "map") render();
        },
        () => {
          gpsBusy = false;
          message = "Не удалось получить GPS. Найдите место на карте.";
          if (getState().screen === "map") render();
        },
        { enableHighAccuracy: true, timeout: 12000, maximumAge: 10000 },
      );
    }
    return true;
  }
  function change(target) {
    if (!target.matches("[data-map-field]")) return false;
    field = target.value;
    selected = null;
    getState().mapRecord = null;
    destroy();
    saved = null;
    render();
    return true;
  }
  return { render: renderView, mount, destroy, action, change };
}
