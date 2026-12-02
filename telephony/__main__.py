"""python -m telephony --sessions 1 --scenario optout (no network listener)."""
import argparse
import asyncio
import json
from .config import SimulationConfig


def main():
    parser=argparse.ArgumentParser(description='SYNTHETIC TELEPHONY ONLY — no calls, sockets or production API operations')
    parser.add_argument('--sessions',type=int,default=1)
    parser.add_argument('--scenario',choices=['optout','handoff','refusal'],default='optout')
    args=parser.parse_args()
    config=SimulationConfig.from_env()
    from .simulator import run_simulation
    print(json.dumps(asyncio.run(run_simulation(args.sessions,args.scenario,config)),indent=2))


if __name__=='__main__':main()
