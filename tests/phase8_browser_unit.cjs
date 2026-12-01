// Executes the actual page playback code with a simulated audio clock/DOM.
// This is a JavaScript unit test, NOT real-browser or physical-audio evidence.
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const source = fs.readFileSync('voicebot/web_ui.py','utf8').split('<script>')[1].split('</script>')[0].replace('    loadVoices();','');
const delay = ms => new Promise(r=>setTimeout(r,ms));
function fixture(decodeDelay=0) {
  const sent=[], nodes=[], elements=new Map(), origin=performance.now();
  const audio={state:'running',outputLatency:.02,
    get currentTime(){return (performance.now()-origin)/1000;},
    decodeAudioData:async()=>{await delay(decodeDelay);return {duration:.08};},
    createGain:()=>({gain:{value:1},connect(){}}),
    createBufferSource:()=>{const n={connect(){},start(at){n.timer=setTimeout(()=>n.onended?.(),Math.max(0,(at-audio.currentTime+.08)*1000));},stop(){clearTimeout(n.timer);}};nodes.push(n);return n;},
    destination:{}};
  const context=vm.createContext({performance,setTimeout,clearTimeout,console,Map,Set,ArrayBuffer,Int16Array,
    WebSocket:{OPEN:1},document:{getElementById:id=>{if(!elements.has(id))elements.set(id,{value:'1',style:{}});return elements.get(id);}},
    window:{},localStorage:{getItem:()=>null},audio,sent});
  vm.runInContext(source,context);
  vm.runInContext("audioContext=audio;ws={readyState:1,send:s=>sent.push(JSON.parse(s))};activeGenerationId=1;generationSpeechEndMs=performance.now()-700;",context);
  return {sent,nodes,run:s=>vm.runInContext(s,context)};
}
(async()=>{
  let f=fixture(40);f.run('enqueueAudio(new ArrayBuffer(10),1)');
  await delay(10);assert.equal(f.sent.filter(x=>x.type==='playback_started').length,0);
  await delay(90);let start=f.sent.find(x=>x.type==='playback_started');
  assert.ok(start.receive_to_playback_ms>=60);assert.ok(start.speech_end_to_playback_ms>=760);
  await delay(80);assert.equal(f.sent.filter(x=>x.type==='playback_done').length,0);
  f.run('streamEndedGen=1;finishPlayback(1)');assert.equal(f.sent.filter(x=>x.type==='playback_done').length,1);
  f=fixture(50);f.run('enqueueAudio(new ArrayBuffer(10),1);stopAllPlayback();activeGenerationId=2');
  await delay(100);assert.equal(f.nodes.length,0);assert.equal(f.sent.filter(x=>x.type==='playback_started').length,0);
  f=fixture();f.run('activeGenerationId=2;enqueueAudio(new ArrayBuffer(10),1)');
  await delay(30);assert.equal(f.nodes.length,0);
  f=fixture(25);f.run('enqueueAudio(new ArrayBuffer(10),1);stopAllPlayback();activeGenerationId=2;enqueueAudio(new ArrayBuffer(10),2)');
  await delay(100);assert.equal(f.sent.filter(x=>x.type==='playback_started').length,1);
  assert.equal(f.sent.find(x=>x.type==='playback_started').generation_id,2);
  f.run('stopAllPlayback()');
  console.log('PASS: delayed decode, delayed output start, same-clock latency, audio_end gating, cancellation during decode, obsolete generation rejection, reset isolation. Simulated audio clock only.');
})().catch(e=>{console.error(e);process.exitCode=1;});
