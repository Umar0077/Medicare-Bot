// Actual page scheduler, deterministic audio clock. Not physical audio evidence.
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync('voicebot/web_ui.py','utf8').split('<script>')[1].split('</script>')[0].replace('    loadVoices();','');
async function measure(demo) {
 const starts=[],elements=new Map();
 const audio={currentTime:0,state:'running',destination:{},decodeAudioData:async()=>({duration:.2}),
 createGain:()=>({gain:{value:1},connect(){}}),
 createBufferSource:()=>({connect(){},start(at){starts.push(at);},stop(){}})};
 const ctx=vm.createContext({performance,setTimeout:()=>0,clearTimeout,console,Map,Set,ArrayBuffer,Int16Array,
 WebSocket:{OPEN:1},window:{},localStorage:{getItem:()=>null},audio,
 document:{getElementById:id=>{if(!elements.has(id))elements.set(id,{value:'1',style:{}});return elements.get(id);}}});
 const run=s=>vm.runInContext(s,ctx);run(source);
 run(`window.lisaHelenaDemo=${demo};audioContext=audio;activeGenerationId=1`);
 for(const arrival of [0,.245,.405]) {audio.currentTime=arrival;run('enqueueAudio(new ArrayBuffer(10),1)');await run('decodeChain');}
 const gap=starts.slice(1).reduce((sum,t,i)=>sum+Math.max(0,t-starts[i]-.2),0);
 run('stopAllPlayback();activeGenerationId=2;enqueueAudio(new ArrayBuffer(10),1)');await run('decodeChain');
 assert.equal(starts.length,3); // stale generation cannot return after cancellation
 return {initialMs:starts[0]*1000,gapMs:Math.round(gap*1000)};
}
(async()=>{const baseline=await measure(false),demo=await measure(true);
 assert.equal(baseline.gapMs,45);assert.equal(demo.gapMs,0);
 assert.equal(demo.initialMs-baseline.initialMs,72);
 console.log(JSON.stringify({fixture:'identical 200ms PCM segments, arrival 0/245/405ms',baseline,demo}));
})().catch(e=>{console.error(e);process.exitCode=1;});
