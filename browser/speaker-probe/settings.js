// Shared settings (chrome.storage.sync): both features are on unless the user turns them off in the popup.
var CHITRAGUPTA_DEFAULTS = { card: true, pill: true, probe: true };

async function chitraguptaSettings() {
  try {
    const { settings } = await chrome.storage.sync.get("settings");
    return { ...CHITRAGUPTA_DEFAULTS, ...(settings || {}) };
  } catch {
    return { ...CHITRAGUPTA_DEFAULTS };
  }
}

async function setChitraguptaSetting(key, value) {
  const current = await chitraguptaSettings();
  await chrome.storage.sync.set({ settings: { ...current, [key]: value } });
}
