// The frame viewer: overlay, zoom, and one selected observation shared by the drawing and the list.
for (const viewer of document.querySelectorAll("[data-vw-viewer]")) {
  const frame = viewer.querySelector(".vw-frame");
  const shapes = viewer.querySelector("[data-vw-shapes]");
  const overlay = viewer.querySelector("[data-vw-overlay]");
  const opacity = viewer.querySelector("[data-vw-opacity]");
  const items = [...viewer.querySelectorAll("button[data-vw-key]")];
  let selected = null;

  function select(key) {
    selected = key === selected ? null : key;
    for (const item of items) item.setAttribute("aria-pressed", String(item.dataset.vwKey === selected));
    for (const shape of shapes.children) shape.classList.toggle("vw-selected", shape.dataset.vwKey === selected);
    for (const data of viewer.querySelectorAll("[data-vw-data]")) data.hidden = data.dataset.vwData !== selected;
    items.find((item) => item.dataset.vwKey === selected)?.scrollIntoView({ block: "nearest" });
  }

  const draw = () => {
    shapes.style.display = overlay.checked ? "" : "none";
    shapes.style.opacity = opacity.value / 100;
  };
  overlay.addEventListener("change", draw);
  opacity.addEventListener("input", draw);
  draw(); // the browser may restore the controls after a back navigation

  for (const button of viewer.querySelectorAll("[data-vw-zoom]")) {
    button.addEventListener("click", () => {
      const zoom = button.dataset.vwZoom;
      frame.style.width = zoom === "fit" ? "" : `${frame.dataset.width * zoom}px`;
      frame.style.maxHeight = zoom === "fit" ? "" : "none";
      for (const other of viewer.querySelectorAll("[data-vw-zoom]")) {
        other.classList.toggle("active", other === button);
        other.setAttribute("aria-pressed", String(other === button));
      }
    });
  }

  viewer.addEventListener("click", (event) => {
    const target = event.target.closest("[data-vw-key]");
    if (target) select(target.dataset.vwKey);
  });

  // Up and down move through the list, Escape clears the selection.
  viewer.addEventListener("keydown", (event) => {
    const at = items.indexOf(document.activeElement);
    const step = { ArrowDown: 1, ArrowUp: -1 }[event.key];
    if (step && at >= 0) {
      event.preventDefault();
      const next = items[(at + step + items.length) % items.length];
      next.focus();
      if (next.dataset.vwKey !== selected) select(next.dataset.vwKey);
    } else if (event.key === "Escape" && selected !== null) {
      select(selected);
    }
  });
}
