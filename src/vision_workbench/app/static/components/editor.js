// The code editor: line numbers beside a plain textarea.
for (const form of document.querySelectorAll("[data-vw-editor]")) {
  const source = form.querySelector("textarea");
  const gutter = form.querySelector("[data-vw-gutter]");
  const dirty = form.querySelector("[data-vw-dirty]");
  const result = form.querySelector("[data-vw-result]");
  const original = source.value;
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
