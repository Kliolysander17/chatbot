// Use the saved theme, or follow the device setting. Runs before the page is drawn.
function applyTheme(choice) {
  const dark = choice === "dark" ||
    (choice !== "light" && matchMedia("(prefers-color-scheme: dark)").matches);
  document.documentElement.dataset.theme = dark ? "dark" : "light";
}

let savedTheme = "system";
try {
  savedTheme = localStorage.getItem("theme") || "system";
} catch {
  // Storage can be blocked. The device setting still works.
}
applyTheme(savedTheme);
matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => applyTheme(savedTheme));
