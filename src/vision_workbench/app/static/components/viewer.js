// The frame viewer: overlay, zoom, drag, the side panels, and one selected observation shared by
// the drawing and the list. A page may swap a viewer for another, so what the person chose is kept
// here rather than in the elements.
(() => {
  const view = { zoom: "fit", overlay: true, opacity: 100 };
  const shut = new Set(JSON.parse(localStorage.getItem("vw-shut") ?? "[]"));

  function start(viewer) {
    viewer.dataset.vwReady = "";
    const stage = viewer.querySelector(".vw-stage");
    const frame = viewer.querySelector(".vw-frame");
    const shapes = viewer.querySelector("[data-vw-shapes]");
    const overlay = viewer.querySelector("[data-vw-overlay]");
    const opacity = viewer.querySelector("[data-vw-opacity]");
    const items = [...viewer.querySelectorAll("button[data-vw-key]")];
    const focus = viewer.querySelector("[data-vw-focus]");
    let selected = null;

    function select(key) {
      selected = key === selected ? null : key;
      for (const item of items) item.setAttribute("aria-pressed", String(item.dataset.vwKey === selected));
      for (const shape of shapes.children) shape.classList.toggle("vw-selected", shape.dataset.vwKey === selected);
      for (const data of viewer.querySelectorAll("[data-vw-data]")) data.hidden = data.dataset.vwData !== selected;
      items.find((item) => item.dataset.vwKey === selected)?.scrollIntoView({ block: "nearest" });
    }

    if (overlay) {
      overlay.checked = view.overlay;
      opacity.value = view.opacity;
      const draw = () => {
        view.overlay = overlay.checked;
        view.opacity = opacity.value;
        shapes.style.display = overlay.checked ? "" : "none";
        shapes.style.opacity = opacity.value / 100;
      };
      overlay.addEventListener("change", draw);
      opacity.addEventListener("input", draw);
      draw();
    }

    vwZoom(viewer, stage, frame, view);

    // Drag moves a zoomed frame about.
    let dragged = false;
    if (stage && frame) {
      let from = null;
      stage.addEventListener("pointerdown", (event) => {
        dragged = false;
        if (event.button === 0) from = { x: event.clientX, y: event.clientY };
      });
      stage.addEventListener("pointermove", (event) => {
        if (!from) return;
        const [dx, dy] = [event.clientX - from.x, event.clientY - from.y];
        if (!dragged && Math.hypot(dx, dy) < 4) return; // still a click
        if (!dragged) stage.setPointerCapture(event.pointerId);
        dragged = true;
        stage.scrollLeft -= dx;
        stage.scrollTop -= dy;
        from = { x: event.clientX, y: event.clientY };
      });
      for (const end of ["pointerup", "pointercancel"]) stage.addEventListener(end, () => (from = null));
      stage.addEventListener("dragstart", (event) => event.preventDefault());
    }

    function panels() {
      for (const side of viewer.querySelectorAll("[data-vw-side]")) {
        const name = side.dataset.vwSide;
        const hidden = shut.has(name);
        viewer.classList.toggle(`vw-no-${name}`, hidden);
        const button = side.querySelector("[data-vw-toggle]");
        const says = `${hidden ? "Show" : "Hide"} ${button.dataset.vwName}`;
        button.setAttribute("aria-expanded", String(!hidden));
        button.setAttribute("aria-label", says);
        button.title = says;
        // The chevron points where the panel will go.
        const towards = button.dataset.vwTowards;
        const way = hidden ? { left: "right", right: "left" }[towards] : towards;
        button.querySelector("i").className = `bi bi-chevron-double-${way}`;
      }
      if (focus) {
        const focused = shut.size === 2;
        focus.textContent = focused ? "Show panels" : "Focus frame";
        focus.title = focused ? "Bring both side panels back" : "Hide both side panels";
      }
      localStorage.setItem("vw-shut", JSON.stringify([...shut]));
    }
    panels();

    viewer.addEventListener("click", (event) => {
      const toggle = event.target.closest("[data-vw-toggle]");
      if (toggle) {
        const name = toggle.dataset.vwToggle;
        if (!shut.delete(name)) shut.add(name);
        panels();
      }
      if (event.target.closest("[data-vw-focus]")) {
        if (shut.size === 2) shut.clear();
        else shut.add("left").add("right");
        panels();
      }
      const target = event.target.closest("[data-vw-key]");
      if (target && !dragged) select(target.dataset.vwKey);
    });

    // Up and down move through the list, Escape clears the selection.
    viewer.addEventListener("keydown", (event) => {
      const at = items.indexOf(document.activeElement);
      const move = { ArrowDown: 1, ArrowUp: -1 }[event.key];
      if (move && at >= 0) {
        event.preventDefault();
        const next = items[(at + move + items.length) % items.length];
        next.focus();
        if (next.dataset.vwKey !== selected) select(next.dataset.vwKey);
      } else if (event.key === "Escape" && selected !== null) {
        select(selected);
      }
    });
  }

  const find = () => document.querySelectorAll("[data-vw-viewer]:not([data-vw-ready])").forEach(start);
  document.addEventListener("htmx:afterSettle", find);
  find();
})();
