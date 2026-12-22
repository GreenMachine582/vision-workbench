// Listing this computer's folders says what is on the disk, so it sends the key too.
const vwNeedsKey = (verb, path) => verb !== "get" || path.startsWith("/folders");

// What saving sends to show it comes from one of the app's own pages. It is asked for before each
// request that changes something, so a page left open across a restart still works. Another site
// can't read the answer.
let vwKey = "";

document.addEventListener("htmx:confirm", (event) => {
  if (!vwNeedsKey(event.detail.verb, event.detail.path) || event.detail.question) return;
  event.preventDefault();
  fetch("/key", { cache: "no-store" })
    .then((reply) => (reply.ok ? reply.text() : ""))
    .catch(() => "")
    .then((key) => {
      vwKey = key;
      event.detail.issueRequest();
    });
});
document.addEventListener("htmx:configRequest", (event) => {
  if (vwNeedsKey(event.detail.verb, event.detail.path)) event.detail.headers["X-VW-Key"] = vwKey;
});
// A refusal says why, so show it though its status isn't a success.
document.addEventListener("htmx:beforeSwap", (event) => {
  if (event.detail.elt.closest("[data-vw-key]") && [403, 409, 422].includes(event.detail.xhr.status)) {
    event.detail.shouldSwap = true;
  }
});
document.addEventListener("htmx:sendError", (event) => {
  if (event.detail.requestConfig.verb === "get") return;
  event.detail.target.textContent =
    "The app didn't answer, so nothing changed. Check that it is still running, then try again.";
});
