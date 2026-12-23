// An update restarts the app under the pages that are open. This says that one is under way, keeps
// quiet about the restart it causes, and loads a page again if the version that answers isn't the one
// that drew it. A page with unsaved work is left alone: it says so, and reloading is up to whoever is
// typing.

const vwDrawnBy = document.currentScript.dataset.version;
const UPDATED = "vw-updated";
let vwDown = false;
let vwTold = "";
let vwUpdating = false;

function vwToast(detail) {
  document.body.dispatchEvent(new CustomEvent("showToast", { detail }));
}

function vwUnsaved() {
  // The editor and the labeller already say so when the page is about to be left.
  const leaving = new Event("beforeunload", { cancelable: true });
  window.dispatchEvent(leaving);
  if (leaving.defaultPrevented || document.querySelector('[data-vw-config-state="unsaved"]')) return true;
  const fields = document.querySelectorAll(
    "form:not([data-vw-editor], [data-vw-labeller]) :is(input:not([type=hidden]), textarea, select)");
  return [...fields].some((field) => {
    if (field.type === "checkbox" || field.type === "radio") return field.checked !== field.defaultChecked;
    if (field.options) {
      return [...field.options].some((one) => one.defaultSelected)
        && [...field.options].some((one) => one.selected !== one.defaultSelected);
    }
    return field.value !== field.defaultValue;
  });
}

// While an update is under way, a request that gets no answer is expected: htmx's toast is off.
function vwExpect(updating) {
  vwUpdating = updating;
  if (updating) document.body.setAttribute("data-gth-error-toast", "off");
  else {
    document.body.removeAttribute("data-gth-error-toast");
    for (const title of document.querySelectorAll(".gth-toast-title")) {
      if (title.textContent === "Update in progress") title.closest(".gth-toast").remove();
    }
  }
}

// The app has answered, as `version`: empty if it is one too old to say. `doing` is what an update
// is doing, if one is under way.
function vwAnswered(version, doing) {
  const wasDown = vwDown;
  vwDown = false;
  if (version === vwDrawnBy) {
    if (doing) {
      if (!vwUpdating) {
        vwExpect(true);
        vwToast({ kind: "info", title: "Update in progress", message: `${doing}. The app will restart.`,
          duration: 0 });
      }
    } else if (vwUpdating) {
      vwExpect(false);
      vwToast({ kind: "warning", title: "Not updated", message: "Settings says why.",
        action: { label: "Open Settings", url: "/settings" }, duration: 0 });
    } else if (wasDown) {
      vwToast({ kind: "success", message: "Connected again." });
    }
    return;
  }
  const now = version ? `v${version}` : "another version";
  if (vwUpdating) vwExpect(false);
  if (!vwUnsaved()) {
    sessionStorage.setItem(UPDATED, now);
    location.reload();
  } else if (vwTold !== now) {
    vwTold = now;
    vwToast({
      kind: "warning",
      title: "Update finished",
      message: `It is now ${now}. Save your work, then reload this page.`,
      action: { label: "Reload", url: location.pathname + location.search },
      duration: 0,
    });
  }
}

async function vwAsk() {
  try {
    const reply = await fetch("/version", { cache: "no-store" });
    if (reply.ok) vwAnswered(await reply.text(), reply.headers.get("X-VW-Updating"));
    else if (reply.status === 404) vwAnswered("");
  } catch {
    vwDown = true;
  }
}

document.addEventListener("htmx:sendError", () => { vwDown = true; });
document.addEventListener("htmx:afterRequest", (event) => {
  const version = event.detail.xhr.getResponseHeader("X-VW-Version");
  if (version) vwAnswered(version, event.detail.xhr.getResponseHeader("X-VW-Updating"));
});
document.addEventListener("visibilitychange", () => { if (!document.hidden) vwAsk(); });

// Often while it is away, so the news is quick; now and then otherwise, to notice that it went.
(function watch() {
  setTimeout(async () => {
    if (!document.hidden) await vwAsk();
    watch();
  }, vwDown || vwUpdating ? 2000 : 10000);
})();

window.addEventListener("load", () => {
  vwAsk();
  const now = sessionStorage.getItem(UPDATED);
  if (!now) return;
  sessionStorage.removeItem(UPDATED);
  vwToast({ kind: "success", title: "Update finished", message: `The app is now ${now}. This page was reloaded.`,
    duration: 10000 });
});
