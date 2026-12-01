// Page logic in a mocked DOM; no hardware/browser-processing claim.
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const page=fs.readFileSync('voicebot/web_ui.py','utf8');
const source=page.split('<script>')[1].split('</script>')[0].replace('    loadVoices();','');
function fixture(saved=null) {
 const els=new Map(),sent=[],storage=new Map(saved?[['lisa.microphone.profile.v1',JSON.stringify(saved)]]:[]);
 function element(id) {
  if(!els.has(id)) {
   const tag=page.match(new RegExp('<[^>]*id="'+id+'"[^>]*>'))?.[0]||'';
   const defaults={micProfile:'office',suppressionStrength:'balanced',enhancementBackend:'gtcrn'};
   els.set(id,{value:defaults[id]||tag.match(/value="([^"]+)"/)?.[1]||'',checked:tag.includes(' checked'),style:{}});
  }
  return els.get(id);
 }
 const ctx=vm.createContext({performance,setTimeout,clearTimeout,console,Map,Set,ArrayBuffer,Int16Array,
  WebSocket:{OPEN:1},document:{getElementById:element},window:{},localStorage:{getItem:k=>storage.get(k)||null,setItem:(k,v)=>storage.set(k,v)},sent});
 vm.runInContext(source,ctx);const run=s=>vm.runInContext(s,ctx);
 run("ws={readyState:1,send:s=>sent.push(JSON.parse(s))}");
 return {element,run,sent,storage};
}
let f=fixture();f.run('sendSmartSettings()');
assert.equal(f.sent.at(-1).pipeline,'phase9');assert.equal(f.sent.at(-1).profile,'legacy');assert.equal(f.sent.at(-1).enhancement,'none');
assert.equal(f.element('nativeNoiseToggle').checked,true);assert.equal(f.element('agcToggle').checked,false);
assert.equal(f.element('calibrateMic').disabled,true);
f.element('audioPipeline').value='experimental';f.element('audioPipeline').onchange();
assert.equal(f.sent.at(-1).enhancement,'gtcrn');assert.equal(f.element('nativeNoiseToggle').checked,false);
f.element('micProfile').value='high_noise';f.element('micProfile').onchange();
assert.equal(f.sent.at(-1).strength,'strong');assert.equal(f.sent.at(-1).threshold,.75);assert.equal(f.sent.at(-1).reset,true);
f.element('micProfile').value='quiet';f.element('micProfile').onchange();
assert.equal(f.sent.at(-1).strength,'light');assert.equal(f.sent.at(-1).threshold,.65);
f.element('calibrateMic').onclick();assert.equal(f.sent.at(-1).calibrate,true);
f.element('suppressionStrength').value='strong';f.element('suppressionStrength').onchange();
let saved=JSON.parse(f.storage.get('lisa.microphone.profile.v1'));
assert.deepEqual(Object.keys(saved).sort(),['enhancement','profile','strength']);
f=fixture(saved);assert.equal(f.element('audioPipeline').value,'phase9');assert.equal(f.element('micProfile').value,'legacy');assert.equal(f.element('enhancementBackend').value,'none');
assert.equal(JSON.parse(f.storage.get('lisa.microphone.profile.v1')).strength,'strong');
f.element('audioPipeline').value='browser';f.element('audioPipeline').onchange();
assert.equal(f.sent.at(-1).pipeline,'browser');assert.equal(f.sent.at(-1).enhancement,'none');
assert.equal(f.element('nativeNoiseToggle').checked,true);
f.run("mediaStream={getAudioTracks:()=>[{label:'Synthetic input',getSettings:()=>({sampleRate:48000,channelCount:1,echoCancellation:true,noiseSuppression:false,autoGainControl:false})}]};showDeviceSettings()");
assert.equal(f.element('actualMicDetails').textContent,'Synthetic input / 48000 Hz / 1 channel(s)');
assert.equal(f.element('actualMicSettings').textContent,'On / Off / Off');
console.log('PASS: profiles, strengths, defaults, preference persistence, calibration controls and actual device diagnostics. Mocked DOM only.');
