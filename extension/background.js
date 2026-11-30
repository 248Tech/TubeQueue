// Relays send requests from the YouTube page to the TubeQueue helper.
// Done here (not in the content script) because an extension service worker with host
// permission can reach the helper (localhost or a LAN host) without CORS / private-network blocks.

const DEFAULT_HELPER = 'http://127.0.0.1:8799';

async function helperUrl() {
  const { helper } = await chrome.storage.sync.get({ helper: DEFAULT_HELPER });
  return (helper || DEFAULT_HELPER).replace(/\/+$/, '');
}

async function callHelper(path, init = {}) {
  const base = await helperUrl();
  try {
    const res = await fetch(base + path, {
      ...init,
      headers: { 'Content-Type': 'application/json', 'X-TubeQueue': '1', ...(init.headers || {}) },
    });
    return await res.json().catch(() => ({ ok: false, error: `HTTP ${res.status}` }));
  } catch (e) {
    return {
      ok: false,
      error: `Can't reach the TubeQueue helper at ${base}. Is it running? (Set the address in the extension's options.)`,
    };
  }
}

chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  if (msg?.type === 'send') {
    callHelper('/send', {
      method: 'POST',
      body: JSON.stringify({ videoId: msg.videoId, t: Math.floor(msg.t || 0) }),
    }).then(sendResponse);
    return true; // async response
  }
  if (msg?.type === 'status') {
    callHelper('/status').then(sendResponse);
    return true;
  }
  return false;
});

// Toolbar button and Alt+Shift+T: ask the page to send (so it can show feedback).
function triggerInTab(tab) {
  if (!tab?.id || !/^https:\/\/www\.youtube\.com\//.test(tab.url || '')) return;
  chrome.tabs.sendMessage(tab.id, { type: 'trigger' }).catch(() => {});
}

chrome.action.onClicked.addListener(triggerInTab);
chrome.commands.onCommand.addListener(async (command, tab) => {
  if (command !== 'send-to-tv') return;
  if (!tab) [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  triggerInTab(tab);
});

// First install: open the options page so the helper address can be set.
chrome.runtime.onInstalled.addListener(({ reason }) => {
  if (reason === 'install') chrome.runtime.openOptionsPage();
});
