'use strict';
const assert = require('assert');
const fs = require('fs');
const vm = require('vm');
let enabled = true;
let actions = [];
let allow = true;
const events = {};
const on = key => ({addListener(fn) { events[key] = fn; }});
const chrome = {
  action: {setBadgeBackgroundColor(){}, setBadgeText(){}, setTitle(){}},
  contextMenus: {onClicked:on('click'), create(){}, removeAll(cb){ cb(); }},
  storage: {local: {set(){}, get(defaults, cb) {
    assert.strictEqual(defaults.autoCapture, true);
    cb({autoCapture:enabled});
  }}},
  downloads: {onDeterminingFilename:on('download'), cancel(id,cb) { actions.push(['cancel',id]); cb(); }},
  runtime: {id:'extension',onInstalled:on('install'),onMessage:on('message'),
    sendNativeMessage(host, msg, cb) {
      assert.strictEqual(host, 'io.swiftget.bridge');
      actions.push([msg.action, msg.url, !!msg.video, msg.filename]);
      cb({ok: allow});
    }}
};
vm.runInNewContext(fs.readFileSync(__dirname+'/../extension/worker.js','utf8'),
  {chrome, URL, setTimeout: () => 1, clearTimeout(){}});
events.install();
const url = 'https://example.org/get?token=123';
const item = {state:'in_progress', id:8, danger:'safe', totalBytes:1, url, filename:'folder/small.dat'};
function testDownload(changes, expected) {
  actions = [];
  events.download({...item,...changes},()=>actions.push('suggest'));
  assert.deepStrictEqual(actions, [...expected, 'suggest']);
}
const sent = ['review',url,false,'small.dat'];
testDownload({}, [sent, ['cancel',8]]);
testDownload({totalBytes:-1}, [sent, ['cancel',8]]);
enabled=false;
testDownload({}, []);
enabled=true;
for (const change of [{incognito:true},{byExtensionId:'ext'},{danger:'file'},
     {url:'file:///test.iso'},{url:'blob:https://example.org/x'},{paused:true}]) testDownload(change, []);
allow=false;
testDownload({}, [sent, ['cancel',8]]);
allow=true;
actions=[];
events.click({menuItemId:'send',linkUrl:'javascript:alert(1)'});
assert.deepStrictEqual(actions, []);
events.click({menuItemId:'send',srcUrl:url});
assert.deepStrictEqual(actions, [['review',url,false,undefined]]);
const yt='https://www.youtube.com/watch?v=abcdefghijk';
for (const [page, source, target, video] of [
  [yt+'&list=123', 'blob:x', yt, true],
  ['https://www.youtube-nocookie.com/embed/abcdefghijk','blob:x',yt,true],
  ['https://m.youtube.com/shorts/abcdefghijk','blob:x',yt,true],
  [url,'blob:x',url,true],
  [url,'https://host/stream.m3u8?a','https://host/stream.m3u8?a',true],
  [url,'https://host/video.mp4','https://host/video.mp4',false]
]) {
  actions=[];
  events.message({action:'player',source},{id:'extension',tab:{},url:page},reply=>assert(reply.ok));
  assert.deepStrictEqual(actions,[['review',target,video,undefined]]);
}
console.log('Review requests, cancellation and video routing checks passed');

actions=[];
const sender={id:'extension',tab:{},url:'https://example.org/page'};
events.message({action:'reviewLink',url,filename:'a/b.pdf'},sender,reply=>assert(reply.ok));
events.message({action:'reviewLink',url:'https://different.example/file'},sender,()=>assert.fail());
assert.deepStrictEqual(actions,[['review',url,false,'b.pdf']]);
