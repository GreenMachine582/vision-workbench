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
    if (!stages || !view || view === drawnFor || panel.classList.contains("vw-collapsed") || !stages.closest(".tab-pane").classList.contains("active")) return;
    drawnFor = view;
    const chosen = stages.querySelector("[data-vw-stage]")?.dataset.vwStage ?? "";
    const url = view.dataset.vwUrl.replace("/frames?", "/stages?") + "&stage=" + encodeURIComponent(chosen);
    stages.textContent = "Drawing the stages\u2026";
    htmx.ajax("GET", url, { target: stages, swap: "innerHTML" });
  }
  document.addEventListener("htmx:afterSettle", draw);
  // The open tab and whether the section is folded are kept while this browser tab lasts.
  const collapse = panel.querySelector("[data-vw-collapse]");
  function fold(folded) {
    panel.classList.toggle("vw-collapsed", folded);
    const label = folded ? "Expand the section" : "Collapse the section";
    collapse.setAttribute("aria-expanded", String(!folded));
    collapse.setAttribute("aria-label", label);
    collapse.title = label;
    collapse.firstElementChild.className = `bi bi-chevron-${folded ? "down" : "up"}`;
    sessionStorage.setItem("vw-panel-folded", folded ? "1" : "");
    // The line numbers are only measured while showing.
    if (!folded) panel.querySelector("[data-vw-source]:not([hidden]) textarea")?.dispatchEvent(new Event("scroll"));
    draw();
  }
  panel.addEventListener("shown.bs.tab", (event) => {
    sessionStorage.setItem("vw-panel-tab", event.target.id);
    draw();
  });
  const kept = panel.querySelector(`#${CSS.escape(sessionStorage.getItem("vw-panel-tab") || "vw-panel-tab-code")}`);
  if (kept) bootstrap.Tab.getOrCreateInstance(kept).show();
  fold(sessionStorage.getItem("vw-panel-folded") === "1");

  panel.addEventListener("click", (event) => {
    if (event.target.closest("[data-vw-collapse]")) fold(!panel.classList.contains("vw-collapsed"));
    else if (event.target.closest('[role="tab"]') && panel.classList.contains("vw-collapsed")) fold(false);
    const file = event.target.closest("[data-vw-file]");
    if (file) {
      for (const other of panel.querySelectorAll("[data-vw-file]")) other.classList.toggle("active", other === file);
      for (const source of panel.querySelectorAll("[data-vw-source]")) source.hidden = source.dataset.vwSource !== file.dataset.vwFile;
      // The line numbers are only measured while showing.
      panel.querySelector(`[data-vw-source="${CSS.escape(file.dataset.vwFile)}"] textarea`)?.dispatchEvent(new Event("scroll"));
    }
  });

  // Typing in a setting leaves what is in use, and what is saved, behind.
  panel.addEventListener("input", (event) => {
    const state = event.target.closest("form")?.querySelector("[data-vw-config-state]");
    if (!state) return;
    state.textContent = "Unsaved: Apply to try these, or Save to keep them.";
    state.className = "text-warning-emphasis fw-semibold";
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
