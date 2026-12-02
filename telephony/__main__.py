"""python -m telephony --sessions 1 --scenario optout (no network listener)."""
import argparse
import asyncio
import json
import sys
from .config import SimulationConfig


def main():
    parser=argparse.ArgumentParser(description='SYNTHETIC TELEPHONY ONLY — no calls, sockets or production API operations')
    parser.add_argument('--sessions',type=int,default=1)
    parser.add_argument('--scenario',choices=['optout','handoff','refusal'],default='optout')
    args=parser.parse_args()
    config=SimulationConfig.from_env()
    from .simulator import run_simulation
    from .diagnostics import SimulationFailure,SimulationTimeout
    try:
        result=asyncio.run(run_simulation(args.sessions,args.scenario,config))
    except (SimulationFailure,SimulationTimeout) as exc:
        print(json.dumps(exc.report,indent=2),file=sys.stderr)
        raise SystemExit(1)
    print(json.dumps(result,indent=2))


if __name__=='__main__':main()
