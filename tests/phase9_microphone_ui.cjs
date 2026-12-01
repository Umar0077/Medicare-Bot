// Actual inline page logic with a mocked DOM. Not browser/device verification.
const assert=require('node:assert/strict'), fs=require('node:fs'), vm=require('node:vm');
const page=fs.readFileSync('voicebot/web_ui.py','utf8');
const source=page.split('<script>')[1].split('</script>')[0].replace('    loadVoices();','');
const elements=new Map(),sent=[];
function element(id) {
  if(!elements.has(id)) {
    const tag=page.match(new RegExp('<[^>]*id="'+id+'"[^>]*>'))?.[0]||'';
    elements.set(id,{checked:tag.includes(' checked'),value:tag.match(/value="([^"]+)"/)?.[1]||'',style:{}});
  }
  return elements.get(id);
}
const context=vm.createContext({performance,setTimeout,clearTimeout,console,Map,Set,ArrayBuffer,Int16Array,
  WebSocket:{OPEN:1},document:{getElementById:element},window:{},localStorage:{getItem:()=>null},sent});
vm.runInContext(source,context);
const run=s=>vm.runInContext(s,context);
run("ws={readyState:1,send:s=>sent.push(JSON.parse(s))};sendSmartSettings();");
assert.equal(sent.at(-1).enabled,true);assert.equal(sent.at(-1).neural,true);
assert.equal(sent.at(-1).denoise,false);assert.equal(element('agcToggle').checked,false);
assert.equal(sent.at(-1).threshold,.7);assert.equal(sent.at(-1).echoTailMs,250);
element('neuralVadToggle').checked=false;element('neuralVadToggle').onchange();
assert.equal(sent.at(-1).pushToTalk,true);assert.equal(sent.at(-1).reset,true);
element('pttButton').onpointerdown({target:{},pointerId:1});assert.equal(sent.at(-1).pttPressed,true);
element('pttButton').onpointercancel();assert.equal(sent.at(-1).pttPressed,false);
element('muteBtn').onclick();assert.equal(sent.at(-1).muted,true);
element('calibrateMic').onclick();assert.equal(sent.at(-1).calibrate,true);
run("mediaStream={getAudioTracks:()=>[{getSettings:()=>({echoCancellation:false,noiseSuppression:true})}]};showDeviceSettings();");
assert.equal(element('actualMicSettings').textContent,'Off / On / Unknown');
console.log('PASS: default controls, neural-off PTT requirement, release, mute/reset, calibration and actual-settings display. Mocked DOM only.');
