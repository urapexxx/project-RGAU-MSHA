export default function render({ data, parentElement, setTriggerValue }) {
  const { photoId, src, width, height, minWidth, minHeight, applied } = data;
  const svg = parentElement.querySelector("svg");
  const photo = svg.querySelector("image");
  const shade = svg.querySelector(".crop-shade");
  const frame = svg.querySelector(".crop-frame");
  const corner = svg.querySelector(".crop-corner");
  const button = parentElement.querySelector(".crop-apply");
  const reset = parentElement.querySelector(".crop-reset");
  const pending = parentElement.querySelector(".crop-draft");
  const full = [0, 0, width, height];
  const clamp = (value, min, max) =>
    Math.min(max, Math.max(min, Math.round(value)));
  const initial = [
    Math.floor((width - Math.max(minWidth, 0.7 * width)) / 2),
    Math.floor((height - Math.max(minHeight, 0.7 * height)) / 2),
    Math.ceil((width + Math.max(minWidth, 0.7 * width)) / 2),
    Math.ceil((height + Math.max(minHeight, 0.7 * height)) / 2),
  ];
  const revision = JSON.stringify([photoId, applied]);
  const samePhoto = svg.dataset.revision === revision;
  let box = samePhoto ? JSON.parse(svg.dataset.box) : [...(applied || initial)];
  let drag = null;
  svg.dataset.revision = revision;
  svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
  svg.style.aspectRatio = `${width} / ${height}`;
  photo.setAttribute("href", src);
  photo.setAttribute("width", width);
  photo.setAttribute("height", height);
  corner.setAttribute("r", Math.min(width, height) * 0.043);

  function draw() {
    const [left, top, right, bottom] = box;
    svg.dataset.box = JSON.stringify(box);
    shade.setAttribute(
      "d",
      `M0 0H${width}V${height}H0Z M${left} ${top}H${right}V${bottom}H${left}Z`,
    );
    frame.setAttribute("x", left);
    frame.setAttribute("y", top);
    frame.setAttribute("width", right - left);
    frame.setAttribute("height", bottom - top);
    corner.setAttribute("cx", right);
    corner.setAttribute("cy", bottom);
    reset.disabled = !applied;
    pending.hidden = box.every((value, i) => value === (applied || initial)[i]);
  }

  function shift(source, dx, dy, resize) {
    const [left, top, right, bottom] = source;
    if (resize) {
      box = [
        left,
        top,
        clamp(right + dx, left + minWidth, width),
        clamp(bottom + dy, top + minHeight, height),
      ];
    } else {
      const x = clamp(left + dx, 0, width - (right - left));
      const y = clamp(top + dy, 0, height - (bottom - top));
      box = [x, y, x + right - left, y + bottom - top];
    }
    draw();
  }

  function location(event) {
    const point = svg.createSVGPoint();
    point.x = event.clientX;
    point.y = event.clientY;
    return point.matrixTransform(svg.getScreenCTM().inverse());
  }

  svg.onpointerdown = (event) => {
    if (
      (event.target !== frame && event.target !== corner) ||
      !event.isPrimary ||
      event.button !== 0
    )
      return;
    const point = location(event);
    drag = {
      start: point,
      box: [...box],
      resize: event.target === corner,
      id: event.pointerId,
    };
    svg.setPointerCapture(event.pointerId);
  };
  svg.onpointermove = (event) => {
    if (drag?.id !== event.pointerId) return;
    const point = location(event);
    shift(
      drag.box,
      point.x - drag.start.x,
      point.y - drag.start.y,
      drag.resize,
    );
  };
  svg.onlostpointercapture = () => {
    drag = null;
  };
  svg.onkeydown = (event) => {
    if (event.target !== frame && event.target !== corner) return;
    const offset = {
      ArrowLeft: [-1, 0],
      ArrowRight: [1, 0],
      ArrowUp: [0, -1],
      ArrowDown: [0, 1],
    }[event.key];
    if (!offset) return;
    event.preventDefault();
    const step = event.shiftKey ? 20 : 5;
    shift(box, offset[0] * step, offset[1] * step, event.target === corner);
  };
  button.onclick = () => setTriggerValue("selection", { photoId, box });
  reset.onclick = () => setTriggerValue("selection", { photoId, box: full });
  draw();
}
