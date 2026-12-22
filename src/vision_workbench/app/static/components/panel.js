// The section under the frames: its tabs and files, running the frames again after a change, and
// drawing the stages of the frame on show.
(() => {
  const panel = document.querySelector("[data-vw-panel]");
  if (!panel) return;

  // Stages take a run of the frame, so they are only fetched while their tab is open.
  const stages = panel.querySelector("[data-vw-stages]");
  let drawnFor = null; // the frame view they were fetched for: picking a frame replaces it
  function draw() {
    const view = document.querySelector("[data-vw-url]");
    if (!stages || !view || view === drawnFor || !panel.open || stages.closest("[data-vw-pane]").hidden) return;
    drawnFor = view;
    const chosen = stages.querySelector("[data-vw-stage]")?.dataset.vwStage ?? "";
    const url = view.dataset.vwUrl.replace("/frames?", "/stages?") + "&stage=" + encodeURIComponent(chosen);
    stages.textContent = "Drawing the stages\u2026";
    htmx.ajax("GET", url, { target: stages, swap: "innerHTML" });
  }
  document.addEventListener("htmx:afterSettle", draw);
  panel.addEventListener("toggle", draw);

  panel.addEventListener("click", (event) => {
    const tab = event.target.closest("[data-vw-tab]");
    if (tab) {
      for (const other of panel.querySelectorAll("[data-vw-tab]")) {
        other.classList.toggle("active", other === tab);
        other.setAttribute("aria-pressed", String(other === tab));
      }
      for (const pane of panel.querySelectorAll("[data-vw-pane]")) pane.hidden = pane.dataset.vwPane !== tab.dataset.vwTab;
      draw();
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
