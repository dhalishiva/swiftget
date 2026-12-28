'use strict';
(() => {
  if (chrome.extension.inIncognitoContext) return;
  const overlays = new Map();
  let enabled = false;
  let capture = false;
  // Explicit same-origin download links can be reviewed before even the
  // browser issues a request. Server-directed downloads use the worker.
  window.addEventListener('click', event => {
    if (!capture || !event.isTrusted || !event.cancelable || event.defaultPrevented ||
        event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    const link = event.composedPath().find(el => el instanceof HTMLAnchorElement &&
      el.hasAttribute('download') && el.hasAttribute('href'));
    if (!link || !/^https?:$/.test(link.protocol) || link.origin !== location.origin ||
        link.username || link.password || !chrome.runtime.id) return;
    const url = link.href;
    try {
      chrome.runtime.sendMessage({action:'reviewLink', url, filename:link.download}, () => {
        void chrome.runtime.lastError;
      });
      event.preventDefault();
    } catch (_) { /* Extension was reloaded. Let Chrome handle this click. */ }
  });
  let scheduled = false;
  function mount(video) {
    const host = document.createElement('div');
    host.setAttribute('data-swiftget-player', '');
    host.style.cssText = 'all:initial!important;position:fixed!important;z-index:2147483647!important;pointer-events:none!important;width:0!important;height:0!important';
    const root = host.attachShadow({mode: 'closed'});
    const style = document.createElement('style');
    style.textContent = `
      button { all:initial; display:flex; align-items:center; gap:7px; box-sizing:border-box;
        width:max-content; max-width:205px; padding:9px 13px; border-radius:9px;
        border:1px solid #ffffff36; box-shadow:0 2px 8px #0004; cursor:pointer;
        background:#34336def; color:white; font:600 13px/1.35 system-ui,sans-serif;
        pointer-events:auto; transform:translateX(-100%); direction:ltr }
      button::before { content:"↓"; font:bold 19px/1 sans-serif; color:#79ffdc }
      button:hover, button:focus-visible { background:#504cdc; outline:2px solid #bebdff }
      button:disabled { cursor:default; background:#135e54 }
      button.error { background:#922740 }`;
    const button = document.createElement('button');
    button.type = 'button';
    button.textContent = 'Download video';
    button.title = 'Download this video with SwiftGet';
    root.append(style, button);
    button.addEventListener('click', event => {
      event.preventDefault();
      event.stopPropagation();
      if (!event.isTrusted || button.disabled || !enabled) return;
      button.disabled = true;
      button.textContent = 'Sending…';
      const finish = error => {
        button.textContent = error || 'Review in SwiftGet';
        button.classList.toggle('error', !!error);
        setTimeout(() => {
          button.disabled = false;
          button.textContent = 'Download video';
          button.classList.remove('error');
        }, error ? 4600 : 2200);
      };
      if (video.mediaKeys) return finish('Protected video');
      try {
        chrome.runtime.sendMessage({action:'player', title:document.title.replace(/ - YouTube$/, ''), source:video.currentSrc || video.src || ''}, reply => {
          if (chrome.runtime.lastError || !reply) return finish('Reload this tab');
          finish(reply.ok ? '' : reply.error || 'Could not send video');
        });
      } catch (_) { finish('Reload this tab'); }
    });
    overlays.set(video, host);
    return host;
  }
  function layout() {
    scheduled = false;
    const visible = new Set();
    if (enabled && !document.hidden && document.documentElement) {
      for (const video of document.querySelectorAll('video')) {
        const r = video.getBoundingClientRect();
        if (r.width < 185 || r.height < 105 || r.bottom < 58 || r.right < 100 ||
            r.left >= innerWidth || r.top >= innerHeight - 30 ||
            (!video.currentSrc && !video.src && !video.srcObject && !video.querySelector('source'))) continue;
        const css = getComputedStyle(video);
        if (css.visibility !== 'visible' || css.opacity === '0') continue;
        const fullscreen = document.fullscreenElement;
        if (fullscreen && (!fullscreen.contains(video) || fullscreen === video)) continue;
        const parent = fullscreen || document.documentElement;
        const host = overlays.get(video) || mount(video);
        if (host.parentNode !== parent) parent.appendChild(host);
        host.style.setProperty('left', Math.min(r.right - 12, innerWidth - 12) + 'px', 'important');
        host.style.setProperty('top', (r.top + 12) + 'px', 'important');
        visible.add(video);
      }
    }
    for (const [video, host] of overlays) {
      if (!visible.has(video)) {
        host.remove();
        overlays.delete(video);
      }
    }
  }
  function schedule() {
    if (enabled && !scheduled) {
      scheduled = true;
      requestAnimationFrame(layout);
    }
  }
  chrome.storage.local.get({showVideo: true, autoCapture: true}, prefs => {
    capture = prefs.autoCapture;
    enabled = prefs.showVideo;
    schedule();
  });
  chrome.storage.onChanged.addListener((changes, area) => {
    if (area === 'local' && changes.autoCapture) capture = changes.autoCapture.newValue !== false;
    if (area === 'local' && changes.showVideo) {
      enabled = changes.showVideo.newValue !== false;
      layout();
    }
  });
  for (const event of ['play', 'loadedmetadata', 'scroll', 'resize', 'fullscreenchange', 'visibilitychange']) {
    window.addEventListener(event, schedule, {capture:true, passive:true});
  }
  // Handle single-page navigation, replaced players and layout shifts.
  const scan = setInterval(() => {
    if (!chrome.runtime.id) {
      enabled = false;
      clearInterval(scan);
      layout();
    } else if (enabled && !document.hidden) schedule();
  }, 900);
})();
