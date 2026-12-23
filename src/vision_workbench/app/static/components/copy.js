// A Copy button on every block of code, and on the code editor. The page's policy allows no inline
// script, so one listener here answers all of them, whenever they were added.

const BLOCKS = "pre:not(.vw-gutter, .vw-paint)";  // not the editor's line numbers or colouring

function addCopyButtons() {
  if (!navigator.clipboard) return;  // only on this computer or over HTTPS
  for (const block of document.querySelectorAll(BLOCKS)) {
    if (block.parentElement.matches("[data-vw-copyable]")) continue;
    const box = document.createElement("div");
    box.className = "vw-copyable";
    box.setAttribute("data-vw-copyable", "");
    const button = document.createElement("button");
    button.type = "button";
    button.className = "btn btn-sm btn-outline-secondary vw-copy";
    button.setAttribute("data-vw-copy", "");
    button.setAttribute("aria-label", "Copy code");
    button.title = "Copy code";
    show(button, "clipboard", "Copy");
    block.replaceWith(box);
    box.append(block, button);
  }
  for (const button of document.querySelectorAll("[data-vw-copy][hidden]")) button.hidden = false;
}

function show(button, icon, text) {
  const mark = document.createElement("i");
  mark.className = `bi bi-${icon}`;
  mark.setAttribute("aria-hidden", "true");
  button.replaceChildren(mark, ` ${text}`);
}

// Read out by screen readers. Made when first needed, as a new page replaces the body.
function announce(text) {
  let status = document.querySelector("[data-vw-copy-status]");
  if (!status) {
    status = document.body.appendChild(document.createElement("div"));
    status.className = "visually-hidden";
    status.setAttribute("role", "status");
    status.setAttribute("data-vw-copy-status", "");
  }
  status.textContent = text;
}

document.addEventListener("click", async (event) => {
  const button = event.target.closest("[data-vw-copy]");
  if (!button) return;
  const from = button.closest("[data-vw-copyable]").querySelector(`textarea, ${BLOCKS}`);
  let said = "Copied";
  try {
    await navigator.clipboard.writeText(from.value ?? from.textContent.replace(/\n$/, ""));
  } catch {
    said = "Not copied";
  }
  show(button, said === "Copied" ? "check2" : "x-lg", said);
  button.setAttribute("aria-label", said);
  announce("");
  announce(said);
  clearTimeout(button.vwTimer);
  button.vwTimer = setTimeout(() => {
    show(button, "clipboard", "Copy");
    button.setAttribute("aria-label", "Copy code");
  }, 2000);
});

document.addEventListener("DOMContentLoaded", addCopyButtons);
document.addEventListener("htmx:load", addCopyButtons);
document.addEventListener("htmx:afterSettle", addCopyButtons);
