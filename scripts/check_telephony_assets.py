"""Offline exact-path/checksum validation; no downloads or provider initialization."""
from pathlib import Path
import json
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from telephony.preflight import validate_required_assets
from telephony.diagnostics import SimulationFailure


if __name__=='__main__':
    try:
        report=validate_required_assets()
    except SimulationFailure as exc:
        print(json.dumps(exc.report,indent=2),file=sys.stderr)
        raise SystemExit(1)
    print(json.dumps(report,indent=2))
