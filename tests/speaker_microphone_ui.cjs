// Real page JavaScript, mocked device API. No physical-isolation claim.
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const page=fs.readFileSync('voicebot/web_ui.py','utf8');
const source=page.split('<script>')[1].split('</script>')[0].replace('    loadVoices();','');
const els=new Map(),sent=[],calls=[],listeners={};let stopped=0;
let settings={deviceId:'usb',echoCancellation:true,noiseSuppression:true,autoGainControl:false,sampleRate:48000,channelCount:1,voiceIsolation:false};
const track={label:'USB close-talk input',getSettings:()=>({...settings}),applyConstraints:async c=>{calls.push(c);if('voiceIsolation' in c)settings.voiceIsolation=c.voiceIsolation===true || c.voiceIsolation?.exact===true;},stop:()=>stopped++};
function element(id) {
 if(!els.has(id)){let tag=page.match(new RegExp('<[^>]*id="'+id+'"[^>]*>'))?.[0]||'';els.set(id,{value:tag.match(/value="([^"]+)"/)?.[1]||'',checked:tag.includes(' checked'),style:{},replaceChildren(...x){this.options=x;}});}
 return els.get(id);
}
const mediaDevices={getSupportedConstraints:()=>({voiceIsolation:true}),enumerateDevices:async()=>[{kind:'audioinput',deviceId:'usb',label:'USB close-talk input'},{kind:'audioinput',deviceId:'laptop',label:'Laptop microphone array'}],getUserMedia:async c=>{calls.push(c);return {getAudioTracks:()=>[track],getTracks:()=>[track]};},addEventListener:(n,f)=>listeners[n]=f};
const context=vm.createContext({performance,setTimeout,clearTimeout,console,Map,Set,ArrayBuffer,Int16Array,
 WebSocket:{OPEN:1},document:{getElementById:element,createElement:()=>({}),addEventListener:(n,f)=>listeners[n]=f},
 window:{addEventListener:(n,f)=>listeners[n]=f},navigator:{mediaDevices},localStorage:{getItem:()=>null},sent});
const run=s=>vm.runInContext(s,context);run(source);run("ws={readyState:1,send:s=>sent.push(JSON.parse(s))}");
(async()=>{
 await run('refreshMicrophones()');assert.equal(element('inputDevice').options.length,3);
 element('inputDevice').value='usb';
 await run('openSelectedMicrophone().then(s=>{mediaStream=s;showDeviceSettings()})');
 assert.deepEqual(JSON.parse(JSON.stringify(calls.find(c=>c.audio).audio.deviceId)),{exact:'usb'});
 assert.match(element('deviceVerification').textContent,/verified/);
 assert.equal(element('agcToggle').checked,false);assert.equal(element('voiceIsolation').checked,false);
 element('voiceIsolation').checked=true;await element('voiceIsolation').onchange();
 assert.match(element('isolationStatus').textContent,/reports isolation On/);
 assert.equal(run('inputConstraints().autoGainControl'),false);
 element('agcToggle').checked=true;await element('agcToggle').onchange();assert.equal(calls.at(-1).autoGainControl,true);
 element('audioPipeline').value='experimental';element('audioPipeline').onchange();
 assert.equal(element('voiceIsolation').checked,false);assert.equal(element('voiceIsolation').disabled,true);
 element('audioPipeline').value='phase9';element('audioPipeline').onchange();
 element('pttButton').onpointerdown({target:{},pointerId:1});listeners.blur();assert.equal(sent.at(-1).pttPressed,false);
 element('pttButton').onkeydown({key:' ',preventDefault(){}});element('pttButton').onkeyup({key:' '});assert.equal(sent.at(-1).pttPressed,false);
 element('pttButton').onpointerdown({target:{},pointerId:1});element('pttButton').onlostpointercapture();assert.equal(sent.at(-1).pttPressed,false);
 element('pttToggle').checked=true;run('processor={};');
 element('pttButton').onpointerdown({target:{},pointerId:1});element('pttButton').onpointerup();
 element('pttButton').onlostpointercapture();assert.equal(run('pendingPttRelease'),true);
 await new Promise(r=>setTimeout(r,175));assert.equal(sent.at(-1).pttPressed,false);
 element('pttButton').onpointerdown({target:{},pointerId:1});element('pttButton').onpointerup();element('pttButton').onpointercancel();assert.equal(sent.at(-1).pttPressed,false);
 element('reviewSpeech').checked=true;element('reviewSpeech').onchange();assert.equal(sent.at(-1).reviewSpeech,true);
 settings.deviceId='laptop';await assert.rejects(run('openSelectedMicrophone()'),/not verified/);assert.equal(stopped,1);
 mediaDevices.getSupportedConstraints=()=>({});await run('refreshMicrophones()');assert.equal(element('voiceIsolation').disabled,true);assert.match(element('isolationStatus').textContent,/Not supported/);
 console.log('PASS: exact device selection/verification, isolation availability/settings, unchanged AGC default, PTT focus/cancel/keyboard safety, review controls. Mocked devices only.');
})().catch(e=>{console.error(e);process.exitCode=1});
