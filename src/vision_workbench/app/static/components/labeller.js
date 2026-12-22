// Correcting a frame's items: the drawing follows the list, and dragging on the frame adds one.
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
  let dirty = false;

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
  let from = null;
  let box = null;
  frame.addEventListener("pointerdown", (event) => {
    if (event.button !== 0) return;
    event.preventDefault();
    frame.setPointerCapture(event.pointerId);
    from = pixel(event);
    box = element("polygon", { class: "vw-shape vw-abstained", points: "" });
    frame.append(box);
  });
  frame.addEventListener("pointermove", (event) => {
    if (from) box.setAttribute("points", corners(from, pixel(event)).join(" "));
  });
  const finish = (event) => {
    if (!from) return;
    const [start, to] = [from, pixel(event)];
    from = null;
    box.remove();
    // A click or a slip isn't an item.
    const dragged = Math.abs(to[0] - start[0]) > 2 && Math.abs(to[1] - start[1]) > 2;
    if (event.type === "pointerup" && dragged) add(corners(start, to));
  };
  frame.addEventListener("pointerup", finish);
  frame.addEventListener("pointercancel", finish);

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
    if (dirty) event.preventDefault();
  });
  draw();
}
