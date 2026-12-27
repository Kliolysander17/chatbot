// Use the saved theme, or follow the device setting.
let saved = null;
try {
  saved = localStorage.getItem("theme");
} catch {
  // Storage can be blocked. The device setting still works.
}
const prefersDark = matchMedia("(prefers-color-scheme: dark)").matches;
document.documentElement.dataset.theme = saved || (prefersDark ? "dark" : "light");
