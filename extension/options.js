const DEFAULT_HELPER = 'http://127.0.0.1:8799';
const input = document.getElementById('helper');
const msg = document.getElementById('msg');

function show(text, cls) {
  msg.textContent = text;
  msg.className = cls || '';
}

chrome.storage.sync.get({ helper: DEFAULT_HELPER }).then(({ helper }) => (input.value = helper));

document.getElementById('save').addEventListener('click', async () => {
  let url;
  try {
    url = new URL(input.value.trim() || DEFAULT_HELPER);
    if (url.protocol !== 'http:') throw new Error('use http://');
  } catch (e) {
    return show('Enter a URL like http://192.168.1.50:8799', 'err');
  }
  const base = url.origin;
  // Hosts other than localhost need an explicit grant (Chrome asks once).
  if (!['127.0.0.1', 'localhost'].includes(url.hostname)) {
    const granted = await chrome.permissions.request({ origins: [`http://${url.hostname}/*`] });
    if (!granted) return show('Permission denied - TubeQueue needs access to that address to reach the helper.', 'err');
  }
  await chrome.storage.sync.set({ helper: base });
  input.value = base;
  show('Saved. Testing…');
  const s = await chrome.runtime.sendMessage({ type: 'status' });
  if (!s?.ok) return show(`Saved, but the helper did not answer:\n${s?.error || 'unknown error'}`, 'err');
  show(
    s.connected
      ? `✔ Helper ${s.version || ''} is up and connected to the TV at ${s.tv_ip}.`
      : `Helper is up, but the TV is not reachable:\n${s.error || ''}`,
    s.connected ? 'ok' : 'err',
  );
});
