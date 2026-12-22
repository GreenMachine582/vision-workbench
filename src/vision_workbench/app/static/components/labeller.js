// Correcting a frame's items: the drawing follows the list, and drawing on the frame adds one, as a
// dragged box or a polygon clicked point by point. Needs zoom.js.
for (const form of document.querySelectorAll("[data-vw-labeller]")) {
  const frame = form.querySelector(".vw-frame");
  const shapes = form.querySelector("[data-vw-shapes]");
  const list = form.querySelector("[data-vw-items]");
  const template = form.querySelector("template");
  const looked = form.querySelector("[data-vw-looked]");
  const result = form.querySelector("[data-vw-result]");
  const count = form.querySelector("[data-vw-count]");
  const colors = JSON.parse(form.dataset.vwColors);
  const NS = "http://www.w3.org/2000/svg";
  const stage = form.querySelector(".vw-stage");
  const drafting = form.querySelector("[data-vw-draft]");
  const hint = form.querySelector("[data-vw-hint]");
  let dirty = false;
  let tool = "box";
  let points = []; // of the polygon being drawn
  let cursor = null;

  const kept = (item) => item.querySelector("[data-vw-keep]").checked;

  function element(name, attributes) {
    const made = document.createElementNS(NS, name);
    for (const [key, value] of Object.entries(attributes)) made.setAttribute(key, value);
    return made;
  }

  function draw() {
    shapes.replaceChildren();
    for (const item of list.children) {
      const points = JSON.parse(item.querySelector('[name="polygon"]').value);
      if (!points.length || !kept(item)) continue;
      const label = item.querySelector('[name="label"]').value;
      const shape = element("polygon", { points: points.join(" "), class: "vw-shape" });
      if (colors[label]) shape.style.setProperty("--vw-colour", colors[label]);
      else shape.classList.add("vw-abstained");
      shape.classList.toggle("vw-selected", item.contains(document.activeElement));
      shapes.append(shape);
    }
    count.textContent = [...list.children].filter(kept).length;
  }

  // Anything that changes the list means the frame has to be looked over again.
  function changed() {
    dirty = true;
    looked.checked = false;
    result.textContent = "";
    draw();
  }

  list.addEventListener("input", (event) => {
    const item = event.target.closest("li");
    if (event.target.matches("[data-vw-keep]")) {
      // A removed item stays in sight, to put back, but isn't sent.
      for (const field of item.querySelectorAll("[name]")) field.disabled = !event.target.checked;
      item.classList.toggle("opacity-50", !event.target.checked);
    }
    changed();
  });
  list.addEventListener("focusin", draw);
  list.addEventListener("focusout", () => setTimeout(draw));

  function add(polygon) {
    const taken = new Set([...list.querySelectorAll('[name="key"]')].map((input) => input.value));
    let number = 1;
    while (taken.has(`added-${number}`)) number += 1;
    const item = template.content.firstElementChild.cloneNode(true);
    item.querySelector('[name="key"]').value = `added-${number}`;
    item.querySelector('[name="polygon"]').value = JSON.stringify(polygon);
    item.querySelector("[data-vw-no-outline]").hidden = polygon.length > 0;
    list.append(item);
    changed();
    item.querySelector('[name="label"]').focus();
  }
  form.querySelector("[data-vw-add]").addEventListener("click", () => add([]));

  // Drag on the frame for a box, in image pixels.
  const pixel = (event) => {
    const point = new DOMPoint(event.clientX, event.clientY);
    const at = point.matrixTransform(frame.getScreenCTM().inverse());
    const clamp = (value, size) => Math.round(Math.min(Math.max(value, 0), size - 1));
    return [clamp(at.x, frame.dataset.width), clamp(at.y, frame.dataset.height)];
  };
  const corners = ([x1, y1], [x2, y2]) => {
    const [left, right] = [Math.min(x1, x2), Math.max(x1, x2)];
    const [top, bottom] = [Math.min(y1, y2), Math.max(y1, y2)];
    return [[left, top], [right, top], [right, bottom], [left, bottom]];
  };
  // How far apart two image points are on screen.
  const apart = ([x1, y1], [x2, y2]) => Math.hypot(x2 - x1, y2 - y1) * frame.getScreenCTM().a;

  const hints = {
    box: "Drag on the frame to add an item with a box round it. Untick an item to remove it.",
    polygon: "Click each corner. Click the first one again, double-click or press Enter to finish. Backspace takes a point back.",
    pan: "Drag to move the frame. The mouse wheel zooms.",
  };
  function drawDraft() {
    drafting.replaceChildren();
    form.querySelector("[data-vw-drafting]").hidden = !points.length;
    form.querySelector("[data-vw-finish]").disabled = points.length < 3;
    if (!points.length) return;
    const line = cursor ? [...points, cursor] : points;
    drafting.append(element("polyline", { points: line.join(" "), class: "vw-shape vw-abstained" }));
    const radius = 5 / frame.getScreenCTM().a;
    for (const [index, [x, y]] of points.entries()) {
      drafting.append(element("circle", { cx: x, cy: y, r: radius, class: index ? "vw-point" : "vw-point vw-first" }));
    }
  }
  function cancel() {
    points = [];
    cursor = null;
    drawDraft();
  }
  function close() {
    if (points.length < 3) return;
    const made = points;
    cancel();
    add(made);
  }
  function point(at) {
    if (points.length >= 3 && apart(at, points[0]) < 8) return close();
    // The second click of a double-click lands on the point before it.
    if (!points.length || apart(at, points[points.length - 1]) >= 4) points.push(at);
    drawDraft();
  }
  function choose(next) {
    tool = next;
    cancel();
    for (const button of form.querySelectorAll("[data-vw-tool]")) {
      button.classList.toggle("active", button.dataset.vwTool === tool);
      button.setAttribute("aria-pressed", String(button.dataset.vwTool === tool));
    }
    frame.classList.toggle("vw-panning", tool === "pan");
    hint.textContent = hints[tool];
  }
  for (const button of form.querySelectorAll("[data-vw-tool]")) {
    button.addEventListener("click", () => choose(button.dataset.vwTool));
  }
  form.querySelector("[data-vw-finish]").addEventListener("click", close);
  form.querySelector("[data-vw-cancel]").addEventListener("click", cancel);
  document.addEventListener("keydown", (event) => {
    if (event.target.matches("input, select, textarea") || event.ctrlKey || event.metaKey || event.altKey) return;
    const picked = { b: "box", p: "polygon", m: "pan" }[event.key.toLowerCase()];
    if (picked) return choose(picked);
    if (!points.length) return;
    if (event.key === "Enter") close();
    else if (event.key === "Escape") cancel();
    else if (event.key === "Backspace") {
      points.pop();
      drawDraft();
    } else return;
    event.preventDefault(); // Enter mustn't also press the button that has the focus
  });

  // One press on the stage: a box being dragged, a pan, or a click that places a corner.
  let press = null;
  stage.addEventListener("pointerdown", (event) => {
    const panning = event.button === 1 || (event.button === 0 && tool === "pan");
    if (!panning && !(event.button === 0 && event.target.closest(".vw-frame"))) return;
    event.preventDefault();
    stage.setPointerCapture(event.pointerId);
    press = { x: event.clientX, y: event.clientY, at: pixel(event), moved: false, box: null,
      mode: panning ? "pan" : tool, last: [event.clientX, event.clientY] };
    if (press.mode === "box") {
      press.box = element("polygon", { class: "vw-shape vw-abstained", points: "" });
      frame.append(press.box);
    }
  });
  stage.addEventListener("pointermove", (event) => {
    if (press) {
      press.moved ||= Math.hypot(event.clientX - press.x, event.clientY - press.y) >= 4;
      if (press.mode === "box") press.box.setAttribute("points", corners(press.at, pixel(event)).join(" "));
      // In the polygon tool a drag pans too, so that a zoomed outline can be followed.
      else if (press.moved) {
        stage.scrollLeft -= event.clientX - press.last[0];
        stage.scrollTop -= event.clientY - press.last[1];
      }
      press.last = [event.clientX, event.clientY];
    } else if (points.length) {
      cursor = pixel(event);
      drawDraft();
    }
  });
  const finish = (event) => {
    if (!press) return;
    const { mode, moved, at, box } = press;
    press = null;
    box?.remove();
    if (event.type !== "pointerup") return;
    const to = pixel(event);
    if (mode === "polygon" && !moved) point(at);
    // A click or a slip isn't a box.
    else if (mode === "box" && Math.abs(to[0] - at[0]) > 2 && Math.abs(to[1] - at[1]) > 2) add(corners(at, to));
  };
  stage.addEventListener("pointerup", finish);
  stage.addEventListener("pointercancel", finish);

  // An outline still being drawn isn't an item yet, so a save would lose it.
  form.addEventListener("click", (event) => {
    if (points.length && event.target.closest('[type="submit"]')) {
      event.preventDefault();
      result.textContent = "Not saved. Finish or cancel the outline you are drawing first.";
    }
  });

  // Enter in a key field mustn't mark the frame reviewed.
  form.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && event.target.matches("input")) event.preventDefault();
  });
  form.addEventListener("htmx:configRequest", (event) => {
    event.detail.headers["X-VW-Key"] = localStorage.getItem("vw-key") ?? "";
    // The button that was pressed says whether this is a draft.
    const pressed = event.detail.triggeringEvent?.submitter?.value;
    if (pressed) event.detail.parameters.review = pressed;
  });
  // A refused save says why, so show it though its status isn't a success.
  form.addEventListener("htmx:beforeSwap", (event) => {
    if ([403, 404, 409, 422].includes(event.detail.xhr.status)) event.detail.shouldSwap = true;
  });
  form.addEventListener("htmx:afterSwap", () => {
    const saved = result.querySelector("[data-vw-saved]")?.dataset.vwSaved;
    if (!saved) return;
    form.querySelector('[name="digest"]').value = saved;
    dirty = false;
  });
  window.addEventListener("beforeunload", (event) => {
    if (dirty || points.length) event.preventDefault();
  });
  draw();
  vwZoom(form, stage, frame, { zoom: "fit" }, drawDraft);
  choose("box");
}
