"""Validate the exact asset used by the synthetic Stable microphone before admission."""
import hashlib
from voicebot.smart_mic import MODEL_PATH,MODEL_SHA256
from .diagnostics import SimulationFailure


def validate_required_assets():
    report={'synthetic_only':True,'wait_stage':'asset_preflight',
            'asset':'Silero v5.1','required_path':str(MODEL_PATH),
            'expected_sha256':MODEL_SHA256}
    try:
        actual=hashlib.sha256(MODEL_PATH.read_bytes()).hexdigest()
    except OSError as exc:
        report.update(reason='missing_required_asset' if isinstance(exc,FileNotFoundError) else 'unreadable_required_asset',
                      error_type=type(exc).__name__,
                      remediation='Install the verified v5.1 model as assets/silero/silero_vad_v5.1.onnx; silero_vad.onnx is not the runtime filename. See docs/linux-telephony-startup.md.')
        raise SimulationFailure(report) from exc
    if actual!=MODEL_SHA256:
        report.update(reason='asset_checksum_mismatch',actual_sha256=actual,
                      remediation='Use the pinned Silero v5.1 asset. Do not rename a different model or disable checksum validation.')
        raise SimulationFailure(report)
    return {**report,'reason':'verified','actual_sha256':actual}
