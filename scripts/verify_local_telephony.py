"""Run every CLI scenario at 1/5/10 sessions plus User-First, without sockets."""
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import asyncio
import json
import os
from unittest.mock import patch
from telephony.simulator import run_simulation,run_one
from telephony.config import SimulationConfig
from telephony.capacity import Capacity
from telephony.registry import CallRegistry
from telephony.target import SIMULATED_AGENT_ROSTER


async def verify():
    reports=[];user_first=[]
    for scenario in ('optout','refusal','handoff'):
        for count in (1,5,10):
            r=await run_simulation(count,scenario)
            assert len({c['synthetic_remote_agent'] for c in r['results']})==count
            assert all(c['cleanup']=='completed' for c in r['results'])
            assert all(c['handoff']==('verified' if scenario=='handoff' else 'not_requested') for c in r['results'])
            assert r['capacity_after_cleanup']==dict(active=0,pending=0,providers=0,queued=0)
            reports.append(r);print(scenario,count,'PASS',flush=True)
        cfg=SimulationConfig()
        registry=CallRegistry(Capacity(cfg),agent_roster=SIMULATED_AGENT_ROSTER,available_agents=SIMULATED_AGENT_ROSTER[:1])
        result=await run_one(cfg,registry,scenario=scenario,bot_first=False)
        assert result['cleanup']=='completed' and not registry.entries
        user_first.append({'scenario':scenario,'result':result})
        print(scenario,'user_first PASS',flush=True)
    return {'synthetic_only':True,'socket_connect_forbidden':True,'matrix':reports,'user_first':user_first}


if __name__=='__main__':
    os.chdir(ROOT)
    async def guarded():
        # Windows creates a local self-pipe during loop initialization. Apply
        # the guard after that initialization, for the entire scenario execution.
        with patch('socket.socket.connect',side_effect=AssertionError('Network forbidden')),patch('socket.socket.connect_ex',side_effect=AssertionError('Network forbidden')):
            return await verify()
    result=asyncio.run(guarded())
    out=ROOT/'scratch/readiness';out.mkdir(parents=True,exist_ok=True)
    (out/'scenario-matrix.json').write_text(json.dumps(result,indent=2)+'\n')
