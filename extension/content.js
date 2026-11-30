// Injects a "Send to TV" button into the YouTube player and handles sends.
(() => {
  const BTN_ID = 'tubequeue-btn';
  const TV_PATHS = [
    'M21 3H3c-1.1 0-2 .9-2 2v12c0 1.1.9 2 2 2h5v2h8v-2h5c1.1 0 1.99-.9 1.99-2L23 5c0-1.1-.9-2-2-2zm0 14H3V5h18v12z',
    'M10 8.5v5l4.5-2.5z',
  ];

  // Built with DOM APIs: YouTube enforces Trusted Types, so innerHTML would throw.
  function tvIcon() {
    const NS = 'http://www.w3.org/2000/svg';
    const svg = document.createElementNS(NS, 'svg');
    svg.setAttribute('viewBox', '0 0 24 24');
    svg.setAttribute('width', '100%');
    svg.setAttribute('height', '100%');
    svg.setAttribute('aria-hidden', 'true');
    for (const d of TV_PATHS) {
      const p = document.createElementNS(NS, 'path');
      p.setAttribute('fill', 'currentColor');
      p.setAttribute('d', d);
      svg.appendChild(p);
    }
    return svg;
  }

  function getVideoId() {
    const u = new URL(location.href);
    if (u.pathname === '/watch') return u.searchParams.get('v');
    const m = u.pathname.match(/^\/(?:shorts|live|embed)\/([A-Za-z0-9_-]{11})/);
    return m ? m[1] : null;
  }

  function getVideo() {
    return (
      document.querySelector('#shorts-player video') ||
      document.querySelector('#movie_player video') ||
      document.querySelector('video')
    );
  }

  function toast(text, isError) {
    let el = document.getElementById('tubequeue-toast');
    if (!el) {
      el = document.createElement('div');
      el.id = 'tubequeue-toast';
      document.body.appendChild(el);
    }
    el.textContent = text;
    el.classList.toggle('tubequeue-error', !!isError);
    el.classList.add('tubequeue-show');
    clearTimeout(el._hide);
    el._hide = setTimeout(() => el.classList.remove('tubequeue-show'), isError ? 7000 : 3000);
  }

  let busy = false;
  async function send() {
    if (busy) return;
    const videoId = getVideoId();
    if (!videoId) return toast('Open a YouTube video first.', true);
    const video = getVideo();
    const t = video ? video.currentTime : 0;
    busy = true;
    toast('Sending to TV…');
    try {
      const res = await chrome.runtime.sendMessage({ type: 'send', videoId, t });
      if (res?.ok) {
        if (video && !video.paused) video.pause();
        toast('▶ Playing on TV');
      } else {
        toast('Send to TV failed: ' + (res?.error || 'unknown error'), true);
      }
    } catch (e) {
      toast('Send to TV failed: TubeQueue was updated or reloaded — refresh this page.', true);
    } finally {
      busy = false;
    }
  }

  function injectButton() {
    if (document.getElementById(BTN_ID)) return;
    const controls = document.querySelector('#movie_player .ytp-right-controls');
    if (!controls) return;
    const btn = document.createElement('button');
    btn.id = BTN_ID;
    btn.className = 'ytp-button';
    btn.title = 'Send to TV (Alt+Shift+T)';
    btn.setAttribute('aria-label', 'Send to TV');
    btn.appendChild(tvIcon());
    btn.addEventListener('click', (e) => {
      e.stopPropagation();
      send();
    });
    controls.prepend(btn);
  }

  chrome.runtime.onMessage.addListener((msg) => {
    if (msg?.type === 'trigger') send();
  });

  // YouTube is a single-page app: re-inject after navigation and player rebuilds.
  document.addEventListener('yt-navigate-finish', injectButton);
  setInterval(injectButton, 1500);
  injectButton();
})();
