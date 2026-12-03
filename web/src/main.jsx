import React from "react";
import { createRoot } from "react-dom/client";
import App from "./App.jsx";
import "./styles.css";

// A page left open across a deploy can ask for a chunk that no longer exists
// ("Failed to fetch dynamically imported module"). One clean reload fixes it;
// the flag stops a reload loop if the chunk is genuinely missing.
const CHUNK_RELOAD = "dmh-chunk-reload";
function isChunkError(reason) {
  const text = String((reason && (reason.message || reason)) || "");
  return /dynamically imported module|Importing a module script failed|Loading chunk .* failed/i.test(text);
}
function reloadOnce() {
  try {
    if (sessionStorage.getItem(CHUNK_RELOAD)) return;
    sessionStorage.setItem(CHUNK_RELOAD, "1");
  } catch (err) { /* private mode: reload anyway */ }
  window.location.reload();
}
window.addEventListener("error", (event) => {
  if (isChunkError(event.error || event.message)) reloadOnce();
}, true);
window.addEventListener("unhandledrejection", (event) => {
  if (isChunkError(event.reason)) reloadOnce();
});

createRoot(document.getElementById("root")).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>
);
