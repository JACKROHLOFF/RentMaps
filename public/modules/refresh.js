import { $ } from "./core.js";
import { loadData } from "./data.js";
import { run } from "./filters.js";

/* ---------------- refresh ---------------- */
async function doRefresh() {
  const panel = $("#refreshPanel"),
    logEl = $("#refreshLog");
  panel.hidden = false;
  logEl.textContent = "";
  $("#refreshClose").hidden = true;
  $("#refreshBtn").disabled = true;
  try {
    const res = await fetch("/api/refresh", {
      method: "POST",
      headers: { "X-Requested-With": "HousingSearch" },
    });
    if (res.status === 409) {
      logEl.textContent = "A refresh is already running.";
      return;
    }
    const reader = res.body.getReader();
    const dec = new TextDecoder();
    let buf = "";
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      let i;
      while ((i = buf.indexOf("\n\n")) >= 0) {
        const ev = buf.slice(0, i);
        buf = buf.slice(i + 2);
        const data = ev
          .split("\n")
          .filter((l) => l.startsWith("data:"))
          .map((l) => l.slice(5).trim())
          .join("");
        if (ev.startsWith("event: done")) {
          logEl.textContent +=
            data === "0"
              ? "\n✓ Finished — reloading data."
              : "\n✗ Refresh exited with errors (cached data kept).";
          continue;
        }
        try {
          logEl.textContent += JSON.parse(data) + "\n";
        } catch {
          logEl.textContent += data + "\n";
        }
        logEl.scrollTop = logEl.scrollHeight;
      }
    }
    await loadData();
    run();
  } catch (e) {
    logEl.textContent +=
      "\nRefresh failed: " +
      e.message +
      "\n(Is server.py running? Open this page via http://localhost:8304)";
  } finally {
    $("#refreshBtn").disabled = false;
    $("#refreshClose").hidden = false;
  }
}

export { doRefresh };
