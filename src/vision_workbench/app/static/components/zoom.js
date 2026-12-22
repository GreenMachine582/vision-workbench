// Zoom and pan for a frame (an SVG with a viewBox and data-width) inside its scrolling stage.
// The buttons with data-vw-zoom and data-vw-step under `root` set it, and so does the wheel.
// `choice.zoom` is "fit" or a multiple of the image's own size, and outlives a swapped frame.
window.vwZoom = (root, stage, frame, choice, changed = () => {}) => {
  function zoom(to) {
    choice.zoom = to;
    if (!frame) return;
    frame.style.width = to === "fit" ? "" : `${frame.dataset.width * to}px`;
    frame.style.maxWidth = to === "fit" ? "" : "none";
    frame.style.maxHeight = to === "fit" ? "" : "none";
    frame.style.height = to === "fit" ? "" : "auto";
    for (const button of root.querySelectorAll("[data-vw-zoom]")) {
      const on = button.dataset.vwZoom === String(to);
      button.classList.toggle("active", on);
      button.setAttribute("aria-pressed", String(on));
    }
    changed();
  }
  // Zoom by a factor, keeping what is under (x, y) of the stage where it is.
  function step(factor, x = stage.clientWidth / 2, y = stage.clientHeight / 2) {
    const before = frame.getBoundingClientRect();
    const box = stage.getBoundingClientRect();
    const shown = choice.zoom === "fit"
      ? Math.min(before.width / frame.viewBox.baseVal.width, before.height / frame.viewBox.baseVal.height)
      : Number(choice.zoom);
    const across = (box.left + x - before.left) / before.width;
    const down = (box.top + y - before.top) / before.height;
    zoom(Math.min(16, Math.max(0.1, shown * factor)));
    const after = frame.getBoundingClientRect();
    stage.scrollLeft += after.left + across * after.width - box.left - x;
    stage.scrollTop += after.top + down * after.height - box.top - y;
  }
  for (const button of root.querySelectorAll("[data-vw-zoom]")) {
    button.addEventListener("click", () => zoom(button.dataset.vwZoom === "fit" ? "fit" : Number(button.dataset.vwZoom)));
  }
  for (const button of root.querySelectorAll("[data-vw-step]")) {
    button.addEventListener("click", () => step(Number(button.dataset.vwStep)));
  }
  if (stage && frame) {
    stage.addEventListener("wheel", (event) => {
      event.preventDefault(); // neither the page nor the stage scrolls
      if (!event.deltaY) return;
      const box = stage.getBoundingClientRect();
      // A wheel's notch is about 100. A touch pad sends many small ones.
      const notches = Math.max(-1, Math.min(1, event.deltaY / (event.deltaMode ? 3 : 100)));
      step(1.25 ** -notches, event.clientX - box.left, event.clientY - box.top);
    }, { passive: false });
  }
  zoom(choice.zoom);
};
