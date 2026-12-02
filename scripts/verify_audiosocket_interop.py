"""Nine loopback-only synthetic scenarios; emits bounded, transcript-free JSON."""
import asyncio
import json
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from telephony.interop import run_interop


async def main():
    reports = []
    for scenario in ('optout', 'refusal', 'handoff'):
        for count in (1, 5, 10):
            result = await run_interop(count, scenario)
            reports.append({key: value for key, value in result.items() if key != 'results'})
    return {'synthetic_only': True, 'native_asterisk_verified': False, 'runs': reports}


if __name__ == '__main__':
    print(json.dumps(asyncio.run(main()), indent=2))
