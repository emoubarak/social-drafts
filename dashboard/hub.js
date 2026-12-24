// When framed by a parent app: "in-hub" class, and the theme that app imposes (never stored as a setting here).
(() => {
  const HUB = "__HUB__", root = document.documentElement;
  if (!HUB || window.top === window) return;
  root.classList.add("in-hub");
  addEventListener("message", e => {
    if (e.origin !== HUB || !e.data || e.data.hub !== "theme") return;
    const t = e.data.theme;   // "light", "dark" or null (follow the system)
    if (t === "light" || t === "dark") root.dataset.theme = t;
    else delete root.dataset.theme;
  });
  parent.postMessage({hub: "ready"}, HUB);
})();
