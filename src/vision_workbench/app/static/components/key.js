// The key that saving needs arrives after the # of the address the app printed. Keep it for this
// address, and take it out of the address bar.
if (location.hash.startsWith("#key=")) {
  localStorage.setItem("vw-key", location.hash.slice("#key=".length));
  history.replaceState(null, "", location.pathname + location.search);
}
