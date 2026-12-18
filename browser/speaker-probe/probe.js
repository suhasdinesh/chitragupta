// Records DOM changes on a meeting page that could reveal the active speaker: attribute changes (speaking
// indicators are usually a class, aria or data attribute flipping on a participant tile), text in live regions
// (captions), and a roster of labelled participant elements every 10 s. Wall-clock timestamps let the log be
// lined up with a Chitragupta recording afterwards. The log stays in chrome.storage on this Mac.

(() => {
  if (window.__chitraguptaProbe) return; // already attached (the extension attaches to open tabs on reload)
  window.__chitraguptaProbe = true;
  const MAX_EVENTS = 1000000;
  const FLUSH_MS = 5000;
  const ROSTER_MS = 10000;
  const VALUE_MAX = 160;

  const session = `${location.host}${location.pathname}`.replace(/[^\w.-]+/g, "_") + "@" + new Date().toISOString();
  const frame = window === window.top ? "top" : "frame";
  let events = [];
  let total = 0;
  const last = new WeakMap(); // element -> {attr: value}, to drop repeats

  const clip = (s) => (s == null ? null : String(s).replace(/\s+/g, " ").trim().slice(0, VALUE_MAX));

  // A short description of the element and the nearest ancestor that names a participant.
  function describe(el) {
    if (!(el instanceof Element)) return null;
    const own = [el.tagName.toLowerCase()];
    for (const a of ["data-participant-id", "data-requested-participant-id", "data-tid", "data-cid", "role", "aria-label", "data-self-name"]) {
      const v = el.getAttribute(a);
      if (v) own.push(`${a}=${clip(v)}`);
    }
    let anchor = null;
    for (let p = el; p && p !== document.body && !anchor; p = p.parentElement) {
      for (const a of ["data-participant-id", "data-requested-participant-id", "data-self-name", "data-tid", "aria-label"]) {
        const v = p.getAttribute && p.getAttribute(a);
        if (v && p !== el) { anchor = `${p.tagName.toLowerCase()}[${a}=${clip(v)}]`; break; }
      }
    }
    return { el: own.join(" "), anchor };
  }

  function record(e) {
    if (total >= MAX_EVENTS) return;
    events.push({ t: Date.now(), ...e });
    total++;
  }

  const observer = new MutationObserver((mutations) => {
    for (const m of mutations) {
      if (m.type === "attributes") {
        const el = m.target;
        const value = clip(el.getAttribute(m.attributeName));
        const seen = last.get(el) || {};
        if (seen[m.attributeName] === value) continue;
        seen[m.attributeName] = value;
        last.set(el, seen);
        record({ k: "attr", a: m.attributeName, v: value, ...describe(el) });
      } else if (m.type === "characterData" || m.type === "childList") {
        const host = m.target instanceof Element ? m.target : m.target.parentElement;
        const live = host && host.closest && host.closest("[aria-live], [role=log], [role=region]");
        if (!live) continue;
        record({ k: "text", v: clip(live.innerText), ...describe(live) });
      }
    }
  });

  function roster() {
    const people = new Set();
    for (const el of document.querySelectorAll("[data-participant-id], [data-requested-participant-id], [data-self-name], [data-tid*=participant], [aria-label]")) {
      const label = el.getAttribute("data-self-name") || el.getAttribute("aria-label");
      const id = el.getAttribute("data-participant-id") || el.getAttribute("data-requested-participant-id") || el.getAttribute("data-tid");
      // Meet keeps the name as text inside the tile, not in an attribute.
      const text = id ? clip(el.innerText) : null;
      if (id || /participant|speaking|muted|microphone/i.test(label || "")) people.add(`${clip(id)} | ${clip(label)} | ${text}`);
    }
    record({ k: "roster", v: [...people].slice(0, 200) });
  }

  // Reloading the extension orphans scripts already running in open tabs: chrome.storage disappears. Stop
  // quietly; the reloaded probe starts fresh when the tab is refreshed.
  function orphaned() {
    if (chrome.runtime?.id) return false;
    observer.disconnect();
    clearInterval(rosterTimer);
    clearInterval(flushTimer);
    events = [];
    return true;
  }

  let probeOn = true;
  chitraguptaSettings().then((s) => { probeOn = s.probe; });
  chrome.storage.onChanged.addListener((changes, area) => {
    if (area === "sync" && changes.settings) probeOn = { ...CHITRAGUPTA_DEFAULTS, ...(changes.settings.newValue || {}) }.probe;
  });

  async function flush() {
    if (orphaned() || !events.length) return;
    if (!probeOn) { events = []; return; }  // turned off in the popup: nothing is kept
    const batch = events;
    events = [];
    // Chitragupta first: it attaches the log to the meeting by itself. Kept in chrome.storage only if it's not
    // reachable (the popup can still save that).
    try {
      const reply = await chrome.runtime.sendMessage({ type: "batch", batch: { session, frame, url: location.href, events: batch } });
      if (reply?.ok) return;
    } catch (error) {
      console.warn("speaker probe: could not reach Chitragupta", error);
    }
    const key = `log:${session}:${frame}`;
    try {
      const stored = (await chrome.storage.local.get(key))[key] || { session, frame, url: location.href, events: [] };
      stored.events.push(...batch);
      await chrome.storage.local.set({ [key]: stored });
    } catch (error) {
      console.warn("speaker probe: could not save", error);
      events = batch.concat(events);
    }
  }

  observer.observe(document.documentElement, {
    attributes: true, attributeOldValue: false, characterData: true, childList: true, subtree: true,
  });
  // Voice levels per audio source, posted by rtc.js from the page.
  window.addEventListener("message", (event) => {
    if (event.source !== window || !event.data?.__chitraguptaRtc) return;
    if (total < MAX_EVENTS) { events.push({ t: event.data.t, k: "rtc", v: event.data.levels }); total++; }
  });

  record({ k: "start", v: location.href });
  roster();
  const rosterTimer = setInterval(roster, ROSTER_MS);
  const flushTimer = setInterval(flush, FLUSH_MS);
  window.addEventListener("pagehide", flush);
})();
