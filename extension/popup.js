'use strict';
const byId = id => document.getElementById(id);
const statusLabel = byId('status');
const capture = byId('capture');
const note = byId('feedback');

function report(message, error) {
  note.hidden = !message;
  note.textContent = message;
  note.classList.toggle('error', !!error);
}

function request(message, callback) {
  chrome.runtime.sendNativeMessage('io.swiftget.bridge', message, reply => {
    const issue = chrome.runtime.lastError;
    const online = !issue && !!reply;
    statusLabel.textContent = online ? 'Connected' : 'Offline';
    statusLabel.classList.toggle('ready', online);
    if (!online) report('Install the SwiftGet desktop package, then reload this extension.', true);
    else if (!reply.ok) report(reply.error, true);
    else if (message.action === 'ping' && /^1\.[01]\./.test(reply.version))
      report('Upgrade the SwiftGet desktop package to 1.2 for the confirmation window.', true);
    callback(online && reply.ok);
  });
}

chrome.storage.local.get({autoCapture: true, showVideo: true, lastError: ''}, prefs => {
  capture.checked = prefs.autoCapture;
  byId('video').checked = prefs.showVideo;
  if (prefs.lastError) {
    report(prefs.lastError, true);
    chrome.storage.local.remove('lastError');
  }
  request({action: 'ping'}, () => {});
});
capture.onchange = () => chrome.storage.local.set({autoCapture: capture.checked});
byId('video').onchange = () => chrome.storage.local.set({showVideo: byId('video').checked});
byId('open').onclick = () => request({action:'open'}, ok => { if (ok) window.close(); });
document.querySelector('form').onsubmit = event => {
  event.preventDefault();
  const url = byId('url').value.trim();
  if (!/^https?:\/\//i.test(url)) return report('Use a direct HTTP or HTTPS link.', true);
  byId('send').disabled = true;
  request({action:'review', url}, ok => {
    byId('send').disabled = false;
    if (ok) {
      byId('url').value = '';
      report('Review the file name and destination in SwiftGet.');
    }
  });
};
