// The key that saving needs arrives after the # of the address the app printed. Keep it for this
// address, and take it out of the address bar.
if (location.hash.startsWith("#key=")) {
  localStorage.setItem("vw-key", location.hash.slice("#key=".length));
  history.replaceState(null, "", location.pathname + location.search);
}

// Anything inside [data-vw-key] that posts, such as creating a pipeline, sends the key too.
document.addEventListener("htmx:configRequest", (event) => {
  if (event.detail.elt.closest("[data-vw-key]")) {
    event.detail.headers["X-VW-Key"] = localStorage.getItem("vw-key") ?? "";
  }
});
// A refusal says why, so show it though its status isn't a success.
document.addEventListener("htmx:beforeSwap", (event) => {
  if (event.detail.elt.closest("[data-vw-key]") && [403, 409, 422].includes(event.detail.xhr.status)) {
    event.detail.shouldSwap = true;
  }
});
