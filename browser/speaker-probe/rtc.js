// Runs in the page itself (not the extension's isolated world) so it can see the meeting's RTCPeerConnections.
// Every 100 ms it reads, for each incoming audio stream, the sources the browser reports with their voice level:
// the stream's own source (SSRC) and the original speakers mixed or forwarded into it (CSRC). Meet and Teams tag
// forwarded audio with the speaker's source, so this says who is talking without captions. Levels are handed to
// probe.js, which stores them with the rest of the log.

(() => {
  const POLL_MS = 100;
  const MIN_LEVEL = 0.01;
  const connections = new Set();
  const Native = window.RTCPeerConnection;
  if (!Native || Native.__chitraguptaProbe) return;

  class Probed extends Native {
    constructor(...args) {
      super(...args);
      connections.add(this);
      this.addEventListener("connectionstatechange", () => {
        if (this.connectionState === "closed") connections.delete(this);
      });
    }
  }
  Probed.__chitraguptaProbe = true;
  window.RTCPeerConnection = Probed;
  window.webkitRTCPeerConnection = Probed;

  function sample() {
    const levels = [];
    connections.forEach((pc, index) => {
      for (const receiver of pc.getReceivers()) {
        if (receiver.track?.kind !== "audio") continue;
        const stream = receiver.track.id.slice(0, 12);
        for (const s of receiver.getSynchronizationSources?.() || []) {
          if (s.audioLevel >= MIN_LEVEL) levels.push({ pc: index, stream, kind: "ssrc", id: s.source, level: +s.audioLevel.toFixed(3) });
        }
        for (const c of receiver.getContributingSources?.() || []) {
          if (c.audioLevel >= MIN_LEVEL) levels.push({ pc: index, stream, kind: "csrc", id: c.source, level: +c.audioLevel.toFixed(3) });
        }
      }
    });
    if (levels.length) window.postMessage({ __chitraguptaRtc: true, t: Date.now(), levels }, "*");
  }

  // Once a second: is a call connected? Works the same on Meet, Teams and Zoom, whatever their buttons look like.
  function callState() {
    let live = 0;
    connections.forEach((pc) => {
      const connected = pc.connectionState === "connected" || ["connected", "completed"].includes(pc.iceConnectionState);
      const audio = pc.getReceivers().some((r) => r.track?.kind === "audio" && r.track.readyState === "live")
        || pc.getSenders().some((s) => s.track?.kind === "audio" && s.track.readyState === "live");
      if (connected && audio) live++;
    });
    window.postMessage({ __chitraguptaCall: true, live, total: connections.size }, "*");
  }

  setInterval(sample, POLL_MS);
  setInterval(callState, 1000);
})();
