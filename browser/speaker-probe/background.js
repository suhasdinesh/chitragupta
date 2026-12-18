// Relays batches from the meeting tabs to Chitragupta's native-messaging host, which keeps them on this Mac until
// the meeting is processed. Replies {ok: false} when Chitragupta can't be reached, so the tab keeps the batch in
// chrome.storage instead.

const HOST = "com.chitragupta.speaker_probe";
let port = null;
const waiting = [];

function connect() {
  if (port) return port;
  try {
    port = chrome.runtime.connectNative(HOST);
  } catch (error) {
    console.warn("speaker probe: Chitragupta not reachable", error);
    return null;
  }
  port.onMessage.addListener((reply) => waiting.shift()?.(reply));
  port.onDisconnect.addListener(() => {
    console.warn("speaker probe: Chitragupta disconnected", chrome.runtime.lastError?.message);
    port = null;
    while (waiting.length) waiting.shift()({ ok: false, error: "disconnected" });
  });
  return port;
}

// Speaker-probe batches and record-card commands (projects, meeting, status, record, stop) share the host; it answers
// in order, so replies are matched first-in first-out.
chrome.runtime.onMessage.addListener((message, _sender, reply) => {
  const payload = message?.type === "batch" ? message.batch : message?.type === "host" ? message.message : null;
  if (!payload) return false;
  const host = connect();
  if (!host) {
    reply({ ok: false, error: "not reachable" });
    return false;
  }
  waiting.push(reply);
  host.postMessage(payload);
  return true; // reply comes later, from the host
});

// Content scripts only attach to pages loaded after the extension was (re)loaded. Meeting apps like Teams live in
// one long-lived tab, so attach to every open meeting tab now. rtc.js arriving late misses connections made
// before it, but the tiles and roster are still logged. probe.js guards against running twice in a page.
chrome.runtime.onInstalled.addListener(async () => {
  const urls = chrome.runtime.getManifest().host_permissions;
  for (const tab of await chrome.tabs.query({ url: urls })) {
    const target = { tabId: tab.id, allFrames: true };
    try {
      await chrome.scripting.executeScript({ target, files: ["rtc.js"], world: "MAIN" });
      await chrome.scripting.executeScript({ target, files: ["settings.js", "probe.js"] });
      await chrome.scripting.executeScript({ target: { tabId: tab.id }, files: ["settings.js", "prompt.js"] });
    } catch (error) {
      console.warn("speaker probe: could not attach to", tab.url, error);
    }
  }
});
