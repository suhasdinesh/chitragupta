// The extension's popup: what's recording (with Stop), record this meeting, the feature switches, and the logs kept
// in the browser when Chitragupta couldn't be reached.

const SWITCHES = ["card", "pill", "probe"];

async function logs() {
  const all = await chrome.storage.local.get(null);
  return Object.entries(all).filter(([key]) => key.startsWith("log:")).map(([, value]) => value);
}

async function renderLogs() {
  const list = document.getElementById("logs");
  const found = await logs();
  list.innerHTML = "";
  if (!found.length) list.innerHTML = "<li>Nothing logged yet. Join a call in Meet, Teams or Zoom.</li>";
  for (const log of found) {
    const li = document.createElement("li");
    li.textContent = `${log.session.split("@")[0]} (${log.frame}): ${log.events.length} events`;
    list.appendChild(li);
  }
}

function wireLogs() {
  document.getElementById("save").addEventListener("click", async () => {
    const blob = new Blob([JSON.stringify(await logs())], { type: "application/json" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `speaker-probe-${new Date().toISOString().replace(/[:.]/g, "-")}.json`;
    a.click();
  });
  document.getElementById("clear").addEventListener("click", async () => {
    const keys = Object.keys(await chrome.storage.local.get(null)).filter((key) => key.startsWith("log:"));
    await chrome.storage.local.remove(keys);
    renderLogs();
  });
}

async function wireSettings() {
  document.getElementById("ver").textContent = `v${chrome.runtime.getManifest().version}`;
  const settings = await chitraguptaSettings();
  for (const key of SWITCHES) {
    const box = document.getElementById(key);
    box.checked = settings[key];
    box.addEventListener("change", () => setChitraguptaSetting(key, box.checked));
  }
}

async function status() {
  return chrome.runtime.sendMessage({ type: "host", message: { type: "status" } }).catch(() => null);
}

function showConnection(reply) {
  const line = document.getElementById("status");
  if (!reply?.ok) {
    line.className = "status";
    line.lastElementChild.textContent = "Chitragupta isn't reachable on this Mac";
  } else if (reply.recording) {
    line.className = "status rec";
    line.lastElementChild.textContent = "Recording";
  } else {
    line.className = "status ok";
    line.lastElementChild.textContent = "Connected to Chitragupta";
  }
}

function clockText(iso) {
  const s = Math.max(0, Math.floor((Date.now() - Date.parse(iso)) / 1000));
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60);
  return (h ? `${h}:${String(m).padStart(2, "0")}` : `${m}`) + `:${String(s % 60).padStart(2, "0")}`;
}

async function tabState(tab) {
  if (!tab?.id) return null;
  return chrome.tabs.sendMessage(tab.id, { type: "tab-state" }).catch(() => null);
}

// While recording: what, how long, and Stop (always reachable here, even with the page's pill hidden).
async function showRecording(recording, tab) {
  document.getElementById("recordingBox").hidden = false;
  document.getElementById("recordingText").textContent = `${recording.project} · ${recording.title}`;
  const tick = () => { document.getElementById("recordingClock").textContent = clockText(recording.started_at); };
  tick();
  setInterval(tick, 1000);
  document.getElementById("stopRecording").addEventListener("click", async (event) => {
    event.target.disabled = true;
    event.target.textContent = "Stopping…";
    await chrome.runtime.sendMessage({ type: "host", message: { type: "stop" } }).catch(() => null);
    setTimeout(() => window.close(), 900);
  });
  if (await tabState(tab)) {
    const show = document.getElementById("showPill");
    show.hidden = false;
    show.addEventListener("click", async () => {
      await chrome.tabs.sendMessage(tab.id, { type: "show-pill" }).catch(() => null);
      window.close();
    });
  }
}

// Not recording, and this tab is a meeting you're in: offer to record it (opens the card on the page).
async function offerRecordHere(tab) {
  const state = await tabState(tab);
  if (!state?.inCall || state.recording) return;
  const button = document.getElementById("recordHere");
  document.getElementById("recordLabel").textContent = state.title ? `Record “${state.title}”…` : "Record this meeting…";
  button.hidden = false;
  button.addEventListener("click", async () => {
    await chrome.tabs.sendMessage(tab.id, { type: "open-card" }).catch(() => null);
    window.close();
  });
}

async function main() {
  wireLogs();
  renderLogs();
  wireSettings();
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  const reply = await status();
  showConnection(reply);
  if (reply?.ok && reply.recording) await showRecording(reply.recording, tab);
  else await offerRecordHere(tab);
}

main();
