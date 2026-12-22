// The code editor: line numbers beside a plain textarea.

// The key that saving needs arrives after the # of the address the app printed. Keep it for this
// address, and take it out of the address bar.
if (location.hash.startsWith("#key=")) {
  localStorage.setItem("vw-key", location.hash.slice("#key=".length));
  history.replaceState(null, "", location.pathname + location.search);
}

for (const form of document.querySelectorAll("[data-vw-editor]")) {
  const source = form.querySelector("textarea");
  const gutter = form.querySelector("[data-vw-gutter]");
  const dirty = form.querySelector("[data-vw-dirty]");
  const result = form.querySelector("[data-vw-result]");
  const digest = form.querySelector("[data-vw-digest]");
  let original = source.value;
  let sent = original; // what the last save carried

  let leaving = false; // Escape was pressed, so the next Tab moves on

  const number = () => {
    const lines = source.value.split("\n").length;
    gutter.textContent = Array.from({ length: lines }, (_, i) => i + 1).join("\n");
    gutter.scrollTop = source.scrollTop;
  };
  source.addEventListener("input", () => {
    dirty.hidden = source.value === original;
    result.textContent = ""; // it was about the text before
    number();
  });
  source.addEventListener("scroll", () => (gutter.scrollTop = source.scrollTop));
  source.addEventListener("keydown", (event) => {
    if (event.key === "Tab" && !event.shiftKey && !leaving) {
      event.preventDefault();
      source.setRangeText("    ", source.selectionStart, source.selectionEnd, "end");
      source.dispatchEvent(new Event("input"));
    }
    leaving = event.key === "Escape";
  });

  form.addEventListener("htmx:configRequest", (event) => {
    if (!event.detail.elt.matches("[data-vw-save]")) return;
    sent = source.value;
    event.detail.headers["X-VW-Key"] = localStorage.getItem("vw-key") ?? "";
  });
  // A refused save says why, so show it though its status isn't a success.
  form.addEventListener("htmx:beforeSwap", (event) => {
    if ([403, 409, 422].includes(event.detail.xhr.status)) event.detail.shouldSwap = true;
  });
  form.addEventListener("htmx:afterSwap", () => {
    const saved = result.querySelector("[data-vw-saved]")?.dataset.vwSaved;
    if (!saved) return;
    digest.value = saved;
    original = sent;
    dirty.hidden = source.value === original;
  });

  // Take the cursor to the line a failed check names.
  form.addEventListener("htmx:afterSwap", () => {
    const line = Number(result.querySelector("[data-vw-line]")?.dataset.vwLine);
    if (!line) return;
    const before = source.value.split("\n").slice(0, line - 1);
    const start = before.join("\n").length + (before.length ? 1 : 0);
    const end = source.value.indexOf("\n", start);
    source.focus();
    source.setSelectionRange(start, end < 0 ? source.value.length : end);
  });

  window.addEventListener("beforeunload", (event) => {
    if (source.value !== original) event.preventDefault();
  });
  number();
}
