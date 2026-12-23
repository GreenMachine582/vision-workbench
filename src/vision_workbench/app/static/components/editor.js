// The code editor: line numbers beside a textarea, with its Python coloured behind it. The textarea
// stays the thing that is typed in and saved: its own text is see-through, over a painted copy.

const PYTHON = /(#.*)|((?:\b[rRbBuUfF]{1,2})?(?:"""(?:\\[\s\S]|[^\\])*?(?:"""|$(?![\s\S]))|\'\'\'(?:\\[\s\S]|[^\\])*?(?:\'\'\'|$(?![\s\S]))|"(?:\\.|[^"\\\n])*"?|'(?:\\.|[^'\\\n])*'?))|(^[ \t]*@[\w.]+)|(\b(?:0[xXoObB][\da-fA-F_]+|\d[\d_]*(?:\.[\d_]*)?(?:[eE][+-]?\d+)?j?)\b)|([A-Za-z_]\w*)/gm;
const KEYWORDS = new Set(("False None True and as assert async await break class continue def del elif else " +
  "except finally for from global if import in is lambda nonlocal not or pass raise return try while " +
  "with yield match case type").split(" "));
const BUILTINS = new Set(("abs all any bool bytes dict enumerate float int isinstance len list max min " +
  "object print property range reversed round set sorted str sum super tuple zip classmethod " +
  "staticmethod ArithmeticError Exception IndexError KeyError RuntimeError TypeError ValueError " +
  "ZeroDivisionError").split(" "));

// What `match`, `case` and `type` are is left to their place: only at the start of a line.
const SOFT = new Set(["match", "case", "type"]);

function kindOf([, comment, string, decorator, number, name], before) {
  if (comment) return "comment";
  if (string) return /^\s*$/.test(before) && /^[rRbBuU]*("""|\'\'\')/.test(string) ? "doc" : "string";
  if (decorator) return "decorator";
  if (number) return "number";
  if (/\bdef\s+$/.test(before)) return "def";
  if (SOFT.has(name) && !/^\s*$/.test(before)) return BUILTINS.has(name) ? "builtin" : "";
  if (KEYWORDS.has(name)) return "keyword";
  if (name === "self" || name === "cls") return "self";
  if (/^__\w+__$/.test(name)) return "dunder";
  return BUILTINS.has(name) && !before.endsWith(".") ? "builtin" : "";
}

// Text nodes only, so nothing in the source is ever read as markup.
function paint(target, text) {
  const parts = [];
  let done = 0;
  for (const found of text.matchAll(PYTHON)) {
    const before = text.slice(text.lastIndexOf("\n", found.index - 1) + 1, found.index);
    const kind = kindOf(found, found.index ? before : "");
    if (!kind) continue;
    const span = document.createElement("span");
    span.className = `vw-py-${kind}`;
    span.textContent = found[0];
    parts.push(text.slice(done, found.index), span);
    done = found.index + found[0].length;
  }
  target.replaceChildren(...parts, text.slice(done), "\n");
}

// Code that is only shown gets the same colours.
for (const block of document.querySelectorAll("[data-vw-python]")) paint(block, block.textContent);

for (const form of document.querySelectorAll("[data-vw-editor]")) {
  const source = form.querySelector("textarea");
  const gutter = form.querySelector("[data-vw-gutter]");
  const dirty = form.querySelector("[data-vw-dirty]");
  const result = form.querySelector("[data-vw-result]");
  const digest = form.querySelector("[data-vw-digest]");
  let original = source.value;
  let sent = original; // what the last save carried

  let leaving = false; // Escape was pressed, so the next Tab moves on

  const area = document.createElement("div");
  area.className = "vw-code";
  const behind = document.createElement("pre");
  behind.className = "vw-paint";
  behind.setAttribute("aria-hidden", "true");
  const painted = behind.appendChild(document.createElement("code"));
  source.replaceWith(area);
  area.append(behind, source);
  const follow = () => {
    gutter.scrollTop = source.scrollTop;
    painted.style.transform = `translate(${-source.scrollLeft}px, ${-source.scrollTop}px)`;
  };

  const number = () => {
    const lines = source.value.split("\n").length;
    gutter.textContent = Array.from({ length: lines }, (_, i) => i + 1).join("\n");
    paint(painted, source.value);
    follow();
  };
  source.addEventListener("input", () => {
    dirty.hidden = source.value === original;
    result.textContent = ""; // it was about the text before
    number();
  });
  source.addEventListener("scroll", follow);
  source.addEventListener("keydown", (event) => {
    if (event.key === "Tab" && !event.shiftKey && !leaving) {
      event.preventDefault();
      source.setRangeText("    ", source.selectionStart, source.selectionEnd, "end");
      source.dispatchEvent(new Event("input"));
    }
    leaving = event.key === "Escape";
  });

  // A fix replaces whole lines, or goes in above one, then has the code checked again.
  form.addEventListener("click", (event) => {
    const fix = event.target.closest("[data-vw-fix]");
    if (!fix || source.readOnly) return;
    const lines = source.value.split("\n");
    const startOf = (line) => lines.slice(0, line - 1).reduce((sum, each) => sum + each.length + 1, 0);
    const first = Number(fix.dataset.first);
    let text = fix.dataset.text;
    const start = Math.min(startOf(first), source.value.length);
    const end = Math.min(startOf(Number(fix.dataset.last) + 1), source.value.length);
    if (start && source.value[start - 1] !== "\n") text = `\n${text}`; // the file's last line has no end
    source.setRangeText(text, start, Math.max(start, end), "end");
    source.dispatchEvent(new Event("input"));
    source.focus();
    form.requestSubmit();
  });

  form.addEventListener("htmx:configRequest", (event) => {
    if (event.detail.elt.matches("[data-vw-save]")) sent = source.value;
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
