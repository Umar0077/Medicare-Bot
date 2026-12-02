// Runs the actual dashboard startup handlers with mocked microphone/audio/WS APIs.
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const page=fs.readFileSync('voicebot/web_ui.py','utf8'),source=page.split('<script>')[1].split('</script>')[0].replace('    loadVoices();','');
function fixture(saved=null){
 const elements=new Map(),storage=new Map(saved?[['lisa.initiation.mode.v1',saved]]:[]),sockets=[];
 function element(id){if(!elements.has(id)){const tag=page.match(new RegExp('<[^>]*id="'+id+'"[^>]*>'))?.[0]||'';
  const defaults={sttSelect:'deepgram|nova-3',modeSelect:'turn_taking',voiceSelect:'default_synthetic',endpointingSelect:'400'};
  elements.set(id,{value:defaults[id]||tag.match(/value="([^"]+)"/)?.[1]||'',checked:tag.includes(' checked'),style:{},appendChild(){},replaceChildren(){}});}return elements.get(id);}
 const track={label:'Mock microphone',getSettings:()=>({echoCancellation:true,noiseSuppression:true,autoGainControl:false,sampleRate:48000,channelCount:1}),stop(){}};
 class AC{constructor(){this.state='running';this.sampleRate=48000;this.destination={};}createMediaStreamSource(){return {connect(){}};}createScriptProcessor(){return {connect(){},disconnect(){}};}}
 class WS{static OPEN=1;constructor(){this.readyState=0;this.sent=[];sockets.push(this);}send(s){this.sent.push(JSON.parse(s));}close(){this.readyState=3;this.onclose?.();}}
 const context=vm.createContext({performance,setTimeout,clearTimeout,console,Map,Set,ArrayBuffer,Int16Array,WebSocket:WS,
  document:{getElementById:element,createElement:()=>({}),addEventListener(){}},window:{AudioContext:AC,addEventListener(){}},
  navigator:{mediaDevices:{getSupportedConstraints:()=>({}),enumerateDevices:async()=>[],getUserMedia:async()=>({getAudioTracks:()=>[track],getTracks:()=>[track]})}},
  location:{protocol:'http:',host:'localhost:8080'},localStorage:{getItem:k=>storage.get(k)||null,setItem:(k,v)=>storage.set(k,v)}});
 const run=s=>vm.runInContext(s,context);run(source);return{element,storage,sockets,run};
}
(async()=>{
 let f=fixture();assert.equal(f.element('initiationMode').value,'bot_first');assert.equal(f.element('onsetAssist').checked,false);
 await f.element('startBtn').onclick();await f.element('startBtn').onclick();assert.equal(f.sockets.length,1);
 const socket=f.sockets[0];assert.equal(socket.sent.length,0);socket.readyState=1;socket.onopen();
 const config=socket.sent.find(m=>m.type==='config');assert.equal(config.initiationMode,'bot_first');assert.equal(config.speechRate,'+20%');
 let ready=socket.sent.filter(m=>m.type==='startup_ready');assert.equal(ready.length,1);assert.equal(ready[0].sessionEpoch,0);
 assert.equal(ready[0].microphoneReady,true);assert.equal(ready[0].playbackReady,true);
 assert.ok(socket.sent.indexOf(config)<socket.sent.indexOf(ready[0]));socket.onopen();assert.equal(socket.sent.filter(m=>m.type==='config').length,1);
 f.run('reportStartupReady()');assert.equal(socket.sent.filter(m=>m.type==='startup_ready').length,1);
 f.run('browserSessionEpoch=1;reportStartupReady();reportStartupReady()');assert.equal(socket.sent.filter(m=>m.type==='startup_ready').length,2);
 socket.close();f.element('initiationMode').value='user_first';f.element('initiationMode').onchange();assert.equal(f.storage.get('lisa.initiation.mode.v1'),'user_first');
 f=fixture('user_first');await f.element('startBtn').onclick();f.sockets[0].readyState=1;f.sockets[0].onopen();assert.equal(f.sockets[0].sent.find(m=>m.type==='config').initiationMode,'user_first');
 f.run("audioContext.state='suspended';browserSessionEpoch=2;reportStartupReady()");assert.equal(f.sockets[0].sent.filter(m=>m.type==='startup_ready').length,1);
 console.log('PASS: bot-first default, persisted user-first, +20% rate, microphone/playback readiness ordering, duplicate Start/open/readiness, new epoch and suspended playback. Mocked browser only.');
})().catch(e=>{console.error(e);process.exitCode=1;});
