// The section under the frames: its tabs and files, and running the frames again after a change.
(() => {
  const panel = document.querySelector("[data-vw-panel]");
  if (!panel) return;

  panel.addEventListener("click", (event) => {
    const tab = event.target.closest("[data-vw-tab]");
    if (tab) {
      for (const other of panel.querySelectorAll("[data-vw-tab]")) {
        other.classList.toggle("active", other === tab);
        other.setAttribute("aria-pressed", String(other === tab));
      }
      for (const pane of panel.querySelectorAll("[data-vw-pane]")) pane.hidden = pane.dataset.vwPane !== tab.dataset.vwTab;
    }
    const file = event.target.closest("[data-vw-file]");
    if (file) {
      for (const other of panel.querySelectorAll("[data-vw-file]")) other.classList.toggle("active", other === file);
      for (const source of panel.querySelectorAll("[data-vw-source]")) source.hidden = source.dataset.vwSource !== file.dataset.vwFile;
      // The line numbers are only measured while showing.
      panel.querySelector(`[data-vw-source="${CSS.escape(file.dataset.vwFile)}"] textarea`)?.dispatchEvent(new Event("scroll"));
    }
  });

  // A save or new settings change what the pipeline sees: fetch the frame view again.
  panel.addEventListener("htmx:afterSettle", () => {
    const done = panel.querySelector("[data-vw-saved]:not([data-vw-seen]), [data-vw-rerun]:not([data-vw-seen])");
    if (!done) return;
    done.dataset.vwSeen = "";
    const url = document.querySelector("[data-vw-url]")?.dataset.vwUrl ?? location.pathname + location.search;
    htmx.ajax("GET", url, { target: "#vw-view", select: "#vw-view", swap: "outerHTML" });
  });
})();
