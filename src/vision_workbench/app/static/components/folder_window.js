// Browse opens the computer's own folder window, which the app shows. Where it can't, the click goes
// on to the folder picker's list in the page.
(function () {
  function note(picker, text) {
    let line = picker.querySelector("[data-vw-window-note]");
    if (!line) {
      line = document.createElement("div");
      line.className = "form-text";
      line.setAttribute("role", "status");
      line.setAttribute("data-vw-window-note", "");
      picker.querySelector(".input-group").after(line);
    }
    line.textContent = text;
  }

  async function ask(picker, input) {
    const key = await fetch("/key", { cache: "no-store" });
    if (!key.ok) return { status: "unavailable" };
    const title = picker.querySelector(".modal-title") || document.getElementById(input.id + "-dialog-label");
    const reply = await fetch("/folder-window", {
      method: "POST",
      headers: { "X-VW-Key": await key.text() },
      body: new URLSearchParams({ title: title ? title.textContent.trim() : "", start: input.value }),
    });
    return reply.ok ? reply.json() : { status: "unavailable" };
  }

  // Ahead of the picker's own handler, which opens its list.
  document.addEventListener("click", (event) => {
    const browse = event.target.closest("[data-gth-folder-picker-browse]");
    const picker = browse && browse.closest("[data-gth-folder-picker]");
    if (!picker || picker.hasAttribute("data-vw-in-page")) return;
    event.preventDefault();
    event.stopPropagation();
    if (picker.hasAttribute("data-vw-waiting")) return;
    const input = picker.querySelector("[data-gth-folder-picker-input]");
    picker.setAttribute("data-vw-waiting", "");
    browse.setAttribute("aria-busy", "true");
    note(picker, "Choose the folder in the window that opened.");
    ask(picker, input)
      .catch(() => ({ status: "unavailable" }))
      .then((found) => {
        picker.removeAttribute("data-vw-waiting");
        browse.removeAttribute("aria-busy");
        note(picker, found.status === "open" ? "A folder window is already open. It may be behind this one." : "");
        if (found.status === "chosen") {
          input.value = found.path;
          input.dispatchEvent(new Event("input", { bubbles: true }));
          input.dispatchEvent(new Event("change", { bubbles: true }));
          input.focus();
        } else if (found.status === "unavailable") {
          picker.setAttribute("data-vw-in-page", "");
          browse.click();
        }
      });
  }, true);
})();
