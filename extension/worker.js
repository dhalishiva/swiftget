'use strict';
const HOST = 'io.swiftget.bridge';

function webURL(value) {
  try {
    const url = new URL(value);
    return /^https?:$/.test(url.protocol) && !url.username && !url.password;
  } catch (_) {
    return false;
  }
}

function feedback(error) {
  chrome.storage.local.set({lastError: error || ''});
  chrome.action.setBadgeBackgroundColor({color: error ? '#c43149' : '#167a6b'});
  chrome.action.setBadgeText({text: error ? '!' : 'OK'});
  chrome.action.setTitle({title: error || 'Review in SwiftGet'});
  setTimeout(() => chrome.action.setBadgeText({text: ''}), 3500);
}

function reviewLink(url, fields, complete) {
  if (!webURL(url)) {
    complete('Choose a direct HTTP or HTTPS file link.');
    return;
  }
  chrome.runtime.sendNativeMessage(HOST, {action: 'review', url, ...fields}, reply => {
    const problem = chrome.runtime.lastError;
    complete(problem ? 'Cannot reach SwiftGet. Check the desktop installation.' :
      (reply && reply.ok ? '' : (reply && reply.error) || 'Could not open the download dialog.'));
  });
}

chrome.runtime.onInstalled.addListener(() => {
  chrome.contextMenus.removeAll(() => {
    chrome.contextMenus.create({
      id: 'send', title: 'Download with SwiftGet',
      contexts: ['link', 'video', 'audio', 'image'],
      targetUrlPatterns: ['http://*/*', 'https://*/*']
    });
  });
});

chrome.contextMenus.onClicked.addListener(info => {
  if (info.menuItemId === 'send') reviewLink(info.linkUrl || info.srcUrl, {}, feedback);
});

// Hold Chrome's final filename decision so even a tiny download cannot finish
// between an asynchronous preference lookup and the native acknowledgement.
chrome.downloads.onDeterminingFilename.addListener((item, suggest) => {
  const url = item.finalUrl || item.url;
  if (item.incognito || item.byExtensionId || item.paused || item.state !== 'in_progress' ||
      item.danger !== 'safe' || !webURL(url)) {
    suggest();
    return;
  }
  let finished = false;
  const release = () => {
    if (finished) return;
    finished = true;
    clearTimeout(timer);
    suggest();
  };
  // Once capture is enabled, closing the desktop dialog must not cause
  // Chrome to restart the transfer. Cancel before waiting for user input.
  const cancel = error => {
    if (finished) return;
    clearTimeout(timer);
    chrome.downloads.cancel(item.id, () => {
      feedback(chrome.runtime.lastError ? 'Check the original download in Chrome.' : error);
      release();
    });
  };
  const timer = setTimeout(() => cancel('SwiftGet did not respond. Try the link again.'), 15000);
  chrome.storage.local.get({autoCapture: true}, prefs => {
    if (finished) return;
    if (chrome.runtime.lastError || !prefs || !prefs.autoCapture) return release();
    const filename = (item.filename || '').split(/[\\/]/).pop();
    reviewLink(url, {automatic: true, filename}, cancel);
  });
  return true;
});

function videoTarget(page, src) {
  const url = new URL(page);
  const youtube = /(^|\.)(youtube\.com|youtube-nocookie\.com|youtu\.be)$/.test(url.hostname);
  if (youtube) {
    const match = url.pathname.match(/^\/(?:embed|shorts|live)\/([\w-]+)/);
    const id = match ? match[1] : url.hostname === 'youtu.be' ?
      url.pathname.slice(1) : url.searchParams.get('v');
    if (id && /^[\w-]{11}$/.test(id)) {
      return {url: 'https://www.youtube.com/watch?v=' + id, video: true};
    }
    return {url: page, video: true};
  }
  if (webURL(src)) {
    return {url: src, video: /\.(m3u8|mpd)(?:$|[?#])/i.test(src)};
  }
  // MediaSource object URLs are local to Chrome. Resolve the containing
  // page in the desktop video helper instead of saving a blob URL or HTML.
  return {url: page, video: true};
}

chrome.runtime.onMessage.addListener((msg, sender, respond) => {
  if (!msg || sender.id !== chrome.runtime.id ||
      !sender.tab || sender.tab.incognito || !webURL(sender.url)) return;
  if (msg.action === 'reviewLink') {
    if (!webURL(msg.url) || new URL(msg.url).origin !== new URL(sender.url).origin) return;
    const filename = typeof msg.filename === 'string' ? msg.filename.split(/[\\/]/).pop() : '';
    reviewLink(msg.url, {filename}, error => {
      feedback(error);
      respond({ok: !error, error});
    });
    return true;
  }
  if (msg.action !== 'player') return;
  const target = videoTarget(sender.url, msg.source);
  const title = typeof msg.title === 'string' ? msg.title.slice(0, 300) : '';
  reviewLink(target.url, {video: target.video, player: true, title}, error => {
    feedback(error);
    respond({ok: !error, error});
  });
  return true;
});
