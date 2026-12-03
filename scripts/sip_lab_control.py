"""Same-UID operator utility. Enrollment output is a short-lived secret."""
import argparse
import json
from sip_lab_agi import rpc


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('operation', choices=['health','enroll'])
    p.add_argument('--participant', default='SIM_PARTICIPANT')
    p.add_argument('--agent', choices=['SIM_RA_A','SIM_RA_B'], default='SIM_RA_A')
    p.add_argument('--mode', choices=['user_first','bot_first'], default='user_first')
    p.add_argument('--control', default='/run/lisa-sip-lab/control.sock')
    args = p.parse_args()
    request = {'op':args.operation}
    if args.operation=='enroll':
        request.update(participant=args.participant, agent=args.agent, mode=args.mode)
    print(json.dumps(rpc(request, args.control), indent=2))


if __name__=='__main__':
    main()
