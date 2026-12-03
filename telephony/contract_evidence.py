"""Offline exact-response comparison. No endpoint, credentials or live adapter."""
import hashlib
import json
from pathlib import Path

REQUIRED = (
    'handler_source_hash', 'remote_agent_stage_support', 'status_vs_val_source_evidence',
    'value_call_identity_definition', 'ownership_and_stale_call_rules', 'closer_context_and_owner',
    'caller_only_media_topology', 'accepted_rejected_ambiguous_wire_samples',
    'duplicate_timeout_reconciliation', 'bridge_and_answer_completion_evidence',
    'withdrawal_race_and_termination_contract', 'disposition_authority_and_idempotency',
    'durable_dnc_authority', 'provider_and_lab_authorizations', 'reviewer_and_review_time',
)


def review_evidence(document):
    target = document.get('target', {})
    expected = {'asterisk': '18.10.0', 'vicidial_version': '2.14-934a', 'vicidial_build': '250103-0843',
                'ingress': '79791', 'closer': '25003'}
    missing = [name for name in REQUIRED if not document.get(name)]
    mismatches = [name for name, value in expected.items() if target.get(name) != value]
    return {'status': 'BLOCKED_MISSING_EVIDENCE' if missing or mismatches else 'READY_FOR_ADMIN_SOURCE_REVIEW',
            'missing': missing, 'target_mismatches': mismatches,
            'deployed_contract_verified': False, 'live_control_enabled': False,
            'note': 'Presence is not authenticity, approval, or end-to-end verification.'}


class ResponseSamples:
    """Exact sanitized byte fixtures, never guessed SUCCESS/error substrings.

    Only the administrator can establish whether supplied samples match the
    deployed handler. A fixture match remains acknowledgment, never connection.
    """
    def __init__(self, samples):
        self.samples = {}
        if not 1 <= len(samples) <= 32:
            raise ValueError('sample_count_bound')
        for status, body, outcome in samples:
            if type(status) is not int or not 100 <= status <= 599 or not isinstance(body, bytes) or len(body) > 8192:
                raise ValueError('invalid_response_sample')
            if outcome not in {'accepted', 'rejected', 'unknown'}:
                raise ValueError('response_cannot_prove_connection_or_disposition')
            key = (status, hashlib.sha256(body).digest())
            if key in self.samples:
                raise ValueError('duplicate_or_conflicting_sample')
            self.samples[key] = outcome

    def classify(self, status, body):
        if not isinstance(body, bytes) or len(body) > 8192:
            return 'unknown'
        return self.samples.get((status, hashlib.sha256(body).digest()), 'unknown')


def main():
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--evidence', required=True)
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    source = Path(args.evidence)
    if source.stat().st_size > 131072:
        raise SystemExit('Evidence manifest too large')
    raw = source.read_bytes()
    result = review_evidence(json.loads(raw))
    result['manifest_sha256'] = hashlib.sha256(raw).hexdigest()
    # Report only field names/digest; never copy potentially sensitive evidence.
    with Path(args.output).open('x', encoding='utf-8') as stream:
        json.dump(result, stream, indent=2)
        stream.write('\n')
    print(result['status'])
    return 2 if result['missing'] or result['target_mismatches'] else 0


if __name__ == '__main__':
    raise SystemExit(main())
