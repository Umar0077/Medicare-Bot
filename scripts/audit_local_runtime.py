"""Offline runtime/model inventory. No installs, downloads or application startup."""
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import hashlib
import importlib.metadata as metadata
import json
import os
import platform
import subprocess


def main():
    os.chdir(ROOT)
    out=ROOT/'scratch/readiness';out.mkdir(parents=True,exist_ok=True)
    packages={d.metadata['Name']:d.version for d in metadata.distributions()}
    native={}
    for name in ('numpy','onnxruntime','miniaudio','vosk'):
        wheel=metadata.distribution(name).read_text('WHEEL') or ''
        native[name]=[line for line in wheel.splitlines() if line.startswith('Tag:')]
    check=subprocess.run([sys.executable,'-m','pip','check'],capture_output=True,text=True)
    files=[]
    for directory in ('assets','vosk-model-small-en-us-0.15','vosk-model-en-us-0.22','tests/fixtures'):
        for p in sorted((ROOT/directory).rglob('*')):
            if p.is_file():files.append({'path':p.relative_to(ROOT).as_posix(),'bytes':p.stat().st_size,'sha256':hashlib.sha256(p.read_bytes()).hexdigest()})
    from voicebot.smart_mic import SileroVAD,MODEL_SHA256,MODEL_PATH
    from voicebot.audio_enhancement import GTCRNEnhancer
    from voicebot.stt import VoskModelManager
    import numpy as np
    silero=SileroVAD();probability=silero.probability(np.zeros(512,np.float32))
    gtcrn=GTCRNEnhancer();wet,dry=gtcrn.process(np.zeros(512,np.float32))
    vosk=VoskModelManager()
    report={'platform':platform.platform(),'python':platform.python_version(),
            'packages':dict(sorted(packages.items())),'installed_native_wheel_tags':native,
            'pip_check_exit':check.returncode,'pip_check':check.stdout.strip(),
            'silero_checksum_matches':hashlib.sha256(MODEL_PATH.read_bytes()).hexdigest()==MODEL_SHA256,
            'silero_zero_frame_probability':probability,'gtcrn_zero_frame_finite':bool(np.isfinite(wet).all()),
            'vosk_loaded':vosk.model is not None,'vosk_model':vosk.model_name,
            'assets':files,'linux_execution_verified':False,
            'limitations':['requirements.txt contains ranges, not a hash lock',
                          'Installed wheel tags are this Windows environment, not Linux compatibility evidence',
                          'RNNoise comparison utility uses a Windows DLL; it is not the Stable pipeline',
                          'Vosk model selection depends on repository-root working directory',
                          'No clean rebuild, wheel download, Linux execution or cloud-provider check performed']}
    (out/'runtime-audit.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({k:v for k,v in report.items() if k not in ('packages','assets')},indent=2))


if __name__=='__main__':main()
