// Zoom and pan for a frame (an SVG with a viewBox) inside its scrolling stage. The buttons with
// data-vw-zoom and data-vw-step under `root` set it, as does the wheel, and data-vw-level says it.
// `choice.zoom` is a multiple of the size the frame fits at, so a bigger number is always bigger,
// or "actual" for one screen pixel to each image pixel. It and the place looked at (`x` and `y`, as
// shares of what can be scrolled over) are kept for the next frame while this browser tab lasts.
window.vwZoom = (root, stage, frame, choice, changed = () => {}) => {
  Object.assign(choice, { zoom: 1, x: 0.5, y: 0.5 }, JSON.parse(sessionStorage.getItem("vw-zoom") ?? "{}"));
  const keep = () => sessionStorage.setItem("vw-zoom", JSON.stringify({ zoom: choice.zoom, x: choice.x, y: choice.y }));
  let shown = 1; // the zoom on screen, as a multiple of fit

  // Screen pixels to an image pixel when the whole frame is shown.
  function fitted() {
    for (const name of ["width", "height", "maxWidth", "maxHeight"]) frame.style[name] = "";
    const box = frame.getBoundingClientRect();
    return Math.min(box.width / frame.viewBox.baseVal.width, box.height / frame.viewBox.baseVal.height);
  }
  function zoom(to) {
    if (!stage || !frame) return;
    const { x, y } = choice;
    const fit = fitted();
    if (!fit) return; // not on screen
    choice.zoom = to;
    shown = to === "actual" ? 1 / fit : to;
    if (to !== 1) {
      frame.style.width = `${frame.viewBox.baseVal.width * fit * shown}px`;
      frame.style.height = "auto";
      frame.style.maxWidth = frame.style.maxHeight = "none";
    }
    stage.scrollLeft = x * stage.scrollWidth - stage.clientWidth / 2;
    stage.scrollTop = y * stage.scrollHeight - stage.clientHeight / 2;
    for (const button of root.querySelectorAll("[data-vw-zoom]")) {
      const on = button.dataset.vwZoom === String(to);
      button.classList.toggle("active", on);
      button.setAttribute("aria-pressed", String(on));
    }
    for (const level of root.querySelectorAll("[data-vw-level]")) level.textContent = `${Math.round(shown * 100)}%`;
    keep();
    changed();
  }
  // Zoom by a factor, keeping what is under (x, y) of the stage where it is.
  function step(factor, x = stage.clientWidth / 2, y = stage.clientHeight / 2) {
    const before = frame.getBoundingClientRect();
    const box = stage.getBoundingClientRect();
    const across = (box.left + x - before.left) / before.width;
    const down = (box.top + y - before.top) / before.height;
    const to = Math.min(16, Math.max(0.1, shown * factor));
    zoom(Math.abs(to - 1) < 0.01 ? 1 : to);
    const after = frame.getBoundingClientRect();
    stage.scrollLeft += after.left + across * after.width - box.left - x;
    stage.scrollTop += after.top + down * after.height - box.top - y;
  }
  for (const button of root.querySelectorAll("[data-vw-zoom]")) {
    button.addEventListener("click", () => zoom(button.dataset.vwZoom === "actual" ? "actual" : Number(button.dataset.vwZoom)));
  }
  for (const button of root.querySelectorAll("[data-vw-step]")) {
    button.addEventListener("click", () => step(Number(button.dataset.vwStep)));
  }
  if (stage && frame) {
    stage.addEventListener("scroll", () => {
      choice.x = (stage.scrollLeft + stage.clientWidth / 2) / stage.scrollWidth;
      choice.y = (stage.scrollTop + stage.clientHeight / 2) / stage.scrollHeight;
      keep();
    });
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
