"""Browser testing interface (/test) for Lisa — Medicare AI Voice Bot."""

TEST_PAGE_HTML = r"""
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8" />
    <title>Lisa — Medicare AI Voice Bot Test Console</title>
    <style>
        * { box-sizing: border-box; margin: 0; padding: 0; }
        body {
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
            background: #f5f6f8;
            color: #1f2937;
            padding: 20px 14px;
        }
        .app-container {
            max-width: 1180px;
            margin: 0 auto;
            background: #ffffff;
            border: 1px solid #d1d5db;
            border-radius: 12px;
            padding: 22px;
            box-shadow: 0 2px 6px rgba(0,0,0,0.04);
        }
        h1 { font-size: 1.45rem; font-weight: 700; color: #111827; }
        .subtitle { color: #6b7280; font-size: 0.88rem; margin: 4px 0 18px; }
        .grid-layout {
            display: grid;
            grid-template-columns: 1.05fr 1.15fr;
            gap: 18px;
        }
        @media (max-width: 920px) { .grid-layout { grid-template-columns: 1fr; } }
        .column { display: flex; flex-direction: column; gap: 14px; }
        .card {
            background: #f9fafb;
            border: 1px solid #e5e7eb;
            border-radius: 8px;
            padding: 14px;
        }
        .card-title {
            font-size: 0.78rem;
            font-weight: 700;
            color: #374151;
            text-transform: uppercase;
            letter-spacing: 0.05em;
            margin-bottom: 10px;
            display: flex;
            align-items: center;
            justify-content: space-between;
        }
        .controls { display: flex; flex-wrap: wrap; gap: 8px; }
        .btn {
            padding: 8px 13px;
            border: 1px solid #d1d5db;
            border-radius: 6px;
            cursor: pointer;
            font-size: 0.82rem;
            font-weight: 600;
            background: #fff;
            color: #1f2937;
        }
        .btn:disabled { opacity: 0.45; cursor: not-allowed; }
        .btn-success { background: #10b981; border-color: #059669; color: #fff; }
        .btn-danger { background: #ef4444; border-color: #dc2626; color: #fff; }
        .btn-primary { background: #1f2937; border-color: #111827; color: #fff; }
        .btn-warn { background: #f59e0b; border-color: #d97706; color: #fff; }
        .status-grid {
            display: grid;
            grid-template-columns: 1fr 1fr;
            gap: 6px;
        }
        .status-row {
            background: #fff;
            border: 1px solid #e5e7eb;
            border-radius: 6px;
            padding: 6px 9px;
            font-size: 0.76rem;
            display: flex;
            justify-content: space-between;
            align-items: center;
            gap: 6px;
        }
        .status-label { color: #6b7280; font-weight: 500; }
        .status-value { font-weight: 600; color: #111827; text-align: right; word-break: break-word; }
        .badge {
            display: inline-block;
            padding: 2px 7px;
            border-radius: 999px;
            font-size: 0.7rem;
            font-weight: 600;
            background: #e5e7eb;
            color: #374151;
        }
        .badge-ok { background: #d1fae5; color: #065f46; }
        .badge-warn { background: #fef3c7; color: #92400e; }
        .badge-err { background: #fee2e2; color: #991b1b; }
        .chat-container { display: flex; flex-direction: column; height: 400px; }
        #messages {
            flex: 1;
            overflow-y: auto;
            padding: 12px;
            background: #fff;
            border: 1px solid #e5e7eb;
            border-radius: 6px;
            display: flex;
            flex-direction: column;
            gap: 8px;
            margin-bottom: 10px;
        }
        .msg {
            max-width: 86%;
            padding: 8px 12px;
            border-radius: 8px;
            font-size: 0.84rem;
            line-height: 1.4;
        }
        .msg-bot { align-self: flex-start; background: #f3f4f6; border: 1px solid #e5e7eb; }
        .msg-user { align-self: flex-end; background: #eff6ff; border: 1px solid #bfdbfe; }
        .msg-meta {
            align-self: center;
            font-size: 0.74rem;
            color: #4b5563;
            background: #f3f4f6;
            padding: 3px 9px;
            border-radius: 4px;
        }
        .input-area { display: flex; gap: 8px; }
        .input-area input, select, input[type="text"] {
            flex: 1;
            padding: 8px 10px;
            border: 1px solid #d1d5db;
            border-radius: 6px;
            font-size: 0.82rem;
            background: #fff;
        }
        .sim-buttons { display: flex; flex-wrap: wrap; gap: 6px; }
        .sim-btn {
            background: #fff;
            border: 1px solid #d1d5db;
            border-radius: 4px;
            padding: 5px 9px;
            font-size: 0.74rem;
            font-weight: 600;
            cursor: pointer;
        }
        .sim-btn:hover { background: #e5e7eb; }
        .sim-btn-danger { background: #fef2f2; border-color: #fecaca; color: #991b1b; }
        .field-row {
            display: flex;
            align-items: center;
            justify-content: space-between;
            gap: 10px;
            margin-bottom: 8px;
            font-size: 0.8rem;
        }
        .meter-wrap {
            width: 100%;
            height: 8px;
            background: #e5e7eb;
            border-radius: 999px;
            overflow: hidden;
            margin-top: 6px;
        }
        .meter-fill {
            height: 100%;
            width: 0%;
            background: #10b981;
            transition: width 80ms linear;
        }
        .error-box {
            margin-top: 8px;
            padding: 8px 10px;
            background: #fef2f2;
            border: 1px solid #fecaca;
            color: #991b1b;
            border-radius: 6px;
            font-size: 0.76rem;
            display: none;
        }
    </style>
</head>
<body>
<div class="app-container">
    <h1>Lisa — Medicare AI Voice Bot</h1>
    <div class="subtitle">User-First Local Browser Testing Console &bull; 3-Stage State-Driven Conversation</div>

    <div class="card" style="margin-bottom:16px">
        <div class="card-title">Smart Microphone — local speech monitoring</div>
        <div class="controls">
            <label>Microphone <select id="inputDevice"><option value="">System default</option></select></label>
            <button id="refreshDevices" class="btn">Refresh devices</button>
            <label><input id="voiceIsolation" type="checkbox"> Voice Isolation (optional platform feature)</label>
            <span id="isolationStatus">Off — availability checked on this device</span>
        </div>
        <p id="deviceVerification" style="font-size:.8rem">Choose an input before starting. Labels appear after microphone permission. End the session to change devices.</p>
        <details><summary>Shared-room transcript safeguard</summary>
            <label><input id="reviewSpeech" type="checkbox"> Review every voice answer before it can change the conversation</label>
            <p>This holds the complete transcript; it does not identify speakers. Stop requests still take effect immediately.</p>
            <div id="speechReviewText" role="status">No answer awaiting review</div>
            <button id="acceptSpeechReview" class="btn" disabled>Use this complete answer</button>
            <button id="retrySpeechReview" class="btn" disabled>Mixed or incorrect — ask me again</button>
        </details>
        <label>Audio profile <select id="audioPipeline"><option value="phase9" selected>Stable (Recommended)</option><option value="quiet_speech">Quiet Speech (Experimental)</option><option value="browser">Browser Native</option><option value="experimental">Phase 10 Experimental</option></select></label>
        <p>Choose before Start Session. End Session to switch back to Stable. Quiet Speech is opt-in and is never restored on page reload.</p>
        <p id="pipelineHelp">Stable: browser noise suppression + echo cancellation → Silero → speech gate. Experimental controls are disabled.</p>
        <div class="controls">
            <label>Experimental environment <select id="micProfile"><option value="quiet">Quiet Room</option><option value="office">Office Mode</option><option value="high_noise">High Noise Mode</option><option value="legacy" selected>Phase 9 gate parameters</option></select></label>
            <label>Local suppression strength <select id="suppressionStrength"><option value="light">Light</option><option value="balanced" selected>Balanced</option><option value="strong">Strong</option></select></label>
            <label>Local enhancement <select id="enhancementBackend"><option value="gtcrn">GTCRN neural (experimental)</option><option value="none" selected>Off / browser only</option></select></label>
            <label><input id="autoCalibrateMic" type="checkbox"> Calibrate at session start</label>
        </div>
        <p id="micProfileHint" style="font-size:.8rem">Phase 9 Stable uses the original speech detection settings.</p>
        <div class="controls">
            <label><input id="smartMicToggle" type="checkbox" checked> Smart Microphone</label>
            <label><input id="nativeNoiseToggle" type="checkbox" checked> Browser noise suppression (compare separately)</label>
            <label><input id="neuralVadToggle" type="checkbox" checked> Silero neural VAD</label>
            <label><input id="agcToggle" type="checkbox"> Automatic gain control</label>
            <label><input id="extraDenoiseToggle" type="checkbox"> Extra spectral denoising (experimental)</label>
            <label><input id="closeTalkToggle" type="checkbox"> Conservative close-talk</label>
            <label><input id="pttToggle" type="checkbox"> Push-to-talk</label>
            <button id="pttButton" class="btn" aria-label="Hold to speak with mouse, Space or Enter">Hold to Speak</button>
            <button id="calibrateMic" class="btn">Calibrate: silence, then speech</button>
        </div>
        <div class="field-row"><span>Speech threshold (higher = stricter)</span><input id="vadThreshold" type="range" min="0.4" max="0.95" step="0.05" value="0.70"><span id="vadThresholdValue">0.70</span></div>
        <div class="field-row"><label for="echoTailMs">Echo-tail guard (ms)</label><input id="echoTailMs" type="number" min="100" max="600" step="50" value="250"></div>
        <div id="smartMicStatus" role="status">Listening for speech</div>
        <div class="field-row"><span>Actual device AEC / noise suppression / gain control</span><span id="actualMicSettings">Not opened</span></div>
        <div class="field-row"><span>Actual input device / rate / channels</span><span id="actualMicDetails">Not opened</span></div>
        <div class="field-row"><span>Calibration</span><span id="calibrationStatus">Optional — no recording retained</span></div>
        <div class="field-row"><span>Normal speech / peak / clipped samples</span><span id="micQualityLevels">—</span></div>
        <div class="field-row"><span>Estimated level-to-noise ratio / VAD percentiles</span><span id="micQualitySnr">—</span></div>
        <div class="field-row"><span>Enhancer / strength / compute / audio delay</span><span id="micEnhancementStatus">—</span></div>
        <div class="field-row"><span>Captured / processed input level</span><span id="smartMicLevels">—</span></div>
        <div class="field-row"><span>Speech probability / noise floor</span><span id="smartMicProbability">—</span></div>
        <div class="field-row"><span>Gate / utterance / epoch</span><span id="smartMicGate">—</span></div>
        <div class="field-row"><span>Active pipeline / state age / last rejection</span><span id="pipelineDiagnostic">—</span></div>
        <div class="field-row"><span>VAD activation / end thresholds / recoveries</span><span id="pipelineThresholds">—</span></div>
        <div class="field-row"><span>Latest final transcript</span><span id="pipelineFinal">—</span></div>
        <p>Transcript completeness: compare the final transcript with what you said, especially its first words. “Incomplete Detected” below is a turn-completion heuristic, not an accuracy score.</p>
        <div class="field-row"><span>Speech end → browser playback start</span><span id="pipelineLatency">Awaiting a measured turn</span></div>
        <div class="field-row"><span>Accepted speech / rejected sound</span><span id="smartMicDurations">—</span></div>
        <div class="field-row"><span>Gate admitted / blocked / current STT connection bytes</span><span id="smartMicBytes">—</span></div>
        <div class="field-row"><span>Onset / speech-end delay / VAD compute</span><span id="smartMicTiming">—</span></div>
        <p style="font-size:.8rem">Capture stays active locally during silence. A moving input meter does not mean speech is being sent to Deepgram. Background voices can still activate speech detection; try headphones or Push-to-Talk. Levels shown are after the browser's device processing.</p>
    </div>

    <div class="grid-layout">
        <!-- Left Column -->
        <div class="column">
            <div class="card">
                <div class="card-title">Session &amp; Audio Mode Controls</div>
                <div class="controls">
                    <button id="startBtn" class="btn btn-success">Start Session</button>
                    <label>Conversation start <select id="initiationMode"><option value="bot_first" selected>Bot-First Mode — Default</option><option value="user_first">User-First Mode — Optional</option></select></label>
                    <button id="endBtn" class="btn btn-danger" disabled>End Session</button>
                    <button id="resetBtn" class="btn" disabled>Reset Session</button>
                    <button id="muteBtn" class="btn" disabled>Mute Mic</button>
                    <button id="stopAudioBtn" class="btn btn-warn" disabled>Stop Playback</button>
                </div>
                <div class="field-row" style="margin-top: 10px;">
                    <span>STT Provider / Model</span>
                    <select id="sttSelect">
                        <option value="deepgram|nova-3">Deepgram Streaming (Nova-3)</option>
                        <option value="deepgram|flux-general-en">Deepgram Flux (Turn-Detect)</option>
                        <option value="vosk|vosk-model-small-en-us-0.15">Vosk Offline (Small EN-US)</option>
                    </select>
                </div>
                <div class="field-row">
                    <span>Interaction Mode</span>
                    <select id="modeSelect">
                        <option value="turn_taking">Turn-Taking (Safe Echo Guard)</option>
                        <option value="full_duplex">Full-Duplex (Live Barge-In)</option>
                    </select>
                </div>
                <div class="field-row">
                    <span>Deepgram Endpointing</span>
                    <select id="endpointingSelect">
                        <option value="650" selected>650 ms (Adaptive Default)</option>
                        <option value="500">500 ms</option>
                        <option value="750">750 ms</option>
                        <option value="900">900 ms</option>
                        <option value="350">350 ms (Legacy Baseline)</option>
                    </select>
                </div>
                <div class="field-row">
                    <span>Mic Diagnostics Mode (STT Only)</span>
                    <input type="checkbox" id="diagToggle" style="flex:0;" />
                </div>
                <div class="field-row">
                    <span>Strict Deepgram Mode (No Vosk Fallback)</span>
                    <input type="checkbox" id="strictDgToggle" style="flex:0;" />
                </div>
                <div>
                    <div style="display:flex; justify-content:space-between; font-size:0.74rem; color:#6b7280;">
                        <span>Mic Input Level</span>
                        <span id="micLevelText">0</span>
                    </div>
                    <div class="meter-wrap"><div id="micMeter" class="meter-fill"></div></div>
                </div>
                <div style="margin-top: 10px; display: flex; align-items: center; gap: 8px;">
                    <label style="font-size: 0.76rem; font-weight: 600; color: #374151;">Audio-File Test:</label>
                    <input type="file" id="audioFileInput" accept="audio/*" style="font-size: 0.76rem;" />
                    <button id="sendAudioFileBtn" class="btn" style="padding: 5px 10px;" disabled>Stream File</button>
                </div>
            </div>

            <div class="card">
                <div class="card-title">
                    <span>Debugging Telemetry</span>
                    <span id="sessionUiStatus"><span class="badge">Disconnected</span></span>
                </div>
                <div class="status-grid">
                    <div class="status-row"><span class="status-label">Connection</span><span class="status-value" id="connStatus"><span class="badge">Disconnected</span></span></div>
                    <div class="status-row"><span class="status-label">Conversation State</span><span class="status-value" id="convState">WAITING_FOR_USER</span></div>
                    <div class="status-row"><span class="status-label">Turn Phase</span><span class="status-value" id="turnPhase">WAITING_FOR_USER</span></div>
                    <div class="status-row"><span class="status-label">Turn / Gen ID</span><span class="status-value" id="turnGenId">0 / 0</span></div>
                    <div class="status-row"><span class="status-label">First-Turn Latency</span><span class="status-value" id="firstTurnLatency">-</span></div>
                    <div class="status-row"><span class="status-label">Voice-to-Voice (browser estimate) Latency</span><span class="status-value" id="v2vLatency">-</span></div>
                    <div class="status-row"><span class="status-label">Speech Endpointing</span><span class="status-value" id="epLatency">-</span></div>
                    <div class="status-row"><span class="status-label">STT Finalization</span><span class="status-value" id="sttFinLatency">-</span></div>
                    <div class="status-row"><span class="status-label">Engine / LLM Latency</span><span class="status-value" id="engLlmLatency">-</span></div>
                    <div class="status-row"><span class="status-label">TTS First-Audio</span><span class="status-value" id="ttsFirstAudioRow">-</span></div>
                    <div class="status-row"><span class="status-label">Browser Playback Start</span><span class="status-value" id="browserPlayLatency">-</span></div>
                    <div class="status-row"><span class="status-label">End-of-Speech Latency</span><span class="status-value" id="eosLatencyRow">-</span></div>
                    <div class="status-row"><span class="status-label">Complete Response Latency</span><span class="status-value" id="completeRespLatency">-</span></div>
                    <div class="status-row"><span class="status-label">Endpointing Setting</span><span class="status-value" id="endpointingSetting">650 ms (utt_end 1200 ms)</span></div>
                    <div class="status-row"><span class="status-label">Speech Activity</span><span class="status-value" id="speechActivityStatus">Idle</span></div>
                    <div class="status-row"><span class="status-label">Continuation Window</span><span class="status-value" id="continuationStatus">Idle</span></div>
                    <div class="status-row"><span class="status-label">Turn-Completion Reason</span><span class="status-value" id="turnCompletionReason">-</span></div>
                    <div class="status-row"><span class="status-label">Combined Segments / Seg ID</span><span class="status-value" id="combinedSegmentsCount">0 / 0</span></div>
                    <div class="status-row"><span class="status-label">Incomplete Detected</span><span class="status-value" id="incompleteDetected">No</span></div>
                    <div class="status-row"><span class="status-label">Response Cancel Reason</span><span class="status-value" id="respCancelReason">None</span></div>
                    <div class="status-row"><span class="status-label">Response Gen Mode</span><span class="status-value" id="respGenMode">cached_template</span></div>
                    <div class="status-row" style="grid-column: 1 / -1;"><span class="status-label">Pending Utterance Buffer</span><span class="status-value" id="pendingUtteranceBuffer">-</span></div>
                    <div class="status-row" style="grid-column: 1 / -1;"><span class="status-label">Accumulated Final Transcript</span><span class="status-value" id="accumulatedFinalStt">-</span></div>
                    <div class="status-row"><span class="status-label">Mic Permission</span><span class="status-value" id="micPerm">Not Requested</span></div>
                    <div class="status-row"><span class="status-label">Mic Device</span><span class="status-value" id="micDevice">-</span></div>
                    <div class="status-row"><span class="status-label">Browser Sample Rate</span><span class="status-value" id="browserSr">-</span></div>
                    <div class="status-row"><span class="status-label">Resampled Format</span><span class="status-value" id="resampledFmt">16000 Hz PCM16 Mono</span></div>
                    <div class="status-row"><span class="status-label">Packets TX / RX</span><span class="status-value" id="packetsTxRx">0 / 0</span></div>
                    <div class="status-row"><span class="status-label">Voice Activity (VAD)</span><span class="status-value" id="vadStatus">Idle</span></div>
                    <div class="status-row"><span class="status-label">Partial Transcript</span><span class="status-value" id="partialStt">-</span></div>
                    <div class="status-row"><span class="status-label">Final Transcript</span><span class="status-value" id="finalStt">-</span></div>
                    <div class="status-row"><span class="status-label">STT Confidence</span><span class="status-value" id="sttConf">-</span></div>
                    <div class="status-row"><span class="status-label">Detected Intent</span><span class="status-value" id="intentStatus">-</span></div>
                    <div class="status-row"><span class="status-label">Playback Status</span><span class="status-value" id="speakStatus">Idle</span></div>
                    <div class="status-row"><span class="status-label">Interruptions / Reason</span><span class="status-value" id="bargeStatus">0 / None</span></div>
                    <div class="status-row"><span class="status-label">Requested STT</span><span class="status-value" id="reqSttProvider">deepgram (nova-3)</span></div>
                    <div class="status-row"><span class="status-label">Active STT Provider</span><span class="status-value" id="sttProvider">-</span></div>
                    <div class="status-row"><span class="status-label">Active STT Model</span><span class="status-value" id="sttModel">-</span></div>
                    <div class="status-row"><span class="status-label">STT Status</span><span class="status-value" id="sttConnStatus"><span class="badge">Idle</span></span></div>
                    <div class="status-row"><span class="status-label">Fallback / Req ID</span><span class="status-value" id="sttFallbackReason">None</span></div>
                    <div class="status-row"><span class="status-label">STT / EOS Latency</span><span class="status-value" id="sttLatency">-</span></div>
                    <div class="status-row"><span class="status-label">Utterance Duration</span><span class="status-value" id="uttDur">-</span></div>
                    <div class="status-row"><span class="status-label">Technical Retries</span><span class="status-value" id="techRetries">0</span></div>
                    <div class="status-row"><span class="status-label">Raw Transcript</span><span class="status-value" id="rawStt">-</span></div>
                    <div class="status-row"><span class="status-label">Interpreted Candidate</span><span class="status-value" id="candStt">-</span></div>
                    <div class="status-row"><span class="status-label">Contextual Correction</span><span class="status-value" id="ctxCorr">No</span></div>
                    <div class="status-row"><span class="status-label">Confirmation Required</span><span class="status-value" id="confReq">No</span></div>
                    <div class="status-row"><span class="status-label">Confirmed Fields</span><span class="status-value" id="confFields">-</span></div>
                    <div class="status-row"><span class="status-label">Clarification / Retries</span><span class="status-value" id="clarifInfo">- / 0</span></div>
                    <div class="status-row"><span class="status-label">Active TTS Provider</span><span class="status-value" id="ttsProviderStatus">edge_tts</span></div>
                    <div class="status-row"><span class="status-label">Selected Voice / ID</span><span class="status-value" id="activeVoiceId">en-US-EmmaNeural</span></div>
                    <div class="status-row"><span class="status-label">Speaking Rate</span><span class="status-value" id="dispRate">+20%</span></div>
                    <div class="status-row"><span class="status-label">TTS Cache / Fallback</span><span class="status-value" id="ttsFallbackStatus">Miss / No</span></div>
                    <div class="status-row"><span class="status-label">E2E / Turn Latency</span><span class="status-value" id="respLatency">-</span></div>
                    <div class="status-row"><span class="status-label">Outcome / Screening</span><span class="status-value" id="outcomeStatus">-</span></div>
                    <div class="status-row" style="grid-column: 1 / -1;"><span class="status-label">Spoken-Text Preview</span><span class="status-value" id="spokenPreview">-</span></div>
                </div>
                <div id="sessionErrorBox" class="error-box"></div>
            </div>

            <div class="card">
                <div class="card-title">Voice Settings (Dynamic TTS Only)</div>
                <div class="field-row">
                    <span>Voice Profile</span>
                    <select id="voiceSelect"></select>
                </div>
                <div class="field-row">
                    <span>Custom Auth Status</span>
                    <span id="voiceAuthBadge" class="badge">Licensed Synthetic</span>
                </div>
                <div class="field-row">
                    <span>Rate (<span id="rateVal">1.20x</span>)</span>
                    <input type="range" id="rateSlider" min="0.7" max="1.4" step="0.05" value="1.20" />
                </div>
                <div class="field-row">
                    <span>Volume (<span id="volVal">100%</span>)</span>
                    <input type="range" id="volSlider" min="0.2" max="1.0" step="0.05" value="1.0" />
                </div>
                <div class="input-area" style="margin-top: 8px;">
                    <input type="text" id="previewText" value="Hi, this is Lisa, an automated assistant from Low Insurance Cost Medicare. How are you doing today?" />
                    <button id="previewVoiceBtn" class="btn btn-primary">Preview</button>
                </div>
                <div style="display:flex; justify-content:space-between; font-size:0.74rem; color:#6b7280; margin-top:6px;">
                    <span>Gen Latency: <strong id="genLatency">-</strong></span>
                    <span>First Audio: <strong id="firstAudioLatency">-</strong></span>
                </div>
                <div id="voiceErrorBox" class="error-box"></div>
            </div>
        </div>

        <!-- Right Column -->
        <div class="column">
            <div class="card chat-container">
                <div class="card-title">Live Transcript (Caller &amp; Lisa)</div>
                <div id="messages"></div>
                <div class="input-area">
                    <input type="text" id="userMsg" placeholder="Speak into mic or type a simulated caller response..." />
                    <button id="sendBtn" class="btn btn-primary" disabled>Send</button>
                </div>
            </div>

            <div class="card">
                <div class="card-title">User-First Quick Test Utterances</div>
                <div class="sim-buttons">
                    <button class="sim-btn" onclick="sim('Hello')">Say Hello</button>
                    <button class="sim-btn" onclick="sim('I\'m doing good today')">I'm good</button>
                    <button class="sim-btn" onclick="sim('Who are you?')">Who are you?</button>
                    <button class="sim-btn" onclick="sim('Yes, go ahead')">Yes, continue</button>
                    <button class="sim-btn" onclick="sim('I have both Part A and Part B')">Both Part A &amp; B</button>
                    <button class="sim-btn" onclick="sim('I don\'t know what those are')">Don't know Part A/B</button>
                    <button class="sim-btn" onclick="sim('Yes, I have the red white and blue card')">Have Medicare card</button>
                    <button class="sim-btn" onclick="sim('I am seventy-two')">Age: 72</button>
                    <button class="sim-btn" onclick="sim('Yes, please connect me')">Consent: Yes</button>
                    <button class="sim-btn sim-btn-danger" onclick="sim('Not interested')">Not interested</button>
                    <button class="sim-btn sim-btn-danger" onclick="sim('Put me on your do not call list')">Do Not Call</button>
                </div>
            </div>

            <div class="card">
                <div class="card-title">Local Synthetic Test Runner</div>
                <div class="controls" style="margin-bottom:8px;">
                    <select id="scenarioSelect">
                        <option value="happy">User-First Happy Path (Hello -> Part A &amp; B -> Age 72 -> Consent)</option>
                        <option value="card_clarify">Medicare Terminology Confusion + Card</option>
                        <option value="dnc">Do Not Call Immediate Suppression</option>
                        <option value="under65_dis">Under 65 + Voluntary Disability</option>
                    </select>
                    <button id="runScenarioBtn" class="btn btn-primary">Run Scenario</button>
                </div>
                <div id="scenarioResult" style="font-size:0.76rem; color:#374151;">Select a scenario to run end-to-end over WebSocket.</div>
            </div>
        </div>
    </div>
</div>

<script>
    let ws = null;
    const initialDemoStats = () => ({framesDelivered:0, lastCaptureMs:null, terminationReason:'not_observed',
        closeCode:null, inputLevel:0, playbackGapsMs:0, playbackUnderruns:0});
    const demoStats = initialDemoStats();
    let demoProcessing = {};
    let demoLatencySamples = [];
    function demoPercentile(values,p) {
        if(!values.length)return null;
        const sorted=[...values].sort((a,b)=>a-b);
        return Math.round(sorted[Math.max(0,Math.ceil(p*sorted.length)-1)]);
    }
    let demoRenderMs = 0;
    function renderDemoDiagnostics(force=false) {
        if (!window.lisaHelenaDemo || !$('demoDiagnosticsEnabled').checked) return;
        if (!force && performance.now()-demoRenderMs < 500) return;
        demoRenderMs=performance.now();
        const track=mediaStream?.getAudioTracks()[0];
        const actual=track?.getSettings?.() || {};
        if(track) demoProcessing={echoCancellation:actual.echoCancellation ?? null,
            noiseSuppression:actual.noiseSuppression ?? null,autoGainControl:actual.autoGainControl ?? null};
        const supported=navigator.mediaDevices?.getSupportedConstraints?.() || {};
        $('demoDiagnosticsText').textContent=JSON.stringify({...demoStats,
            frameAgeMs:demoStats.lastCaptureMs===null?null:Math.round(performance.now()-demoStats.lastCaptureMs),
            audioContext:audioContext?.state || 'not_open',trackState:track?.readyState || 'not_open',
            trackMuted:track?.muted ?? null,
            browserProcessing:demoProcessing,
            supported:{echoCancellation:!!supported.echoCancellation,noiseSuppression:!!supported.noiseSuppression,
                autoGainControl:!!supported.autoGainControl},
            selectedProfile:$('audioPipeline').value,interactionMode:$('modeSelect').value,
            playback:isPlayingQueue?'playing':'idle',pendingDecodes,activeAudioSources:activeSources.size,
            scheduledAudioMs:audioContext?Math.max(0,Math.round((nextScheduledEndTime-audioContext.currentTime)*1000)):0,
            responseSamples:demoLatencySamples.length,responseMedianMs:demoPercentile(demoLatencySamples,.5),
            responseP95Ms:demoPercentile(demoLatencySamples,.95),
            wsBufferedBytes:ws?.bufferedAmount ?? 0},null,2);
    }
    function observeDemoMessage(msg) {
        if (!window.lisaHelenaDemo) return;
        if(msg.type==='smart_mic') {
            if(demoStats.vad!==msg.gate_state)demoStats.vadTransitions=(demoStats.vadTransitions||0)+1;
            Object.assign(demoStats,{noiseLevel:msg.noise_floor,
            vad:msg.gate_state,speechProbability:msg.speech_probability,gateRejection:msg.last_rejection_reason,
            processedLevel:msg.processed_rms,gateBytes:msg.audio_bytes_sent,providerBytes:msg.provider_audio_bytes_sent,
            echoBlocked:msg.echo_blocked});
        }
        if(msg.type==='state') Object.assign(demoStats,{stt:msg.stt_conn_status,
            interimEvents:msg.demo_diagnostics?.interim_events,finalEvents:msg.demo_diagnostics?.final_events,
            firstPlayableMs:msg.first_audio_ms,responseMs:msg.voice_to_voice_ms,
            providerFirstByteMs:msg.demo_diagnostics?.tts_first_byte_ms,
            serverEosToAudioMs:msg.server_eos_to_audio_ms,audioDropped:msg.audio_dropped,
            interruptionReason:msg.interruption_reason,sttFinalizationMs:msg.stt_finalization_ms,
            endpointingMs:msg.endpointing_latency_ms,engineMs:msg.engine_latency_ms});
        if(msg.type==='meta' && msg.final_outcome) demoStats.terminationReason='conversation_terminal';
        renderDemoDiagnostics();
    }
    let audioContext = null;
    let mediaStream = null;
    let processor = null;
    let micMuted = false;
    let activeGenerationId = 0;
    const audioQueue = [];
    let isPlayingQueue = false;
    let currentSourceNode = null;
    let playbackVolume = 1.0;
    let packetsTx = 0;
    let packetsRx = 0;
    let pushToTalkPressed = false;
    let pendingPttRelease = false;
    let pttReleaseTimer = null;
    let browserSessionEpoch=0;
    let startupReadySentEpoch=-1;
    let sessionStarting=false;
    let playbackEpoch = 0;
    let lastVoicedMs = null;
    let speechActive = false;
    let lastSpeechFeedbackMs = 0;
    let streamEndedGen = -1;
    const generationTiming = new Map();
    let generationSpeechEndMs = null;
    const pipelineTrace = [];
    function browserTiming(event, extra = {}) {
        const row = {type: 'browser_timing', event, browser_ms: performance.now(), generation_id: activeGenerationId, ...extra};
        pipelineTrace.push(row);
        if (pipelineTrace.length > 300) pipelineTrace.shift();
        if (ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify(row));
    }
    function observeInput(pcm) {
        if (isPlayingQueue) return;
        let sum = 0;
        for (const v of pcm) sum += v * v;
        const voiced = Math.sqrt(sum / Math.max(1, pcm.length)) > 380;
        if (voiced) {
            lastVoicedMs = performance.now();
            if (!speechActive) browserTiming('speech_detected');
            speechActive = true;
            $('sessionUiStatus').textContent = 'Speech detected';
        } else if (speechActive && performance.now() - lastVoicedMs > 180) {
            speechActive = false;
            browserTiming('last_voiced_audio', {last_voiced_ms: lastVoicedMs});
            $('sessionUiStatus').textContent = 'Finalizing';
        }
    }
    function finishPlayback(genId) {
        if (genId !== activeGenerationId || streamEndedGen !== genId || activeSources.size || pendingDecodes) return;
        isPlayingQueue = false;
        nextScheduledEndTime = 0;
        $('speakStatus').textContent = 'Idle';
        if (ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify({type: 'playback_done', generation_id: genId}));
    }

    const $ = (id) => document.getElementById(id);
    try {
        const saved=localStorage.getItem('lisa.initiation.mode.v1');
        $('initiationMode').value=['bot_first','user_first'].includes(saved)?saved:'bot_first';
    } catch(_) {$('initiationMode').value='bot_first';}
    $('initiationMode').onchange=()=>{try{localStorage.setItem('lisa.initiation.mode.v1',$('initiationMode').value);}catch(_) {}};
    function reportStartupReady() {
        if(startupReadySentEpoch===browserSessionEpoch || !ws || ws.readyState!==WebSocket.OPEN
           || audioContext?.state!=='running' || !processor || !mediaStream?.getAudioTracks()[0])return;
        startupReadySentEpoch=browserSessionEpoch;
        ws.send(JSON.stringify({type:'startup_ready',sessionEpoch:browserSessionEpoch,
            microphoneReady:true,playbackReady:true}));
        browserTiming('browser_audio_pipeline_ready');
    }

    function persistMicProfile() {
        try { localStorage.setItem('lisa.microphone.profile.v1', JSON.stringify({profile:$('micProfile').value,
            strength:$('suppressionStrength').value, enhancement:$('enhancementBackend').value})); } catch (_) {}
    }
    function applyMicProfile() {
        const profile=$('micProfile').value;
        const defaults={quiet:[.65,'light'],office:[.70,'balanced'],high_noise:[.75,'strong'],legacy:[.70,'balanced']};
        const preset=defaults[profile] || defaults.office;
        $('vadThreshold').value=String(preset[0]);$('vadThresholdValue').textContent=preset[0].toFixed(2);
        $('suppressionStrength').value=preset[1];
        $('enhancementBackend').value=profile==='legacy'?'none':'gtcrn';
        $('nativeNoiseToggle').checked=profile==='legacy';
        $('extraDenoiseToggle').checked=false;
        $('micProfileHint').textContent=profile==='high_noise' ? 'High Noise: use a close microphone. Calibration can reject softer speech; use Push-to-Talk if needed.' : profile==='quiet' ? 'Quiet Room preserves softer speech; background voices may activate it.' : 'Office Mode balances quiet speech and noise filtering. Background voices may still be accepted.';
        persistMicProfile();sendSmartSettings({reset:true});
    }
    // Persist only preferences: never calibration statistics, recordings or voiceprints.
    try {
        const saved=JSON.parse(localStorage.getItem('lisa.microphone.profile.v1') || 'null');
        if(saved && ['quiet','office','high_noise','legacy'].includes(saved.profile)) {
            $('micProfile').value=saved.profile;applyMicProfile();
            if(['light','balanced','strong'].includes(saved.strength)) $('suppressionStrength').value=saved.strength;
            if(['none','gtcrn'].includes(saved.enhancement)) $('enhancementBackend').value=saved.enhancement;
            persistMicProfile();
        }
    } catch (_) {}
    function applyAudioPipeline() {
        const experimental=$('audioPipeline').value==='experimental';
        const quiet=$('audioPipeline').value==='quiet_speech';
        $('voiceIsolation').checked=false;$('voiceIsolation').disabled=experimental;
        for(const id of ['micProfile','suppressionStrength','enhancementBackend','autoCalibrateMic','calibrateMic','extraDenoiseToggle','closeTalkToggle','vadThreshold','neuralVadToggle','smartMicToggle','nativeNoiseToggle']) $(id).disabled=!experimental;
        $('autoCalibrateMic').checked=false;
        $('extraDenoiseToggle').checked=false;$('closeTalkToggle').checked=false;
        $('smartMicToggle').checked=true;$('neuralVadToggle').checked=true;
        if(experimental) {
            $('micProfile').value='office';applyMicProfile();
        } else {
            $('micProfile').value='legacy';$('enhancementBackend').value='none';
            $('nativeNoiseToggle').checked=true;$('vadThreshold').value='0.70';$('vadThresholdValue').textContent='0.70';
            $('micProfileHint').textContent='Original Phase 9 speech detection settings. Background voices can still be recognized.';
        }
        $('pipelineHelp').textContent=experimental ? 'Experimental: GTCRN and optional calibrated foreground filtering. May suppress valid speech; switch back to Stable if detection worsens.' : 'Browser AEC + noise suppression, original Phase 9 Silero gate; no GTCRN, volume rejection or adaptive thresholds. Calibration is disabled.';
        if(quiet) {
            $('pipelineHelp').textContent='Quiet Speech (Experimental): Silero, bounded gain up to 8×, 448 ms pre-roll and continuous speech PCM. Browser echo cancellation and noise suppression remain on. Recognition can still miss words or accept background speakers. Compare transcripts and latency; use Stable if worse.';
            $('micProfileHint').textContent='Experimental quiet-speech recovery; unchanged onset and endpoint timing. No speaker identification or accuracy guarantee.';
        }
        $('nativeNoiseToggle').onchange?.();sendSmartSettings({reset:true});
    }
    // Never auto-restore an experimental pipeline, including old Phase 10 saved preferences.
    $('audioPipeline').value='phase9';applyAudioPipeline();
    $('audioPipeline').onchange=applyAudioPipeline;
    $('micProfile').onchange=() => {applyMicProfile();$('nativeNoiseToggle').onchange?.();};
    for(const id of ['suppressionStrength','enhancementBackend']) $(id).onchange=()=>{persistMicProfile();sendSmartSettings({reset:true});};

    function sendSmartSettings(extra = {}) {
        if (!ws || ws.readyState !== WebSocket.OPEN) return;
        ws.send(JSON.stringify({type:'smart_mic', enabled:$('smartMicToggle').checked,
            pipeline:$('audioPipeline').value || 'phase9',
            reviewSpeech:$('reviewSpeech').checked,
            profile:$('micProfile').value || 'office',strength:$('suppressionStrength').value || 'balanced',
            enhancement:$('enhancementBackend').value || 'gtcrn',
            neural:$('neuralVadToggle').checked, denoise:$('extraDenoiseToggle').checked,
            threshold:parseFloat($('vadThreshold').value), pushToTalk:$('pttToggle').checked,
            closeTalk:$('closeTalkToggle').checked, echoTailMs:parseInt($('echoTailMs').value,10) || 250,
            muted:micMuted, pttPressed:pushToTalkPressed || pendingPttRelease, ...extra}));
    }
    function showDeviceSettings() {
        const track = mediaStream?.getAudioTracks()[0];
        const actual = track?.getSettings() || {};
        const label = v => v === undefined ? 'Unknown' : (v ? 'On' : 'Off');
        $('actualMicSettings').textContent = `${label(actual.echoCancellation)} / ${label(actual.noiseSuppression)} / ${label(actual.autoGainControl)}`;
        $('actualMicDetails').textContent = `${track?.label || 'Unidentified device'} / ${actual.sampleRate ?? 'Unknown'} Hz / ${actual.channelCount ?? 'Unknown'} channel(s)`;
        browserTiming('microphone_actual_settings', {settings:actual});
        const requested=$('inputDevice').value;
        $('deviceVerification').textContent=!track ? 'No active microphone' : requested ? (actual.deviceId===requested ? 'Selected device verified by track settings' : 'Selected device could not be verified') : `System default resolved to: ${track.label || 'Unidentified device'}`;
        $('isolationStatus').textContent=actual.voiceIsolation===true ? 'Platform reports isolation On — effectiveness unverified' : actual.voiceIsolation===false ? 'Platform isolation Off' : 'Isolation unsupported or status unavailable';
    }
    function inputConstraints() {
        const result={echoCancellation:true,noiseSuppression:$('nativeNoiseToggle').checked,
            autoGainControl:$('agcToggle').checked,channelCount:1};
        if($('inputDevice').value) result.deviceId={exact:$('inputDevice').value};
        const supported=typeof navigator!=='undefined' && navigator.mediaDevices?.getSupportedConstraints?.();
        if(supported?.voiceIsolation) result.voiceIsolation=$('voiceIsolation').checked ? {exact:true} : false;
        return result;
    }
    async function refreshMicrophones() {
        if(typeof navigator==='undefined' || !navigator.mediaDevices?.enumerateDevices) return;
        try {
            const selected=$('inputDevice').value;
            const devices=await navigator.mediaDevices.enumerateDevices();
            const options=[['','System default'],...devices.filter(d=>d.kind==='audioinput').map((d,i)=>[d.deviceId,d.label || `Microphone ${i+1} (permission needed for label)`])];
            $('inputDevice').replaceChildren(...options.map(([value,label])=>{const o=document.createElement('option');o.value=value;o.textContent=label;return o;}));
            $('inputDevice').value=options.some(([v])=>v===selected)?selected:'';
            const supported=navigator.mediaDevices.getSupportedConstraints?.().voiceIsolation===true;
            $('voiceIsolation').disabled=!supported || $('audioPipeline').value==='experimental';
            if(!supported) {$('voiceIsolation').checked=false;$('isolationStatus').textContent='Not supported by this browser — no isolation applied';}
        } catch(e) {$('deviceVerification').textContent='Device list unavailable: '+e.message;}
    }
    async function openSelectedMicrophone() {
        const requested=$('inputDevice').value;
        let stream;
        try {stream=await navigator.mediaDevices.getUserMedia({audio:inputConstraints()});}
        catch(e) {
            if(!$('voiceIsolation').checked) throw e;
            $('voiceIsolation').checked=false;
            showError('sessionErrorBox','Platform isolation unavailable; retrying the selected microphone with Stable browser processing.');
            stream=await navigator.mediaDevices.getUserMedia({audio:inputConstraints()});
        }
        const track=stream.getAudioTracks()[0],actual=track?.getSettings() || {};
        if(requested && actual.deviceId!==requested) {
            stream.getTracks().forEach(t=>t.stop());
            throw new Error('Selected microphone was not verified; no substitute input was opened');
        }
        if($('voiceIsolation').checked && actual.voiceIsolation!==true) {
            $('voiceIsolation').checked=false;
            try {await track.applyConstraints({voiceIsolation:false});}
            catch(e) {stream.getTracks().forEach(t=>t.stop());throw e;}
            showError('sessionErrorBox','Isolation was not verified; it has been turned off.');
        }
        return stream;
    }
    $('refreshDevices').onclick=refreshMicrophones;
    if(typeof navigator!=='undefined' && navigator.mediaDevices) {
        navigator.mediaDevices.addEventListener?.('devicechange',refreshMicrophones);
        refreshMicrophones();
    }
    for (const id of ['smartMicToggle','neuralVadToggle','extraDenoiseToggle','closeTalkToggle','pttToggle','vadThreshold','echoTailMs']) {
        $(id).onchange = () => {
            if (!$('neuralVadToggle').checked && $('smartMicToggle').checked) $('pttToggle').checked = true;
            $('vadThresholdValue').textContent = parseFloat($('vadThreshold').value).toFixed(2);
            sendSmartSettings({reset:true});
        };
    }
    for (const id of ['nativeNoiseToggle','agcToggle']) $(id).onchange = async () => {
        const track = mediaStream?.getAudioTracks()[0];
        if (track) {
            try { await track.applyConstraints(inputConstraints()); }
            catch (e) { showError('sessionErrorBox', 'Microphone constraint unavailable: '+e.message); }
            showDeviceSettings();
        }
    };
    $('calibrateMic').onclick = () => sendSmartSettings({calibrate:true});
    $('voiceIsolation').onchange=async()=>{
        await $('nativeNoiseToggle').onchange();
        const track=mediaStream?.getAudioTracks()[0];
        if(track && $('voiceIsolation').checked && track.getSettings().voiceIsolation!==true) {
            $('voiceIsolation').checked=false;
            try {await track.applyConstraints({voiceIsolation:false});} catch(e) {showError('sessionErrorBox',e.message);}
            showDeviceSettings();showError('sessionErrorBox','Isolation is not verified on this input. Check actual track status; no isolation benefit is claimed.');
        }
    };
    let speechReviewRevision=0;
    $('reviewSpeech').onchange=()=>sendSmartSettings();
    $('acceptSpeechReview').onclick=()=>ws?.readyState===WebSocket.OPEN && ws.send(JSON.stringify({type:'speech_review',action:'accept',revision:speechReviewRevision}));
    $('retrySpeechReview').onclick=()=>ws?.readyState===WebSocket.OPEN && ws.send(JSON.stringify({type:'speech_review',action:'retry',revision:speechReviewRevision}));
    const pressPushToTalk=()=>{clearTimeout(pttReleaseTimer);pendingPttRelease=false;pushToTalkPressed=true;sendSmartSettings();};
    $('pttButton').onpointerdown = e => { e.target.setPointerCapture?.(e.pointerId);pressPushToTalk(); };
    const releasePushToTalk = () => { clearTimeout(pttReleaseTimer);pendingPttRelease=false;pushToTalkPressed=false;sendSmartSettings(); };
    const finishPushToTalk = () => {
        // Deliver the last capture buffer before the ordered release marker.
        // Cancellation/focus loss still releases immediately. The 150 ms cap
        // prevents a suspended capture callback from leaving the hold active.
        if(!processor || !mediaStream || !$('pttToggle').checked) return releasePushToTalk();
        pushToTalkPressed=false;pendingPttRelease=true;
        clearTimeout(pttReleaseTimer);pttReleaseTimer=setTimeout(releasePushToTalk,150);
    };
    $('pttButton').onpointerup = finishPushToTalk;
    $('pttButton').onpointercancel = releasePushToTalk;
    $('pttButton').onlostpointercapture=()=>{if(!pendingPttRelease)releasePushToTalk();};
    $('pttButton').onblur=releasePushToTalk;
    $('pttButton').onkeydown = e => { if(e.key===' ' || e.key==='Enter') { e.preventDefault();pressPushToTalk(); } };
    $('pttButton').onkeyup = e => {if(e.key===' ' || e.key==='Enter') {e.preventDefault?.();finishPushToTalk();}};
    window.addEventListener?.('blur',releasePushToTalk);
    document.addEventListener?.('visibilitychange',()=>{if(document.hidden)releasePushToTalk();});

    function logMsg(text, type = 'meta') {
        const box = $('messages');
        const div = document.createElement('div');
        if (type === 'user') {
            div.className = 'msg msg-user';
            div.innerHTML = `<strong>Caller:</strong> ${escapeHtml(text)}`;
        } else if (type === 'bot') {
            div.className = 'msg msg-bot';
            div.innerHTML = `<strong>Lisa:</strong> ${escapeHtml(text)}`;
        } else {
            div.className = 'msg-meta';
            div.textContent = text;
        }
        box.appendChild(div);
        box.scrollTop = box.scrollHeight;
    }

    function escapeHtml(str) {
        return str.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');
    }

    function showError(boxId, msg) {
        const el = $(boxId);
        if (!msg) { el.style.display = 'none'; el.textContent = ''; return; }
        el.textContent = msg;
        el.style.display = 'block';
    }

    function sim(txt) {
        if (!ws || ws.readyState !== WebSocket.OPEN) return;
        $('userMsg').value = txt;
        $('sendBtn').click();
    }

    // Linear resample Float32 from inputRate (e.g. 48000 Hz) to 16000 Hz mono PCM16
    function downsampleTo16kPCM16(float32Input, inputRate) {
        const targetRate = 16000;
        if (inputRate === targetRate) {
            const out = new Int16Array(float32Input.length);
            for (let i = 0; i < float32Input.length; i++) {
                const s = Math.max(-1, Math.min(1, float32Input[i]));
                out[i] = s < 0 ? s * 0x8000 : s * 0x7FFF;
            }
            return out;
        }
        const ratio = inputRate / targetRate;
        const newLength = Math.round(float32Input.length / ratio);
        const out = new Int16Array(newLength);
        for (let i = 0; i < newLength; i++) {
            const pos = i * ratio;
            const idx = Math.floor(pos);
            const frac = pos - idx;
            const s0 = float32Input[idx] || 0;
            const s1 = float32Input[Math.min(idx + 1, float32Input.length - 1)] || 0;
            const interp = Math.max(-1, Math.min(1, s0 + (s1 - s0) * frac));
            out[i] = interp < 0 ? interp * 0x8000 : interp * 0x7FFF;
        }
        return out;
    }

    const activeSources = new Set();
    let nextScheduledEndTime = 0;
    let pendingDecodes = 0;
    const reportedStartGens = new Set();
    let decodeChain = Promise.resolve();

    function stopAllPlayback() {
        playbackEpoch += 1;
        streamEndedGen = -1;
        decodeChain = Promise.resolve();
        reportedStartGens.clear();
        generationTiming.clear();
        audioQueue.length = 0;
        nextScheduledEndTime = 0;
        pendingDecodes = 0;
        activeSources.forEach((src) => {
            try { src.onended = null; src.stop(0); } catch (_) {}
        });
        activeSources.clear();
        currentSourceNode = null;
        isPlayingQueue = false;
        $('speakStatus').textContent = 'Stopped';
    }

    async function ensureAudioContext() {
        if (!audioContext) {
            audioContext = new (window.AudioContext || window.webkitAudioContext)();
        }
        if (audioContext.state === 'suspended') await audioContext.resume();
        return audioContext;
    }

    function enqueueAudio(arrayBuffer, genId) {
        if (genId < activeGenerationId) return;
        const epoch = playbackEpoch;
        const receivedMs = performance.now();
        if (!generationTiming.has(genId)) generationTiming.set(genId, {receivedMs, speechEndMs: generationSpeechEndMs});
        pendingDecodes += 1;
        // Decode eagerly in arrival order and schedule gaplessly on AudioContext clock
        decodeChain = decodeChain.then(async () => {
            try {
                if (genId !== activeGenerationId || epoch !== playbackEpoch) return;
                const ctx = await ensureAudioContext();
                const decoded = await ctx.decodeAudioData(arrayBuffer.slice(0));
                if (genId !== activeGenerationId || epoch !== playbackEpoch) return;

                const source = ctx.createBufferSource();
                const gain = ctx.createGain();
                gain.gain.value = playbackVolume;
                source.buffer = decoded;
                source.connect(gain);
                gain.connect(ctx.destination);

                const now = ctx.currentTime;
                // Demo: bounded initial lookahead absorbs modest arrival/decode jitter.
                // Subsequent segments remain contiguous; no per-packet padding.
                const lead = window.lisaHelenaDemo && nextScheduledEndTime === 0 ? 0.080 : 0.008;
                const startAt = Math.max(now + lead, nextScheduledEndTime);
                if(window.lisaHelenaDemo) {
                    demoStats.decodedAudioMs=Math.round(decoded.duration*1000);
                    demoStats.decodeReadyMs=performance.now()-receivedMs;
                }
                if(window.lisaHelenaDemo && nextScheduledEndTime>0 && startAt>nextScheduledEndTime) {
                    demoStats.playbackGapsMs+=Math.round((startAt-nextScheduledEndTime)*1000);
                    demoStats.playbackUnderruns+=1;
                }
                nextScheduledEndTime = startAt + decoded.duration;
                activeSources.add(source);
                currentSourceNode = source;
                browserTiming('browser_audio_scheduled', {audio_context_start: startAt});

                if (!reportedStartGens.has(genId) && ws && ws.readyState === WebSocket.OPEN) {
                    reportedStartGens.add(genId);
                    // Wait until the audio clock reaches the scheduled output time. This is an
                    // output-timeline estimate, not a claim that a physical speaker was measured.
                    const reportStarted = () => {
                        if (epoch !== playbackEpoch || genId !== activeGenerationId) return;
                        const outputDelay = (ctx.outputLatency || ctx.baseLatency || 0);
                        const leftMs = (startAt + outputDelay - ctx.currentTime) * 1000;
                        if (ctx.state !== 'running' || leftMs > 1) { setTimeout(reportStarted, Math.max(10, leftMs)); return; }
                        const nowMs = performance.now();
                        const timing = generationTiming.get(genId);
                        if(window.lisaHelenaDemo && timing.speechEndMs!=null && $('demoDiagnosticsEnabled').checked) {
                            demoLatencySamples.push(Math.max(0,nowMs-timing.speechEndMs));
                            if(demoLatencySamples.length>100)demoLatencySamples.shift();
                        }
                        $('pipelineLatency').textContent=timing.speechEndMs == null ? 'Speech-end timestamp unavailable' : `${Math.round(nowMs-timing.speechEndMs)} ms (browser output timeline estimate)`;
                        isPlayingQueue = true;
                        $('speakStatus').textContent = 'Speaking';
                        $('sessionUiStatus').textContent = 'Speaking';
                        if (ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify({
                            type: 'playback_started', generation_id: genId, browser_ms: nowMs,
                            receive_to_playback_ms: nowMs - timing.receivedMs,
                            speech_end_to_playback_ms: timing.speechEndMs == null ? null : nowMs - timing.speechEndMs,
                            measurement: 'browser_vad_to_output_timeline_estimate'
                        }));
                    };
                    setTimeout(reportStarted, Math.max(0, (startAt - ctx.currentTime) * 1000));
                }

                source.onended = () => {
                    activeSources.delete(source);
                    if (currentSourceNode === source) currentSourceNode = null;
                    finishPlayback(genId);
                };
                source.start(startAt);
            } catch (err) {
                showError('sessionErrorBox', 'Audio playback error: ' + err.message);
            } finally {
                if (epoch === playbackEpoch) {
                    pendingDecodes = Math.max(0, pendingDecodes - 1);
                    finishPlayback(genId);
                }
            }
        });
    }

    async function playBuffer(arrayBuffer, genId) {
        const ctx = await ensureAudioContext();
        try {
            const decoded = await ctx.decodeAudioData(arrayBuffer.slice(0));
            if (genId < activeGenerationId) return;
            const source = ctx.createBufferSource();
            const gain = ctx.createGain();
            gain.gain.value = playbackVolume;
            source.buffer = decoded;
            source.connect(gain);
            gain.connect(ctx.destination);
            currentSourceNode = source;
            return new Promise((resolve) => {
                source.onended = () => {
                    if (currentSourceNode === source) currentSourceNode = null;
                    resolve();
                };
                source.start(0);
            });
        } catch (err) {
            showError('sessionErrorBox', 'Audio playback error: ' + err.message);
        }
    }

    async function loadVoices() {
        try {
            const res = await fetch('/voices');
            const data = await res.json();
            const sel = $('voiceSelect');
            sel.innerHTML = '';
            (data.profiles || []).forEach((p) => {
                const opt = document.createElement('option');
                opt.value = p.profile_id;
                opt.textContent = p.label + (p.available ? '' : ' [Disabled]');
                sel.appendChild(opt);
            });
            const savedVoice = localStorage.getItem('lisa_voice_profile');
            if (savedVoice && [...sel.options].some(o => o.value === savedVoice)) {
                sel.value = savedVoice;
            }
            const savedRate = localStorage.getItem('lisa_speech_rate');
            if (savedRate) {
                $('rateSlider').value = savedRate;
                $('rateVal').textContent = parseFloat(savedRate).toFixed(2) + 'x';
            }
            updateVoiceBadges(data.profiles || []);
            if (window.lisaHelenaDemo) {
                sel.value = 'default_synthetic';
                sel.disabled = true;
                $('rateSlider').value = '1.0';
                $('rateSlider').disabled = true;
                $('rateVal').textContent = 'Helena 1.15× (provider)';
                $('dispRate').textContent = 'Helena 1.15×';
            }
        } catch (e) {
            showError('voiceErrorBox', 'Failed to load voices: ' + e.message);
        }
    }

    function updateVoiceBadges(profiles) {
        const selectedId = $('voiceSelect').value || 'default_synthetic';
        const p = profiles.find(x => x.profile_id === selectedId);
        if (!p) return;
        const badge = $('voiceAuthBadge');
        if (!p.is_custom) {
            badge.className = 'badge badge-ok';
            badge.textContent = 'Licensed Synthetic';
        } else if (p.authorized && p.voice_id_configured) {
            badge.className = 'badge badge-ok';
            badge.textContent = 'Custom Authorized';
        } else {
            badge.className = 'badge badge-warn';
            badge.textContent = 'Unauthorized (Fallback Active)';
        }
    }

    $('voiceSelect').onchange = async () => {
        localStorage.setItem('lisa_voice_profile', $('voiceSelect').value);
        const res = await fetch('/voices');
        const data = await res.json();
        updateVoiceBadges(data.profiles || []);
        if (ws && ws.readyState === WebSocket.OPEN) {
            ws.send(JSON.stringify({ type: 'control', voiceProfileId: $('voiceSelect').value }));
        }
    };

    $('sttSelect').onchange = () => {
        const [prov, mod] = $('sttSelect').value.split('|');
        if (ws && ws.readyState === WebSocket.OPEN) {
            ws.send(JSON.stringify({ type: 'control', sttProvider: prov, sttModel: mod }));
        }
    };

    $('modeSelect').onchange = () => {
        if (ws && ws.readyState === WebSocket.OPEN) {
            ws.send(JSON.stringify({ type: 'control', interactionMode: $('modeSelect').value }));
        }
    };

    $('endpointingSelect').onchange = () => {
        const epVal = parseInt($('endpointingSelect').value, 10) || 650;
        if (ws && ws.readyState === WebSocket.OPEN) {
            ws.send(JSON.stringify({ type: 'control', endpointingMs: epVal }));
        }
    };

    $('diagToggle').onchange = () => {
        if (ws && ws.readyState === WebSocket.OPEN) {
            ws.send(JSON.stringify({ type: 'control', diagnosticsMode: $('diagToggle').checked }));
        }
    };

    $('strictDgToggle').onchange = () => {
        if (ws && ws.readyState === WebSocket.OPEN) {
            ws.send(JSON.stringify({ type: 'control', strictDeepgram: $('strictDgToggle').checked }));
        }
    };

    $('rateSlider').oninput = (e) => {
        const val = parseFloat(e.target.value);
        localStorage.setItem('lisa_speech_rate', val.toFixed(2));
        $('rateVal').textContent = val.toFixed(2) + 'x';
        const pct = Math.round((val - 1.0) * 100);
        const rateStr = (pct >= 0 ? '+' : '') + pct + '%';
        $('dispRate').textContent = rateStr;
        if (ws && ws.readyState === WebSocket.OPEN) {
            ws.send(JSON.stringify({ type: 'control', speechRate: rateStr }));
        }
    };

    $('volSlider').oninput = (e) => {
        playbackVolume = parseFloat(e.target.value);
        $('volVal').textContent = Math.round(playbackVolume * 100) + '%';
    };

    $('previewVoiceBtn').onclick = async () => {
        showError('voiceErrorBox', '');
        const text = $('previewText').value.trim();
        if (!text) return;
        const val = parseFloat($('rateSlider').value);
        const pct = Math.round((val - 1.0) * 100);
        const rateStr = (pct >= 0 ? '+' : '') + pct + '%';
        try {
            const res = await fetch('/voices/preview', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    text,
                    profile_id: $('voiceSelect').value || 'default_synthetic',
                    rate: rateStr,
                })
            });
            $('genLatency').textContent = (res.headers.get('X-Generation-Latency-Ms') || '-') + ' ms';
            $('firstAudioLatency').textContent = (res.headers.get('X-First-Audio-Latency-Ms') || '-') + ' ms';
            $('ttsProviderStatus').textContent = res.headers.get('X-TTS-Provider') || 'Ready';
            const warn = res.headers.get('X-TTS-Warning');
            if (warn) showError('voiceErrorBox', warn);
            const buf = await res.arrayBuffer();
            await playBuffer(buf, activeGenerationId);
        } catch (err) {
            showError('voiceErrorBox', 'Preview failed: ' + err.message);
        }
    };

    $('startBtn').onclick = async () => {
        if(sessionStarting || (ws && ws.readyState===WebSocket.OPEN))return;
        sessionStarting=true;$('startBtn').disabled=true;$('initiationMode').disabled=true;$('audioPipeline').disabled=true;
        browserSessionEpoch=0;startupReadySentEpoch=-1;
        $('pipelineFinal').textContent='—';
        $('pipelineLatency').textContent='Awaiting a measured turn';
        $('pipelineDiagnostic').textContent='Waiting for microphone telemetry';
        $('pipelineThresholds').textContent='—';
        $('smartMicLevels').textContent='—';
        showError('sessionErrorBox', '');
        packetsTx = 0;
        if(window.lisaHelenaDemo) {
            for(const key of Object.keys(demoStats)) delete demoStats[key];
            Object.assign(demoStats,initialDemoStats());demoProcessing={};demoLatencySamples=[];
        }
        packetsRx = 0;
        lastVoicedMs = null;
        browserTiming('session_initialization_started');
        $('packetsTxRx').textContent = '0 / 0';
        if (!audioContext) {
            audioContext = new (window.AudioContext || window.webkitAudioContext)();
        }
        try {if (audioContext.state === 'suspended') await audioContext.resume();}
        catch(e) {sessionStarting=false;$('startBtn').disabled=false;$('initiationMode').disabled=false;$('audioPipeline').disabled=false;showError('sessionErrorBox','Playback could not be initialized: '+e.message);return;}
        $('browserSr').textContent = audioContext.sampleRate + ' Hz';

        try {
            mediaStream = await openSelectedMicrophone();
            $('inputDevice').disabled=true;
            await refreshMicrophones();
            $('micPerm').textContent = 'Granted';
            browserTiming('microphone_ready');
            $('sessionUiStatus').textContent = 'Microphone ready';
            const track = mediaStream.getAudioTracks()[0];
            showDeviceSettings();
            $('micDevice').textContent = track ? (track.label || 'Default Mic') : 'Active';
        } catch (err) {
            $('micPerm').textContent = 'Denied / Unavailable';
            showError('sessionErrorBox', 'Microphone unavailable (' + err.message + '). ' + ($('initiationMode').value==='bot_first' ? 'Bot-First requires microphone readiness. End the session and choose User-First for text-only testing.' : 'Text mode active.'));
        }

        const proto = location.protocol === 'https:' ? 'wss' : 'ws';
        ws = new WebSocket(`${proto}://${location.host}/ws/browser_${Date.now()}`);
        ws.binaryType = 'arraybuffer';
        const sessionSocket=ws;
        let socketOpened=false;

        ws.onopen = () => {
            if(ws!==sessionSocket || socketOpened)return;
            socketOpened=true;
            sendSmartSettings({reset:true,calibrate:$('autoCalibrateMic').checked});
            for (const row of pipelineTrace) ws.send(JSON.stringify(row));
            $('connStatus').innerHTML = '<span class="badge badge-ok">Connected</span>';
            $('startBtn').disabled = true;
            $('endBtn').disabled = false;
            $('resetBtn').disabled = false;
            $('muteBtn').disabled = !mediaStream;
            $('stopAudioBtn').disabled = false;
            $('sendBtn').disabled = false;
            $('sendAudioFileBtn').disabled = false;

            const val = parseFloat($('rateSlider').value);
            const pct = Math.round((val - 1.0) * 100);
            const [sttProv, sttMod] = $('sttSelect').value.split('|');
            ws.send(JSON.stringify({
                type: 'config',
                initiationMode:$('initiationMode').value,
                sampleRate: 16000,
                speechRate: (pct >= 0 ? '+' : '') + pct + '%',
                voiceProfileId: $('voiceSelect').value || 'default_synthetic',
                interactionMode: $('modeSelect').value,
                diagnosticsMode: $('diagToggle').checked,
                strictDeepgram: $('strictDgToggle').checked,
                sttProvider: sttProv,
                sttModel: sttMod,
                endpointingMs: parseInt($('endpointingSelect').value, 10) || 650,
            }));

            logMsg($('initiationMode').value==='bot_first' ? 'Preparing microphone, STT and playback for Lisa’s introduction...' : 'User-First Mode: listening silently for you to speak...');

            if (mediaStream) {
                const src = audioContext.createMediaStreamSource(mediaStream);
                processor = audioContext.createScriptProcessor(4096, 1, 1);
                processor.onaudioprocess = (e) => {
                    if(window.lisaHelenaDemo && ws!==sessionSocket)return;
                    if (micMuted || !ws || ws.readyState !== WebSocket.OPEN) return;
                    const inp = e.inputBuffer.getChannelData(0);
                    let sumSq = 0, peak = 0;
                    for (let i = 0; i < inp.length; i++) {sumSq += inp[i] * inp[i];peak=Math.max(peak,Math.abs(inp[i]));}
                    const rms = Math.sqrt(sumSq / inp.length) * 32767;
                    if(window.lisaHelenaDemo) {
                        demoStats.inputLevel=Math.round(rms);demoStats.lastCaptureMs=performance.now();
                        demoStats.inputPeak=Math.round(peak*32767);
                        demoStats.clippedFrames=(demoStats.clippedFrames||0)+(peak>=.999?1:0);
                    }
                    $('micLevelText').textContent = Math.round(rms);
                    $('micMeter').style.width = Math.min(100, Math.round(rms / 30)) + '%';

                    const pcm16 = downsampleTo16kPCM16(inp, audioContext.sampleRate);
                    if (!$('smartMicToggle').checked) observeInput(pcm16);
                    ws.send(JSON.stringify({type: 'audio_frame', captured_end_ms: performance.now()}));
                    ws.send(pcm16.buffer);
                    packetsTx += 1;
                    if(window.lisaHelenaDemo) {demoStats.framesDelivered=packetsTx;renderDemoDiagnostics();}
                    $('packetsTxRx').textContent = `${packetsTx} / ${packetsRx}`;
                    if(pendingPttRelease)releasePushToTalk();
                };
                src.connect(processor);
                processor.connect(audioContext.destination);
            }
            reportStartupReady();
        };

        ws.onmessage = async (event) => {
            if(ws!==sessionSocket)return;
            if (typeof event.data === 'string') {
                try {
                    const msg = JSON.parse(event.data);
                    observeDemoMessage(msg);
                    if(msg.type==='speech_review') {
                        speechReviewRevision=msg.revision;
                        $('speechReviewText').textContent=msg.text ? `Unverified: ${msg.text}` : (msg.message || 'No answer awaiting review');
                        $('acceptSpeechReview').disabled=!msg.text;$('retrySpeechReview').disabled=!msg.text;
                        return;
                    }
                    if (msg.type === 'smart_mic') {
                        $('pipelineDiagnostic').textContent=`${msg.pipeline || 'custom'} / ${msg.state_age_ms ?? 0} ms / ${msg.last_rejection_reason || 'none'}`;
                        $('pipelineThresholds').textContent=`${msg.activation_threshold} / ${msg.end_threshold} / ${msg.gate_recoveries ?? 0} (onset ${msg.minimum_onset_ms ?? 128} ms)`;
                        if(msg.pipeline==='quiet_speech') $('pipelineThresholds').textContent+=` / pre-roll ${msg.pre_roll_ms} ms / gain cap ${msg.output_gain_cap}× / continuous PCM ${msg.continuous_pcm ? 'On' : 'Off'}`;
                        const calibration={silence:'Remain silent for 3 seconds',speak:'Say: Hello, my test number is seventy four',settling:'Stop speaking to finish calibration',complete:'Complete — level reference stays in this session',retry_silence:'Retry: not enough confirmed silence',retry_speech:'Retry: no sustained speech detected',not_calibrated:'Optional — no recording retained'};
                        $('calibrationStatus').textContent=(calibration[msg.calibration_status] || 'Optional') + (['silence','speak'].includes(msg.calibration_status) ? ` (${Math.round(msg.calibration_phase_ms/1000)} s)` : '');
                        $('micQualityLevels').textContent=`${msg.normal_speech_rms ?? 'Unknown'} / ${msg.peak_speech_level ?? 'Unknown'} / ${msg.clipped_sample_percent ?? 0}%`;
                        $('micQualitySnr').textContent=`${msg.estimated_snr_db ?? 'Unknown'} dB / ${(msg.vad_probability_p10_p50_p90 || []).join(' / ')}`;
                        $('micEnhancementStatus').textContent=`${msg.enhancement || 'none'} / ${msg.suppression_strength || '-'} / ${msg.enhancement_compute_ms ?? 0} ms / ${msg.enhancement_delay_ms ?? 0} ms`;
                        $('smartMicLevels').textContent = `${msg.raw_rms} / ${msg.processed_rms}`;
                        $('smartMicProbability').textContent = `${msg.speech_probability} / ${msg.noise_floor}`;
                        $('smartMicGate').textContent = `${msg.gate_state} / ${msg.utterance_id} / ${msg.gate_epoch}`;
                        $('smartMicDurations').textContent = `${msg.accepted_speech_ms} ms / ${msg.rejected_noise_ms} ms`;
                        $('smartMicBytes').textContent = `${msg.audio_bytes_sent} / ${msg.audio_bytes_blocked} / ${msg.provider_audio_bytes_sent ?? 0}`;
                        $('smartMicTiming').textContent = `${msg.onset_detection_ms} / ${msg.vad_end_delay_ms} / ${msg.mean_vad_compute_ms} ms`;
                        $('vadStatus').textContent = `Neural probability ${msg.speech_probability}`;
                        $('speechActivityStatus').textContent = msg.gate_state === 'SPEECH_ACTIVE' ? 'Active' : 'Idle';
                        const labels = {WAITING_FOR_SPEECH:'Listening for speech', SPEECH_CANDIDATE:'Checking for speech', SPEECH_ACTIVE:'Speech detected', TRAILING_SILENCE:'Finishing utterance', FINALIZING:'Processing', GATE_CLOSED:'Listening for speech'};
                        $('smartMicStatus').textContent = micMuted ? 'Microphone muted' : msg.echo_blocked ? 'Lisa speaking' : labels[msg.gate_state] || 'Connection error';
                        if (msg.gate_state === 'WAITING_FOR_SPEECH' && msg.raw_rms > msg.noise_floor * 1.1 && msg.speech_probability < .1) $('smartMicStatus').textContent='Background noise filtered';
                        if (['silence','speak','settling'].includes(msg.calibration_status) && !micMuted) $('smartMicStatus').textContent='Calibrating locally — cloud speech gate closed';
                        return;
                    }
                    if (msg.type === 'stt') {
                        if (msg.partial !== undefined) $('partialStt').textContent = msg.partial || '-';
                        if (msg.final !== undefined) {
                            $('pipelineFinal').textContent=msg.final || '—';
                            $('finalStt').textContent = msg.final || '-';
                            $('accumulatedFinalStt').textContent = msg.final || '-';
                        }
                        if (msg.confidence !== undefined) $('sttConf').textContent = msg.confidence;
                        if (msg.vad !== undefined && !$('smartMicToggle').checked) {
                            $('vadStatus').textContent = msg.vad ? `Speech (${msg.rms})` : 'Silence';
                            $('speechActivityStatus').textContent = msg.vad ? 'Active' : 'Idle';
                        }
                        if (msg.packets_rx !== undefined) {
                            packetsRx = msg.packets_rx;
                            $('packetsTxRx').textContent = `${packetsTx} / ${packetsRx}`;
                        }
                        return;
                    }
                    if (msg.type === 'state') {
                        if(msg.session_epoch!==undefined) {browserSessionEpoch=msg.session_epoch;reportStartupReady();}
                        $('convState').textContent = msg.state;
                        if (msg.turn_phase) $('turnPhase').textContent = msg.turn_phase;
                        if (msg.session_ui_status) {
                            let sCls = 'badge badge-ok';
                            if (msg.session_ui_status === 'Connecting' || msg.session_ui_status === 'Processing') sCls = 'badge badge-warn';
                            $('sessionUiStatus').innerHTML = `<span class="${sCls}">${escapeHtml(msg.session_ui_status)}</span>`;
                        }
                        $('turnGenId').textContent = `${msg.turn_id || 0} / ${msg.generation_id || 0}`;
                        if (msg.first_turn_latency_ms !== undefined && msg.first_turn_latency_ms !== null) {
                            $('firstTurnLatency').textContent = msg.first_turn_latency_ms + ' ms';
                        } else if (msg.turn_id === 0) {
                            $('firstTurnLatency').textContent = '-';
                        }
                        if (msg.voice_to_voice_ms !== undefined && msg.voice_to_voice_ms !== null) {
                            $('v2vLatency').textContent = msg.voice_to_voice_ms + ' ms';
                        } else if (msg.turn_id === 0) {
                            $('v2vLatency').textContent = '-';
                        }
                        if (msg.endpointing_latency_ms !== undefined) $('epLatency').textContent = msg.endpointing_latency_ms + ' ms';
                        if (msg.stt_finalization_ms !== undefined) $('sttFinLatency').textContent = msg.stt_finalization_ms + ' ms';
                        if (msg.engine_latency_ms !== undefined) {
                            $('engLlmLatency').textContent = `${msg.engine_latency_ms} / ${msg.llm_latency_ms || 0} ms`;
                        }
                        if (msg.first_audio_ms !== undefined) $('ttsFirstAudioRow').textContent = msg.first_audio_ms + ' ms';
                        if (msg.browser_playback_ms !== undefined && msg.browser_playback_ms > 0) {
                            $('browserPlayLatency').textContent = msg.browser_playback_ms + ' ms';
                        }
                        if (msg.eos_latency_ms !== undefined) $('eosLatencyRow').textContent = msg.eos_latency_ms + ' ms';
                        if (msg.complete_response_latency_ms !== undefined && msg.complete_response_latency_ms !== null) {
                            $('completeRespLatency').textContent = msg.complete_response_latency_ms + ' ms';
                        } else if (msg.turn_id === 0) {
                            $('completeRespLatency').textContent = '-';
                        }
                        if (msg.endpointing_ms !== undefined) {
                            $('endpointingSetting').textContent = `${msg.endpointing_ms} ms (utt_end ${msg.utterance_end_ms || 1200} ms)`;
                        }
                        if (msg.speech_activity !== undefined && !$('smartMicToggle').checked) {
                            $('speechActivityStatus').textContent = msg.speech_activity ? 'Active' : 'Idle';
                        }
                        if (msg.continuation_window_status !== undefined) {
                            $('continuationStatus').textContent = msg.continuation_window_status;
                        }
                        if (msg.turn_completion_reason !== undefined) {
                            $('turnCompletionReason').textContent = msg.turn_completion_reason;
                        }
                        if (msg.combined_segments_count !== undefined) {
                            $('combinedSegmentsCount').textContent = `${msg.combined_segments_count} / ${msg.stt_segment_id || 0}`;
                        }
                        if (msg.detected_incomplete_sentence !== undefined) {
                            $('incompleteDetected').textContent = msg.detected_incomplete_sentence ? 'Yes' : 'No';
                        }
                        if (msg.response_cancellation_reason !== undefined) {
                            $('respCancelReason').textContent = msg.response_cancellation_reason;
                        }
                        if (msg.pending_utterance_buffer !== undefined) {
                            $('pendingUtteranceBuffer').textContent = msg.pending_utterance_buffer;
                        }
                        if (msg.accumulated_final_transcription !== undefined) {
                            $('accumulatedFinalStt').textContent = msg.accumulated_final_transcription;
                        }
                        if (msg.interim_transcription !== undefined) {
                            $('partialStt').textContent = msg.interim_transcription;
                        }
                        if (msg.response_mode) $('respGenMode').textContent = msg.response_mode;
                        if (msg.spoken_text_preview) $('spokenPreview').textContent = msg.spoken_text_preview;
                        if (msg.packets_rx !== undefined) {
                            packetsRx = msg.packets_rx;
                            $('packetsTxRx').textContent = `${packetsTx} / ${packetsRx}`;
                        }
                        if (msg.detected_intent) $('intentStatus').textContent = msg.detected_intent;
                        if (msg.stt_confidence !== null && msg.stt_confidence !== undefined) $('sttConf').textContent = msg.stt_confidence;
                        $('bargeStatus').textContent = `${msg.interruption_count || 0} / ${msg.interruption_reason || 'None'}`;
                        if (msg.final_outcome || msg.screening_outcome) {
                            $('outcomeStatus').textContent = `${msg.final_outcome || '-'} / ${msg.screening_outcome || '-'}`;
                        }
                        if (msg.requested_stt_provider) {
                            $('reqSttProvider').textContent = `${msg.requested_stt_provider} (${msg.requested_stt_model || '-'})`;
                        }
                        if (msg.stt_provider) $('sttProvider').textContent = msg.stt_provider;
                        if (msg.stt_model) $('sttModel').textContent = msg.stt_model;
                        if (msg.stt_conn_status) {
                            let bCls = 'badge';
                            if (msg.stt_conn_status === 'Connected' || msg.stt_conn_status === 'Connected (Offline Vosk)') bCls = 'badge badge-ok';
                            else if (msg.stt_conn_status.includes('Fallback') || msg.stt_conn_status === 'Connecting') bCls = 'badge badge-warn';
                            else if (msg.stt_conn_status.includes('Failed')) bCls = 'badge badge-err';
                            $('sttConnStatus').innerHTML = `<span class="${bCls}">${escapeHtml(msg.stt_conn_status)}</span>`;
                        }
                        if (msg.stt_fallback_reason) {
                            $('sttFallbackReason').textContent = msg.stt_fallback_reason;
                        } else if (msg.dg_request_id) {
                            $('sttFallbackReason').textContent = `None (req: ${msg.dg_request_id.slice(0, 12)}...)`;
                        } else {
                            $('sttFallbackReason').textContent = 'None';
                        }
                        if (!msg.last_error) showError('sessionErrorBox', '');
                        if (msg.stt_latency_ms !== undefined) $('sttLatency').textContent = `${msg.stt_latency_ms} / ${msg.eos_latency_ms || 0} ms`;
                        if (msg.utterance_duration_ms !== undefined) $('uttDur').textContent = msg.utterance_duration_ms + ' ms';
                        if (msg.technical_retries !== undefined) $('techRetries').textContent = msg.technical_retries;
                        if (msg.raw_transcript) $('rawStt').textContent = msg.raw_transcript;
                        if (msg.interpreted_candidate) $('candStt').textContent = msg.interpreted_candidate;
                        if (msg.contextual_correction_applied !== undefined) $('ctxCorr').textContent = msg.contextual_correction_applied ? 'Yes' : 'No';
                        if (msg.confirmation_required !== undefined) $('confReq').textContent = msg.confirmation_required ? 'Yes' : 'No';
                        if (msg.confirmed_fields) $('confFields').textContent = msg.confirmed_fields;
                        $('clarifInfo').textContent = `${msg.clarification_reason || '-'} / ${msg.clarification_retries || 0}`;
                        if (msg.speech_rate) $('dispRate').textContent = window.lisaHelenaDemo ? 'Helena 1.15×' : msg.speech_rate;
                        if (msg.tts_fallback !== undefined) {
                            const cacheLabel = msg.tts_cache_summary && msg.tts_cache_summary !== '-' ? msg.tts_cache_summary : (msg.tts_cached ? 'Hit' : 'Miss');
                            $('ttsFallbackStatus').textContent = `${cacheLabel} / ${msg.tts_fallback ? 'Yes' : 'No'}`;
                        }
                        if (msg.active_voice_id) $('activeVoiceId').textContent = `${msg.selected_voice_profile || ''} (${msg.active_voice_id})`;
                        if (msg.tts_provider) $('ttsProviderStatus').textContent = msg.tts_provider;
                        if (msg.latency_ms) $('respLatency').textContent = msg.latency_ms + ' ms';
                        if (msg.gen_latency_ms) $('genLatency').textContent = msg.gen_latency_ms + ' ms';
                        if (msg.first_audio_ms) $('firstAudioLatency').textContent = msg.first_audio_ms + ' ms';
                        if (msg.last_error) showError('sessionErrorBox', msg.last_error);
                        return;
                    }
                    if (msg.type === 'ctrl') {
                        if (msg.action === 'audio_end') {
                            streamEndedGen = msg.generation_id;
                            finishPlayback(msg.generation_id);
                        } else if (msg.action === 'stop_playback') {
                            activeGenerationId = msg.generation_id || (activeGenerationId + 1);
                            stopAllPlayback();
                        } else if (msg.action === 'generation') {
                            activeGenerationId = msg.generation_id;
                            generationSpeechEndMs = msg.from_voice ? (msg.speech_end_browser_ms ?? lastVoicedMs) : null;
                        } else if (msg.action === 'listening') {
                            $('speakStatus').textContent = 'Idle';
                        } else if (msg.action === 'processing') {
                            $('sessionUiStatus').textContent = 'Processing';
                        } else if (msg.action === 'speaking') {
                            $('speakStatus').textContent = 'Speaking';
                        }
                        return;
                    }
                    if (msg.type === 'transcript') {
                        logMsg(msg.text, msg.speaker);
                        return;
                    }
                    if (msg.type === 'error') {
                        if ((msg.message || '').includes('Smart Microphone')) $('smartMicStatus').textContent = 'Connection error — microphone gate closed';
                        showError('sessionErrorBox', msg.message);
                        return;
                    }
                } catch (_) {}
                logMsg(event.data);
            } else {
                const buf = event.data instanceof Blob ? await event.data.arrayBuffer() : event.data;
                enqueueAudio(buf, activeGenerationId);
            }
        };

        ws.onclose = (event) => {
            if(ws!==sessionSocket)return;
            if(window.lisaHelenaDemo) {
                demoStats.closeCode=event?.code ?? null;
                if(demoStats.terminationReason==='not_observed')demoStats.terminationReason='unexpected_transport_close';
                renderDemoDiagnostics(true);
            }
            $('connStatus').innerHTML = '<span class="badge badge-err">Disconnected</span>';
            cleanupSession();
        };
    };

    function cleanupSession() {
        sessionStarting=false;startupReadySentEpoch=-1;$('initiationMode').disabled=false;$('audioPipeline').disabled=false;
        clearTimeout(pttReleaseTimer);pendingPttRelease=false;pushToTalkPressed=false;$('inputDevice').disabled=false;
        $('acceptSpeechReview').disabled=true;$('retrySpeechReview').disabled=true;
        $('smartMicStatus').textContent = 'Connection error / disconnected';
        stopAllPlayback();
        $('sttConnStatus').textContent = 'Disconnected';
        $('sessionUiStatus').textContent = 'Disconnected';
        $('startBtn').disabled = false;
        $('endBtn').disabled = true;
        $('resetBtn').disabled = true;
        $('muteBtn').disabled = true;
        $('stopAudioBtn').disabled = true;
        $('sendBtn').disabled = true;
        $('sendAudioFileBtn').disabled = true;
        if (processor) { processor.disconnect(); processor = null; }
        if (mediaStream) { mediaStream.getTracks().forEach(t => t.stop()); mediaStream = null; }
    }

    $('endBtn').onclick = () => {
        if(window.lisaHelenaDemo) {
            demoStats.terminationReason='user_end_requested';renderDemoDiagnostics(true);
            if(ws?.readyState===WebSocket.OPEN)ws.send(JSON.stringify({type:'demo_end'}));
        }
        if (ws) ws.close();
    };
    $('resetBtn').onclick = () => {
        releasePushToTalk();
        if (ws && ws.readyState === WebSocket.OPEN) {
            stopAllPlayback();
            $('messages').innerHTML = '';
            ws.send(JSON.stringify({ type: 'control', action: 'reset' }));
            logMsg($('initiationMode').value==='bot_first' ? 'Session reset. Preparing a new introduction...' : 'Session reset (User-First Mode). Listening silently...');
        }
    };
    $('muteBtn').onclick = () => {
        releasePushToTalk();
        micMuted = !micMuted;
        sendSmartSettings({reset:true});
        $('smartMicStatus').textContent = micMuted ? 'Microphone muted' : 'Listening for speech';
        $('muteBtn').textContent = micMuted ? 'Unmute Mic' : 'Mute Mic';
    };
    $('stopAudioBtn').onclick = () => stopAllPlayback();

    $('sendBtn').onclick = () => {
        const txt = $('userMsg').value.trim();
        if (!txt || !ws || ws.readyState !== WebSocket.OPEN) return;
        ws.send(txt);
        $('userMsg').value = '';
    };
    $('userMsg').onkeypress = (e) => { if (e.key === 'Enter') $('sendBtn').click(); };

    $('sendAudioFileBtn').onclick = async () => {
        const file = $('audioFileInput').files[0];
        if (!file || !ws || ws.readyState !== WebSocket.OPEN) return;
        try {
            const arr = await file.arrayBuffer();
            const decoded = await audioContext.decodeAudioData(arr);
            const offline = new OfflineAudioContext(1, Math.ceil(decoded.duration * 16000), 16000);
            const src = offline.createBufferSource();
            src.buffer = decoded;
            src.connect(offline.destination);
            src.start(0);
            const rendered = await offline.startRendering();
            const ch = rendered.getChannelData(0);
            const chunkSamples = 4000;
            for (let off = 0; off < ch.length; off += chunkSamples) {
                const slice = ch.subarray(off, off + chunkSamples);
                const pcm16 = downsampleTo16kPCM16(slice, 16000);
                observeInput(pcm16);
                ws.send(JSON.stringify({type: 'audio_frame', captured_end_ms: performance.now()}));
                    ws.send(pcm16.buffer);
                packetsTx += 1;
                $('packetsTxRx').textContent = `${packetsTx} / ${packetsRx}`;
                await new Promise(r => setTimeout(r, slice.length / 16));
            }
            // Stream 1.2s trailing silence so Deepgram endpointing / UtteranceEnd / Flux EndOfTurn triggers cleanly
            const silentFrame = new Int16Array(1920);
            for (let s = 0; s < 10; s++) {
                if (!ws || ws.readyState !== WebSocket.OPEN) break;
                ws.send(silentFrame.buffer);
                packetsTx += 1;
                $('packetsTxRx').textContent = `${packetsTx} / ${packetsRx}`;
                await new Promise(r => setTimeout(r, 120));
            }
            logMsg('Streamed authorized test audio file: ' + file.name);
        } catch (err) {
            showError('sessionErrorBox', 'Audio file test error: ' + err.message);
        }
    };

    $('runScenarioBtn').onclick = async () => {
        const key = $('scenarioSelect').value;
        const scripts = {
            happy: ['Hello', 'I am doing good', 'Yes, go ahead', 'I have both Part A and Part B', 'I am 72', 'Yes, please connect me'],
            card_clarify: ['Hello', 'Doing great', 'Sure', 'I do not know what those are', 'Yes I have the red white and blue card', 'It says both', 'Sixty-eight', 'Yes'],
            dnc: ['Hello', 'Put me on your do not call list'],
            under65_dis: ['Hello', 'I am good, go ahead', 'I have Part A and B through disability', 'I am 58', 'Yes, connect me'],
        };
        const turns = scripts[key] || [];
        $('scenarioResult').textContent = 'Running scenario...';
        const proto = location.protocol === 'https:' ? 'wss' : 'ws';
        const testWs = new WebSocket(`${proto}://${location.host}/ws/ui_runner_${Date.now()}`);
        let idx = 0;
        let lastState = '';
        let lastBot = '';
        testWs.onopen = () => {
            if (idx < turns.length) testWs.send(turns[idx++]);
        };
        testWs.onmessage = (ev) => {
            if (typeof ev.data !== 'string') return;
            try {
                const m = JSON.parse(ev.data);
                if (m.type === 'state') {
                    lastState = m.state;
                    if (idx >= turns.length && (m.final_outcome || ['TRANSFER_READY','DO_NOT_CALL','CALL_COMPLETED','MANUAL_REVIEW','NOT_INTERESTED'].includes(m.state))) {
                        $('scenarioResult').textContent = `Completed (${key}) -> Final State: ${lastState} | Last Lisa: "${lastBot}"`;
                        testWs.close();
                    }
                }
                if (m.type === 'transcript' && m.speaker === 'bot') {
                    lastBot = m.text;
                    if (idx < turns.length) {
                        const nextInput = turns[idx++];
                        setTimeout(() => { if (testWs.readyState === WebSocket.OPEN) testWs.send(nextInput); }, 60);
                    }
                }
            } catch (_) {}
        };
    };

    if(window.lisaHelenaDemo) {
        const panel=document.createElement('details');panel.id='demoDiagnostics';
        panel.innerHTML='<summary>Demo audio diagnostics (no transcript retention)</summary><label><input type="checkbox" id="demoDiagnosticsEnabled"> Show numeric diagnostics</label> <button id="demoResumeAudio">Resume suspended audio</button><pre id="demoDiagnosticsText"></pre>';
        document.body.appendChild(panel);
        $('demoDiagnosticsEnabled').onchange=()=>{if(!$('demoDiagnosticsEnabled').checked)$('demoDiagnosticsText').textContent='';else renderDemoDiagnostics(true);};
        $('demoResumeAudio').onclick=async()=>{await ensureAudioContext();renderDemoDiagnostics(true);};
        setInterval(()=>renderDemoDiagnostics(),1000);
    }
    loadVoices();
</script>
</body>
</html>
"""
