// The record card: when you're about to join (or have joined) a meeting in this tab, a small card asks whether
// Chitragupta should record it and into which project. Everything goes through the extension's native host to the
// Mac app; nothing is sent anywhere else. Drawn in a closed shadow root so the meeting page can't restyle it.

(() => {
  if (window.top !== window || window.__chitraguptaCard) return;
  window.__chitraguptaCard = true;

  const POLL_MS = 1500;
  const STATUS_MS = 5000;
  const COLLAPSE_AFTER_MS = 45000;

  // ---- where are we -------------------------------------------------------------------------------------------
  const SITES = [
    {
      name: "Google Meet", host: /(^|\.)meet\.google\.com$/,
      code: () => (location.pathname.match(/^\/([a-z]{3}-[a-z]{4}-[a-z]{3})(?:$|[/?])/) || [])[1] || null,
      prejoin: () => buttonWithText(/^(join now|ask to join|switch here|join here too)$/i),
      incall: () => document.querySelector('[aria-label*="Leave call" i], [aria-label*="leave call" i]'),
      muted: () => {
        const b = document.querySelector('button[data-is-muted][aria-label*="microphone" i]');
        return b ? b.getAttribute("data-is-muted") === "true" : null;
      },
      title: () => clean(document.querySelector("[data-meeting-title]")?.getAttribute("data-meeting-title"))
        || clean(document.title.replace(/^Meet\s*[-–:]\s*/i, "")),
    },
    {
      name: "Teams", host: /(^|\.)teams\.(microsoft|live)\.com$|(^|\.)teams\.cloud\.microsoft$/,
      code: () => null,
      prejoin: () => document.querySelector('[data-tid="prejoin-join-button"], #prejoin-join-button'),
      incall: () => document.querySelector('#hangup-button, [data-tid="hangup-main-btn"], [data-tid="call-hangup"]'),
      muted: () => labelledMute(document.querySelector('#microphone-button, [data-tid="microphone-button"]')),
      title: () => clean(document.title.replace(/\s*\|\s*Microsoft Teams.*$/i, "")),
    },
    {
      name: "Zoom", host: /(^|\.)zoom\.us$/,
      code: () => (location.pathname.match(/\/wc\/(?:join\/)?(\d{9,11})/) || [])[1] || null,
      prejoin: () => buttonWithText(/^join$/i),
      incall: () => document.querySelector('[aria-label*="Leave" i].footer__leave-btn, button[aria-label="Leave"]'),
      muted: () => labelledMute(document.querySelector('button[aria-label*="microphone" i], button[aria-label*="mute" i]')),
      title: () => clean(document.title.replace(/\s*-\s*Zoom.*$/i, "")) || "Zoom meeting",
    },
  ];
  const site = SITES.find((s) => s.host.test(location.hostname));
  if (!site) return;

  function buttonWithText(re) {
    for (const b of document.querySelectorAll('button, [role="button"]')) {
      if (re.test((b.innerText || b.getAttribute("aria-label") || "").trim())) return b;
    }
    return null;
  }
  // "Unmute" / "Turn on microphone" on the button means you're muted now; "Mute" / "Turn off microphone" means not.
  function labelledMute(button) {
    const label = (button?.getAttribute("aria-label") || button?.getAttribute("title") || "").toLowerCase();
    if (!label) return null;
    if (/unmute|turn on (the )?mic/.test(label)) return true;
    if (/\bmute\b|turn off (the )?mic/.test(label)) return false;
    return null;
  }

  function clean(s) { return (s || "").replace(/\s+/g, " ").trim().slice(0, 160); }

  // rtc.js (in the page) reports whether a call is connected: the site-independent "in a call".
  let rtcLiveAt = 0;
  window.addEventListener("message", (event) => {
    if (event.source === window && event.data?.__chitraguptaCall && event.data.live > 0) rtcLiveAt = Date.now();
  });
  const rtcLive = () => Date.now() - rtcLiveAt < 3000;

  // ---- talking to Chitragupta ---------------------------------------------------------------------------------
  async function ask(message) {
    try {
      const reply = await chrome.runtime.sendMessage({ type: "host", message });
      return reply || { ok: false, error: "no reply" };
    } catch (error) {
      return { ok: false, error: String(error?.message || error) };
    }
  }

  // ---- the card -----------------------------------------------------------------------------------------------
  const hostEl = document.createElement("chitragupta-card");
  hostEl.style.cssText = "all: initial; position: fixed; top: 18px; right: 18px; z-index: 2147483647;";
  const root = hostEl.attachShadow({ mode: "closed" });

  // ---- moving it: drag the card or a pill by its body; the spot is remembered per site ----------------------
  const POS_KEY = `pos:${location.hostname}`;
  let pos = null; // {top, right} in px
  let dragMoved = false;
  function place() {
    if (!pos) return;
    const w = hostEl.offsetWidth || 100, h = hostEl.offsetHeight || 40;
    const top = Math.min(Math.max(8, pos.top), Math.max(8, innerHeight - h - 8));
    const right = Math.min(Math.max(8, pos.right), Math.max(8, innerWidth - w - 8));
    hostEl.style.top = `${top}px`;
    hostEl.style.right = `${right}px`;
  }
  chrome.storage.local.get(POS_KEY).then((v) => { pos = v?.[POS_KEY] || null; place(); }).catch(() => {});
  addEventListener("resize", place);
  root.addEventListener("pointerdown", (event) => {
    const target = event.composedPath()[0];
    if (!(target instanceof Element) || event.button !== 0) return;
    if (target.closest("input, label, .chip, .x, .mini-x, .hide, .stop, .rec-btn, .ghost, .off, .remember")) return;
    if (!target.closest(".card, .pill, .mini")) return;
    const startX = event.clientX, startY = event.clientY;
    const rect = hostEl.getBoundingClientRect();
    const origin = { top: rect.top, right: innerWidth - rect.right };
    dragMoved = false;
    const move = (e) => {
      const dx = e.clientX - startX, dy = e.clientY - startY;
      if (!dragMoved && Math.hypot(dx, dy) < 5) return;
      dragMoved = true;
      pos = { top: origin.top + dy, right: origin.right - dx };
      place();
    };
    const up = () => {
      removeEventListener("pointermove", move, true);
      removeEventListener("pointerup", up, true);
      if (dragMoved) {
        chrome.storage.local.set({ [POS_KEY]: pos }).catch(() => {});
        setTimeout(() => { dragMoved = false; }, 0); // swallow the click that ends a drag
      }
    };
    addEventListener("pointermove", move, true);
    addEventListener("pointerup", up, true);
  });
  root.innerHTML = `<style>${CSS()}</style><div class="wrap" hidden></div>`;
  const wrap = root.querySelector(".wrap");

  let view = "hidden"; // hidden | ask | mini | rec | ended
  let state = { projects: [], selected: null, event: null, remember: true, recording: null, error: null, busy: false };
  let dismissedFor = null;
  let miniClosedFor = null;   // the mini pill was closed on this meeting page
  let pillHiddenFor = null;   // the REC pill was hidden for this recording (its started_at)
  let collapseTimer = null;
  let tickTimer = null;

  function show(next) {
    view = next;
    if (!hostEl.isConnected) document.documentElement.appendChild(hostEl);
    wrap.hidden = next === "hidden";
    render();
  }

  function render() {
    clearInterval(tickTimer);
    if (view === "ask") wrap.innerHTML = askHTML();
    else if (view === "rec") { wrap.innerHTML = recHTML(); tickTimer = setInterval(updateClock, 1000); }
    else if (view === "ended") wrap.innerHTML = endedHTML();
    else if (view === "mini") wrap.innerHTML = miniHTML();
    else wrap.innerHTML = "";
    wire();
  }

  function esc(s) { return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c])); }

  function askHTML() {
    const ev = state.event;
    const title = ev?.title || site.title() || `${site.name} meeting`;
    const people = ev?.attendees?.length ? `${ev.attendees.length} ${ev.attendees.length === 1 ? "person" : "people"}` : "";
    const meta = [site.name, site.code(), people].filter(Boolean).map(esc).join('<span class="sep">/</span>');
    const chips = state.projects.map((p, i) => `
      <button class="chip ${p.path === state.selected ? "on" : ""}" data-path="${esc(p.path)}" style="--i:${i}">
        <span class="glyph">${esc(p.name.slice(0, 1).toUpperCase())}</span>${esc(p.name)}
      </button>`).join("");
    const guessed = ev?.project_path && ev.project_path === state.selected;
    return `
      <div class="card ask" role="dialog" aria-label="Record this meeting with Chitragupta">
        <div class="ring"></div><div class="scan"></div>
        <header>
          ${SIGIL}
          <span class="brand">CHITRAGUPTA</span>
          <span class="live"><i></i>MEETING DETECTED</span>
          <button class="x" data-act="dismiss" aria-label="Not now">${X}</button>
        </header>
        <h1>${esc(title)}</h1>
        <div class="meta">${meta}</div>
        <div class="label">Record into ${guessed ? '<span class="hint">matched from your calendar</span>' : ""}</div>
        <div class="chips" role="radiogroup">${chips || '<span class="empty">No projects yet. Add one in the Chitragupta app.</span>'}</div>
        ${ev?.id ? `<label class="remember"><input type="checkbox" ${state.remember ? "checked" : ""} data-act="remember"><span class="tick"></span>Use this project for this meeting from now on</label>` : ""}
        ${state.error ? `<div class="error">${esc(state.error)}</div>` : ""}
        <div class="actions">
          <button class="rec-btn" data-act="record" ${!state.selected || state.busy ? "disabled" : ""}>
            <span class="core"></span><span>${state.busy ? "Starting…" : "Record"}</span><kbd>↵</kbd>
          </button>
          <button class="ghost" data-act="dismiss">Not now<kbd>esc</kbd></button>
        </div>
        <button class="off" data-act="turnOff">Don't offer this · turn back on from the extension icon</button>
      </div>`;
  }

  // After "Not now": a small way back in, while you're in the call and nothing is recording.
  function miniHTML() {
    return `
      <div class="mini-wrap">
        <button class="mini" data-act="reopen" title="Record this meeting with Chitragupta (drag to move)">
          ${SIGIL}<span class="dot"></span><span>Record</span>
        </button>
        <button class="mini-x" data-act="closeMini" title="Hide for this meeting" aria-label="Hide for this meeting">${X}</button>
      </div>`;
  }

  function recHTML() {
    const r = state.recording || {};
    return `
      <div class="pill" role="status" aria-label="Chitragupta is recording">
        <span class="dot"></span>
        <span class="rec">REC</span>
        <span class="clock" data-clock>${clock(r.started_at)}</span>
        <span class="proj">${esc(r.project || "")}</span>
        <button class="stop" data-act="stop" title="Stop recording">${STOP}<span>Stop</span></button>
        <button class="hide" data-act="hidePill" title="Hide (keeps recording; Stop stays in the extension's menu)" aria-label="Hide, keep recording">${X}</button>
      </div>`;
  }

  function endedHTML() {
    const r = state.recording || {};
    return `
      <div class="card ended" role="alertdialog" aria-label="Meeting ended">
        <div class="ring"></div>
        <header>${SIGIL}<span class="brand">CHITRAGUPTA</span><button class="x" data-act="keep" aria-label="Keep recording">${X}</button></header>
        <h1>Looks like the call ended</h1>
        <div class="meta">Still recording ${esc(r.title || "")} · ${clock(r.started_at)}</div>
        <div class="actions">
          <button class="rec-btn stopper" data-act="stop">${STOP}<span>Stop recording</span><kbd>↵</kbd></button>
          <button class="ghost" data-act="keep">Keep going<kbd>esc</kbd></button>
        </div>
      </div>`;
  }

  function clock(iso) {
    const ms = iso ? Date.now() - Date.parse(iso) : 0;
    const s = Math.max(0, Math.floor(ms / 1000));
    const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = s % 60;
    return (h ? `${h}:` : "") + `${String(m).padStart(h ? 2 : 1, "0")}:${String(sec).padStart(2, "0")}`;
  }
  function updateClock() {
    const el = root.querySelector("[data-clock]");
    if (el) el.textContent = clock(state.recording?.started_at);
  }

  function wire() {
    root.querySelectorAll("[data-path]").forEach((b) => b.addEventListener("click", () => {
      state.selected = b.dataset.path; state.error = null; pickedByUser = true; render();
    }));
    root.querySelectorAll("[data-act]").forEach((el) => {
      const act = el.dataset.act;
      if (act === "remember") el.addEventListener("change", () => { state.remember = el.checked; });
      else el.addEventListener("click", () => actions[act]?.());
    });
    clearTimeout(collapseTimer);
    if (view === "ask") collapseTimer = setTimeout(() => { if (view === "ask" && !state.busy) actions.dismiss(); }, COLLAPSE_AFTER_MS);
  }

  const actions = {
    async record() {
      if (!state.selected || state.busy) return;
      state.busy = true; state.error = null; render();
      const ev = state.event;
      const reply = await ask({
        type: "record", project_path: state.selected,
        title: ev?.title || site.title() || `${site.name} meeting`,
        description: ev?.description || "", attendees: ev?.attendees || [],
        meet_code: site.code(), event_id: ev?.id || null, remember: state.remember && !!ev?.id,
      });
      if (!reply.ok) { state.busy = false; state.error = friendly(reply.error); render(); return; }
      // The app starts within a couple of seconds; wait for it to say so.
      for (let i = 0; i < 12; i++) {
        await sleep(700);
        const s = await ask({ type: "status" });
        if (s.ok && s.recording) { state.busy = false; state.recording = s.recording; show(pillOn ? "rec" : "hidden"); return; }
      }
      state.busy = false;
      state.error = "Chitragupta didn't start. Is the app running, and is the microphone allowed?";
      render();
    },
    dismiss() { dismissedFor = key(); show(inCallNow() && miniClosedFor !== key() ? "mini" : "hidden"); },
    async reopen() { if (dragMoved) return; if (await prepareAsk()) show("ask"); },
    async stop() {
      await ask({ type: "stop" });
      for (let i = 0; i < 8; i++) {
        await sleep(600);
        const s = await ask({ type: "status" });
        if (s.ok && !s.recording) { state.recording = null; show("hidden"); return; }
      }
    },
    keep() { show("rec"); },
    closeMini() { miniClosedFor = key(); show("hidden"); },
    hidePill() { pillHiddenFor = state.recording?.started_at || "hidden"; show("hidden"); },
    showPill() { pillHiddenFor = null; if (state.recording) show("rec"); },
    async turnOff() { await setChitraguptaSetting("card", false); enabled = false; actions.dismiss(); },
  };

  function friendly(error) {
    if (/not reachable|disconnected|native/i.test(error || "")) return "Can't reach Chitragupta on this Mac. Is the app installed and running?";
    return error || "Something went wrong";
  }
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  root.addEventListener("keydown", (e) => e.stopPropagation(), true);
  document.addEventListener("keydown", (e) => {
    if (view === "hidden" || e.isComposing) return;
    const typing = /^(INPUT|TEXTAREA)$/.test(document.activeElement?.tagName) || document.activeElement?.isContentEditable;
    if (e.key === "Escape") { e.preventDefault(); view === "ended" ? actions.keep() : view === "ask" && actions.dismiss(); }
    else if (e.key === "Enter" && !typing && (view === "ask" || view === "ended")) {
      e.preventDefault(); view === "ask" ? actions.record() : actions.stop();
    } else if ((e.key === "ArrowRight" || e.key === "ArrowLeft") && view === "ask" && !typing && state.projects.length) {
      const i = state.projects.findIndex((p) => p.path === state.selected);
      const n = (i + (e.key === "ArrowRight" ? 1 : state.projects.length - 1)) % state.projects.length;
      state.selected = state.projects[n].path; pickedByUser = true; render();
    }
  }, true);

  // ---- watching the page --------------------------------------------------------------------------------------
  const key = () => `${location.pathname}`;
  let wasInCall = false;
  let lastStatus = 0;

  async function refreshStatus() {
    lastStatus = Date.now();
    const s = await ask({ type: "status" });
    if (s.ok) state.recording = s.recording;
    return s.ok;
  }

  // Projects first (instant), so the card shows right away; the calendar event (title, attendees, project guess)
  // fills in when it arrives, unless the user has already picked a project.
  let pickedByUser = false;
  async function prepareAsk() {
    const projects = await ask({ type: "projects" });
    if (!projects.ok) return false; // Chitragupta isn't installed on this Mac: stay out of the way
    state.projects = projects.projects || [];
    state.event = null;
    state.selected = state.projects[0]?.path || null;
    state.remember = true;
    pickedByUser = false;
    if (site.code()) {
      ask({ type: "meeting", meet_code: site.code() }).then((meeting) => {
        if (!meeting.ok || !meeting.event || view !== "ask") return;
        state.event = meeting.event;
        if (!pickedByUser && state.projects.some((p) => p.path === meeting.event.project_path)) {
          state.selected = meeting.event.project_path;
          state.remember = false;
        }
        render();
      });
    }
    return true;
  }

  let enabled = true;
  let pillOn = true;
  chitraguptaSettings().then((s) => { enabled = s.card; pillOn = s.pill; });
  chrome.storage.onChanged.addListener((changes, area) => {
    if (area === "sync" && changes.settings) {
      const now = { ...CHITRAGUPTA_DEFAULTS, ...(changes.settings.newValue || {}) };
      enabled = now.card;
      pillOn = now.pill;
      if (!enabled && view === "ask") show("hidden");
      if (!pillOn && (view === "rec" || view === "ended")) show("hidden");
    }
  });

  const inCallNow = () => !!site.incall() || rtcLive();

  async function poll() {
    const code = site.code();
    const inCall = inCallNow();
    const joining = inCall || !!site.prejoin();
    if (Date.now() - lastStatus > STATUS_MS) await refreshStatus();
    const r = state.recording;
    const thisMeeting = r && (!r.meet_code || !code || r.meet_code === code);

    if (r && thisMeeting && pillOn && pillHiddenFor === r.started_at && wasInCall && !inCall) {
      pillHiddenFor = null; // the pill was hidden, but the end of the call is when Stop matters most
      show("ended");
    } else if (r && thisMeeting && (!pillOn || pillHiddenFor === r.started_at)) {
      if (view === "rec" || view === "ended" || view === "mini") show("hidden");
    } else if (r && thisMeeting) {
      if (wasInCall && !inCall && view === "rec") show("ended");
      else if (view === "hidden" || view === "ask" || view === "mini") show("rec");
    } else if (r && view === "mini") {
      show("hidden"); // recording some other meeting
    } else if (!r && (view === "rec" || view === "ended")) {
      show(enabled && inCall && miniClosedFor !== key() ? "mini" : "hidden");
    } else if (view === "mini" && (!inCall || !enabled)) {
      show("hidden");
    } else if (enabled && !r && inCall && view === "hidden" && dismissedFor === key() && miniClosedFor !== key()) {
      show("mini");
    } else if (enabled && !r && joining && view === "hidden" && dismissedFor !== key() && (site.code() || inCall)) {
      dismissedFor = key(); // ask once per meeting page, whatever the answer
      if (await prepareAsk()) show("ask");
    }
    wasInCall = inCall;
    reportMute(r && thisMeeting);
  }

  // While Chitragupta records this meeting, tell it when you mute and unmute here: your mic is left out of the
  // transcript while you're muted (the audio itself is kept).
  let lastMuted = null;
  function reportMute(recordingHere) {
    if (!recordingHere) { lastMuted = null; return; }
    const muted = site.muted ? site.muted() : null;
    if (muted === null || muted === lastMuted) return;
    lastMuted = muted;
    ask({ type: "mute", t: Date.now(), muted, meet_code: site.code(), site: site.name });
  }

  // ---- look ---------------------------------------------------------------------------------------------------
  const SIGIL = `<img class="sigil" alt="" src="${chrome.runtime.getURL("icons/icon-48.png")}">`;
  const X = `<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M4 4l8 8M12 4l-8 8" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/></svg>`;
  const STOP = `<svg viewBox="0 0 16 16" aria-hidden="true"><rect x="4" y="4" width="8" height="8" rx="1.6" fill="currentColor"/></svg>`;

  function CSS() {
    return `
    :host { all: initial; }
    * { box-sizing: border-box; }
    .wrap { font: 13px/1.4 -apple-system, BlinkMacSystemFont, "SF Pro Text", "Inter", system-ui, sans-serif; color: #e9ebf5;
      -webkit-font-smoothing: antialiased; }
    .wrap[hidden] { display: none; }
    button { font: inherit; color: inherit; background: none; border: 0; cursor: pointer; }
    kbd { font: 600 9.5px/1 "SF Mono", ui-monospace, Menlo, monospace; letter-spacing: .04em; padding: 3px 5px; border-radius: 5px;
      background: rgba(255,255,255,.08); color: rgba(233,235,245,.6); margin-left: 8px; }

    .card { position: relative; width: min(348px, calc(100vw - 36px)); padding: 16px 16px 14px; border-radius: 20px; overflow: hidden;
      background: radial-gradient(120% 90% at 100% 0%, rgba(139,123,255,.20), transparent 55%),
                  radial-gradient(90% 70% at 0% 100%, rgba(244,197,107,.14), transparent 60%),
                  rgba(12,13,22,.78);
      backdrop-filter: blur(26px) saturate(170%); -webkit-backdrop-filter: blur(26px) saturate(170%);
      box-shadow: 0 24px 60px -18px rgba(0,0,0,.65), 0 0 0 1px rgba(255,255,255,.06) inset, 0 0 42px -10px rgba(139,123,255,.45);
      animation: enter .55s cubic-bezier(.2,.9,.25,1.15) both; }
    .ring { position: absolute; inset: 0; border-radius: inherit; padding: 1px; pointer-events: none; overflow: hidden;
      -webkit-mask: linear-gradient(#000 0 0) content-box, linear-gradient(#000 0 0); -webkit-mask-composite: xor; mask-composite: exclude; }
    .ring::before { content: ""; position: absolute; inset: -60%;
      background: conic-gradient(transparent 0 55%, rgba(244,197,107,.95) 68%, rgba(139,123,255,1) 80%, transparent 92%);
      animation: spin 5.5s linear infinite; }
    .scan { position: absolute; left: 0; right: 0; top: -40%; height: 40%; pointer-events: none;
      background: linear-gradient(180deg, transparent, rgba(139,123,255,.10), transparent); animation: scan 2.4s ease-out .2s 1 both; }
    @keyframes spin { to { transform: rotate(360deg); } }
    @keyframes enter { from { opacity: 0; transform: translateY(-10px) scale(.96); filter: blur(6px); } to { opacity: 1; transform: none; filter: none; } }
    @keyframes scan { to { top: 110%; } }

    header { display: flex; align-items: center; gap: 8px; margin-bottom: 12px; }
    .sigil { width: 22px; height: 22px; filter: drop-shadow(0 0 6px rgba(244,197,107,.35)); }
    .brand { font: 700 10.5px/1 "SF Mono", ui-monospace, Menlo, monospace; letter-spacing: .26em; color: rgba(233,235,245,.92);
      margin-right: auto; }
    .live { display: inline-flex; align-items: center; gap: 6px; font: 600 9px/1 "SF Mono", ui-monospace, monospace;
      letter-spacing: .14em; color: #9fe7c4; padding: 4px 7px; border-radius: 999px; background: rgba(80,220,160,.10);
      box-shadow: 0 0 0 1px rgba(80,220,160,.22) inset; }
    .live i { width: 6px; height: 6px; border-radius: 50%; background: #50dca0; box-shadow: 0 0 8px #50dca0; animation: pulse 1.6s ease-in-out infinite; }
    .x { width: 26px; height: 26px; display: grid; place-items: center; border-radius: 8px; color: rgba(233,235,245,.55); margin-left: 2px; }
    .x:hover { background: rgba(255,255,255,.08); color: #fff; }
    .x svg { width: 14px; height: 14px; }

    h1 { margin: 0 0 4px; font-size: 17px; font-weight: 650; letter-spacing: -.01em; line-height: 1.25; color: #fff;
      display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
    .meta { font: 500 11px/1.4 "SF Mono", ui-monospace, monospace; color: rgba(233,235,245,.5); letter-spacing: .02em; }
    .sep { margin: 0 6px; opacity: .4; }
    .label { margin: 14px 0 8px; font: 600 9.5px/1 "SF Mono", ui-monospace, monospace; letter-spacing: .18em; text-transform: uppercase;
      color: rgba(233,235,245,.45); display: flex; justify-content: space-between; }
    .hint { letter-spacing: .06em; text-transform: none; color: #f4c56b; }

    .chips { display: flex; flex-wrap: wrap; gap: 6px; max-height: 112px; overflow: auto; padding: 1px; }
    .chip { display: inline-flex; align-items: center; gap: 7px; padding: 6px 11px 6px 6px; border-radius: 11px;
      background: rgba(255,255,255,.05); box-shadow: 0 0 0 1px rgba(255,255,255,.08) inset; color: rgba(233,235,245,.82);
      font-weight: 550; transition: all .18s ease; animation: chip .4s cubic-bezier(.2,.9,.25,1.1) both; animation-delay: calc(var(--i) * 40ms + .15s); }
    .chip:hover { background: rgba(255,255,255,.09); color: #fff; }
    .chip .glyph { width: 20px; height: 20px; border-radius: 7px; display: grid; place-items: center; font: 700 10px/1 "SF Mono", monospace;
      background: rgba(255,255,255,.08); color: rgba(233,235,245,.7); }
    .chip.on { color: #fff; background: linear-gradient(135deg, rgba(244,197,107,.22), rgba(139,123,255,.22));
      box-shadow: 0 0 0 1px rgba(244,197,107,.65) inset, 0 0 18px -4px rgba(244,197,107,.55); }
    .chip.on .glyph { background: linear-gradient(135deg, #f4c56b, #b59cff); color: #16131f; }
    @keyframes chip { from { opacity: 0; transform: translateY(4px); } to { opacity: 1; transform: none; } }
    .empty { color: rgba(233,235,245,.5); font-size: 12px; }

    .remember { display: flex; align-items: center; gap: 8px; margin-top: 10px; font-size: 11.5px; color: rgba(233,235,245,.62); cursor: pointer; }
    .remember input { position: absolute; opacity: 0; pointer-events: none; }
    .tick { width: 15px; height: 15px; border-radius: 5px; box-shadow: 0 0 0 1px rgba(255,255,255,.22) inset; display: grid; place-items: center; transition: all .15s; }
    .remember input:checked + .tick { background: linear-gradient(135deg, #f4c56b, #b59cff); box-shadow: none; }
    .remember input:checked + .tick::after { content: ""; width: 7px; height: 4px; border: 2px solid #16131f; border-top: 0; border-right: 0; transform: rotate(-45deg) translate(1px,-1px); }
    .remember input:focus-visible + .tick { outline: 2px solid #8b7bff; outline-offset: 2px; }

    .error { margin-top: 10px; padding: 8px 10px; border-radius: 10px; font-size: 12px; color: #ffc9b8; background: rgba(255,110,80,.10);
      box-shadow: 0 0 0 1px rgba(255,110,80,.25) inset; }

    .actions { display: flex; gap: 8px; margin-top: 14px; }
    .rec-btn { flex: 1; display: inline-flex; align-items: center; justify-content: center; gap: 9px; height: 40px; border-radius: 12px;
      font-weight: 650; font-size: 13.5px; color: #fff; position: relative; overflow: hidden;
      background: linear-gradient(180deg, rgba(255,86,86,.95), rgba(214,38,60,.95));
      box-shadow: 0 10px 26px -10px rgba(255,60,80,.8), 0 0 0 1px rgba(255,255,255,.18) inset; transition: transform .12s ease, filter .2s; }
    .rec-btn:hover { filter: brightness(1.08); }
    .rec-btn:active { transform: scale(.98); }
    .rec-btn:disabled { filter: grayscale(.7) brightness(.7); cursor: default; }
    .rec-btn kbd { background: rgba(0,0,0,.18); color: rgba(255,255,255,.8); }
    .rec-btn .core { width: 10px; height: 10px; border-radius: 50%; background: #fff; box-shadow: 0 0 0 0 rgba(255,255,255,.7); animation: ripple 1.8s ease-out infinite; }
    .rec-btn::after { content: ""; position: absolute; inset: 0; background: linear-gradient(110deg, transparent 30%, rgba(255,255,255,.22) 50%, transparent 70%);
      transform: translateX(-100%); animation: sheen 3.2s ease-in-out 1s infinite; }
    .rec-btn.stopper { background: linear-gradient(180deg, rgba(60,62,80,.95), rgba(36,38,52,.95)); box-shadow: 0 0 0 1px rgba(255,255,255,.14) inset; }
    .rec-btn svg, .stop svg { width: 12px; height: 12px; }
    .ghost { height: 40px; padding: 0 12px; border-radius: 12px; color: rgba(233,235,245,.7); box-shadow: 0 0 0 1px rgba(255,255,255,.1) inset; }
    .ghost:hover { background: rgba(255,255,255,.06); color: #fff; }
    button:focus-visible { outline: 2px solid #8b7bff; outline-offset: 2px; }
    @keyframes ripple { 0% { box-shadow: 0 0 0 0 rgba(255,255,255,.65); } 100% { box-shadow: 0 0 0 9px rgba(255,255,255,0); } }
    @keyframes sheen { 0%, 60% { transform: translateX(-100%); } 100% { transform: translateX(100%); } }
    @keyframes pulse { 50% { opacity: .35; } }

    .pill { display: inline-flex; align-items: center; gap: 9px; height: 38px; padding: 0 6px 0 14px; border-radius: 999px;
      background: rgba(12,13,22,.82); backdrop-filter: blur(22px) saturate(170%); -webkit-backdrop-filter: blur(22px) saturate(170%);
      box-shadow: 0 14px 34px -14px rgba(0,0,0,.7), 0 0 0 1px rgba(255,90,90,.35) inset, 0 0 26px -8px rgba(255,70,90,.6);
      animation: enter .45s cubic-bezier(.2,.9,.25,1.15) both; }
    .pill .dot { width: 9px; height: 9px; border-radius: 50%; background: #ff4d5e; box-shadow: 0 0 10px #ff4d5e; animation: pulse 1.2s ease-in-out infinite; }
    .pill .rec { font: 700 10px/1 "SF Mono", ui-monospace, monospace; letter-spacing: .2em; color: #ff8a95; }
    .pill .clock { font: 600 12.5px/1 "SF Mono", ui-monospace, monospace; font-variant-numeric: tabular-nums; color: #fff; }
    .pill .proj { max-width: 140px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: 12px; color: rgba(233,235,245,.6);
      padding-left: 9px; border-left: 1px solid rgba(255,255,255,.12); }
    .stop { display: inline-flex; align-items: center; gap: 0; height: 28px; padding: 0 8px; border-radius: 999px; color: rgba(233,235,245,.8);
      background: rgba(255,255,255,.07); transition: all .2s ease; }
    .stop span { max-width: 0; overflow: hidden; white-space: nowrap; transition: max-width .25s ease, margin .25s ease; font-weight: 600; font-size: 12px; }
    .pill:hover .stop span, .stop:focus-visible span { max-width: 40px; margin-left: 6px; }
    .stop:hover { background: rgba(255,77,94,.22); color: #fff; }

    .off { display: block; width: 100%; margin-top: 10px; padding: 2px 0 0; text-align: center; font-size: 10.5px;
      color: rgba(233,235,245,.38); letter-spacing: .01em; }
    .off:hover { color: rgba(233,235,245,.75); text-decoration: underline; }
    .mini { display: inline-flex; align-items: center; gap: 7px; height: 32px; padding: 0 12px 0 7px; border-radius: 999px;
      background: rgba(12,13,22,.72); backdrop-filter: blur(18px) saturate(160%); -webkit-backdrop-filter: blur(18px) saturate(160%);
      box-shadow: 0 10px 26px -12px rgba(0,0,0,.7), 0 0 0 1px rgba(255,255,255,.1) inset; color: rgba(233,235,245,.85);
      font-weight: 600; font-size: 12px; opacity: .72; transition: opacity .2s, box-shadow .2s, transform .15s;
      animation: enter .4s cubic-bezier(.2,.9,.25,1.15) both; }
    .mini:hover { opacity: 1; box-shadow: 0 10px 26px -12px rgba(0,0,0,.7), 0 0 0 1px rgba(255,90,90,.45) inset, 0 0 22px -6px rgba(255,70,90,.55); }
    .mini:active { transform: scale(.97); }
    .mini .sigil { width: 18px; height: 18px; }
    .mini .dot { width: 7px; height: 7px; border-radius: 50%; background: #ff4d5e; box-shadow: 0 0 8px #ff4d5e; }
    .card header, .pill, .mini { cursor: grab; }
    .card header .x, .pill button { cursor: pointer; }
    .mini-wrap { display: inline-flex; align-items: center; gap: 4px; }
    .mini-x, .hide { width: 22px; height: 22px; display: grid; place-items: center; border-radius: 50%;
      color: rgba(233,235,245,.55); opacity: 0; transition: opacity .2s, background .2s; }
    .mini-x { background: rgba(12,13,22,.72); box-shadow: 0 0 0 1px rgba(255,255,255,.1) inset; }
    .mini-wrap:hover .mini-x, .pill:hover .hide, .mini-x:focus-visible, .hide:focus-visible { opacity: 1; }
    .mini-x:hover, .hide:hover { color: #fff; background: rgba(255,255,255,.14); }
    .mini-x svg, .hide svg { width: 11px; height: 11px; }
    @media (prefers-reduced-motion: reduce) { *, *::before, *::after { animation: none !important; transition: none !important; } }
    `;
  }

  // The extension's popup asks: are you in a meeting here, is it recording? And can open the card.
  chrome.runtime.onMessage.addListener((message, _sender, reply) => {
    if (message?.type === "tab-state") {
      reply({ site: site.name, inCall: inCallNow(), recording: state.recording, title: state.event?.title || site.title() });
    } else if (message?.type === "show-pill") {
      actions.showPill();
      reply({ ok: true });
    } else if (message?.type === "open-card") {
      (async () => {
        if (state.recording) return reply({ ok: false, error: "already recording" });
        const ok = await prepareAsk();
        if (ok) show("ask");
        reply({ ok });
      })();
      return true;
    }
    return false;
  });

  setInterval(poll, POLL_MS);
  poll();
})();
