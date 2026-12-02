// Actual page handlers, mocked browser/device APIs; never opens a provider connection.
const assert=require('node:assert/strict'),fs=require('node:fs');
const fixture=new Function('require',fs.readFileSync('tests/bot_first_ui.cjs','utf8').split('(async()=>')[0]+'\nreturn fixture;')(require);
(async()=>{
 const f=fixture();
 assert.equal(f.element('audioPipeline').value,'phase9');
 f.element('audioPipeline').value='quiet_speech';f.element('audioPipeline').onchange();
 assert.equal(f.element('neuralVadToggle').checked,true);
 assert.equal(f.element('nativeNoiseToggle').checked,true);
 assert.equal(f.element('enhancementBackend').value,'none');
 assert.equal(f.element('autoCalibrateMic').checked,false);
 assert.match(f.element('pipelineHelp').textContent,/448 ms/);
 const capture=JSON.parse(f.run('JSON.stringify(inputConstraints())'));
 assert.equal(capture.echoCancellation,true);assert.equal(capture.noiseSuppression,true);
 await f.element('startBtn').onclick();assert.equal(f.element('audioPipeline').disabled,true);
 let socket=f.sockets[0];socket.readyState=1;socket.onopen();
 assert.equal(socket.sent.find(m=>m.type==='smart_mic').pipeline,'quiet_speech');
 socket.onmessage({data:JSON.stringify({type:'smart_mic',pipeline:'quiet_speech',pre_roll_ms:448,output_gain_cap:8,continuous_pcm:true,activation_threshold:.7,end_threshold:.35,raw_rms:12,processed_rms:96,speech_probability:.8})});
 assert.match(f.element('pipelineThresholds').textContent,/448 ms/);
 assert.equal(f.element('smartMicLevels').textContent,'12 / 96');
 socket.close();assert.equal(f.element('audioPipeline').disabled,false);
 f.element('audioPipeline').value='phase9';f.element('audioPipeline').onchange();
 await f.element('startBtn').onclick();socket=f.sockets[1];socket.readyState=1;socket.onopen();
 assert.equal(socket.sent.find(m=>m.type==='smart_mic').pipeline,'phase9');
 socket.close();
 assert.equal(fixture().element('audioPipeline').value,'phase9');
 console.log('PASS: Quiet opt-in, AEC/NS/Silero, diagnostics, locked selector, Stable next session and reload default. Mocked browser only.');
})().catch(e=>{console.error(e);process.exitCode=1;});
