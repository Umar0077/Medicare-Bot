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
 class WS{static OPEN=1;constructor(){this.readyState=0;this.sent=[];sockets.push(this);}send(s){this.sent.push(typeof s==='string'?JSON.parse(s):{pcmBytes:s.byteLength});}close(){this.readyState=3;this.onclose?.();}}
 const context=vm.createContext({performance,setTimeout,clearTimeout,setInterval:()=>0,console,Map,Set,ArrayBuffer,Int16Array,WebSocket:WS,
  document:{getElementById:element,createElement:()=>({}),body:{appendChild(){}},addEventListener(){}},window:{lisaHelenaDemo:true,AudioContext:AC,addEventListener(){}},
  navigator:{mediaDevices:{getSupportedConstraints:()=>({}),enumerateDevices:async()=>[],getUserMedia:async()=>({getAudioTracks:()=>[track],getTracks:()=>[track]})}},
  location:{protocol:'http:',host:'localhost:8080'},localStorage:{getItem:k=>storage.get(k)||null,setItem:(k,v)=>storage.set(k,v)}});
 const run=s=>vm.runInContext(s,context);run(source);return{element,storage,sockets,run};
}

(async()=>{
 const f=fixture(); f.element('demoDiagnosticsEnabled').checked=true;
 await f.element('startBtn').onclick();await f.element('startBtn').onclick();
 assert.equal(f.sockets.length,1);
 const socket=f.sockets[0];socket.readyState=1;socket.onopen();
 const frame="processor.onaudioprocess({inputBuffer:{getChannelData:()=>new Float32Array(4096).fill(.01)}})";
 f.run('isPlayingQueue=true;'+frame);
 f.run('isPlayingQueue=false;'+frame+';renderDemoDiagnostics(true)');
 assert.equal(socket.sent.filter(x=>x.pcmBytes).length,2);
 let report=JSON.parse(f.element('demoDiagnosticsText').textContent);
 assert.equal(report.framesDelivered,2);
 assert.equal(report.browserProcessing.echoCancellation,true);
 assert.equal(report.browserProcessing.autoGainControl,false);
 f.run("observeDemoMessage({type:'state',stt_conn_status:'Connected',partial:'PRIVATE_TEXT',demo_diagnostics:{interim_events:2,final_events:1}});renderDemoDiagnostics(true)");
 assert.ok(!f.element('demoDiagnosticsText').textContent.includes('PRIVATE_TEXT'));
 assert.equal(JSON.parse(f.element('demoDiagnosticsText').textContent).finalEvents,1);
 f.element('endBtn').onclick();
 assert.ok(socket.sent.some(x=>x.type==='demo_end'));
 assert.equal(JSON.parse(f.element('demoDiagnosticsText').textContent).terminationReason,'user_end_requested');
 f.run('renderDemoDiagnostics(true)');
 assert.equal(JSON.parse(f.element('demoDiagnosticsText').textContent).browserProcessing.echoCancellation,true);
 await f.element('startBtn').onclick();f.run('renderDemoDiagnostics(true)');
 report=JSON.parse(f.element('demoDiagnosticsText').textContent);
 assert.equal(report.framesDelivered,0);assert.equal(report.closeCode,null);
 assert.equal(report.finalEvents,undefined);
 const g=fixture();g.element('demoDiagnosticsEnabled').checked=true;
 await g.element('startBtn').onclick();const other=g.sockets[0];other.readyState=1;other.onopen();
 other.onclose({code:1006});
 report=JSON.parse(g.element('demoDiagnosticsText').textContent);
 assert.equal(report.terminationReason,'unexpected_transport_close');assert.equal(report.closeCode,1006);
 console.log('PASS: demo capture during/after playback, one socket, effective browser settings, private numeric diagnostics, manual versus unexpected closure. Mocked devices only.');
})().catch(e=>{console.error(e);process.exitCode=1;});
