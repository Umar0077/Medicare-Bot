"""Read-only evidence collector privacy and include-resolution fixtures; no server calls."""
import json
from pathlib import Path
import tempfile
import unittest
from scripts.collect_lisa_server_evidence import (action_summary,configuration_snapshot,
    gateway_environment_text,cli_routes,matches,peer_runtime,unit_fragments)


class ServerEvidenceTests(unittest.TestCase):
    def test_wildcard_and_exact_candidates(self):
        for pattern in ('_X.','_79XXX','_7979[0-9]','79791'):
            self.assertTrue(matches(pattern,'79791'))
        for pattern in ('77777','_777XX','_NXXX'):
            self.assertFalse(matches(pattern,'79791'))

    def test_recursive_config_graph_and_no_secret_export(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            (root/'sip.conf').write_text('[VICI]\nhost=192.0.2.11\nport=5060\ncontext=from-vici\nsecret=DO_NOT_EXPORT\nremotesecret=DO_NOT_EXPORT\nregister=DO_NOT_EXPORT\n')
            (root/'extensions.conf').write_text('#include "extensions-bot.conf"\n#exec DO_NOT_EXPORT\n')
            (root/'extensions-bot.conf').write_text('[from-vici]\ninclude => shared\nexten => _79XXX,1,Goto(old-bot,77777,1)\n same => n,NoOp(DO_NOT_EXPORT)\n[old-bot]\nexten => 77777,1,AudioSocket(DO_NOT_EXPORT,127.0.0.1:9021)\n')
            result=configuration_snapshot(root)
            self.assertTrue(result['extensions_bot_reachable_from_extensions_conf'])
            self.assertEqual(result['file_includes'][0]['target'],'extensions-bot.conf')
            self.assertEqual(result['context_includes'][0]['target'],'shared')
            route=next(row for row in result['routes'] if row['application']=='Goto')
            self.assertIn('79791',route['matches']);self.assertEqual(route['destination_context'],'old-bot')
            self.assertEqual(route['extension_references'],['77777'])
            self.assertNotIn('DO_NOT_EXPORT',json.dumps(result))
            self.assertTrue(any('dynamic_exec' in item for item in result['gaps']))

    def test_missing_include_does_not_become_confirmed_ownership(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            (root/'sip.conf').write_text('[general]\n')
            (root/'extensions.conf').write_text('#include "missing.conf"\n')
            result=configuration_snapshot(root)
            self.assertFalse(result['extensions_bot_reachable_from_extensions_conf'])
            self.assertTrue(result['gaps'])

    def test_cli_priority_and_source_are_preserved_without_arguments(self):
        text="[ Context 'from-vici' created by 'pbx_config' ]\n  '_79XXX' => 1. Goto(old-bot,77777,1) [extensions-bot.conf:42]\n               2. Set(KEY=DO_NOT_EXPORT) [extensions-bot.conf:43]"
        rows=cli_routes(text)
        self.assertEqual(rows[0]['source_line'],42)
        self.assertEqual(rows[0]['pattern'],'_79XXX')
        self.assertEqual(rows[0]['destination_context'],'old-bot')
        self.assertNotIn('DO_NOT_EXPORT',json.dumps(rows))

    def test_media_uuid_agi_args_and_dial_password_are_omitted(self):
        for value in ('AudioSocket(DO_NOT_EXPORT,127.0.0.1:9024)',
                      'AGI(admit.py,DO_NOT_EXPORT)','Dial(SIP/user:DO_NOT_EXPORT@host/77777)',
                      'Set(LISA_MEDIA=DO_NOT_EXPORT)','NoOp(DO_NOT_EXPORT)'):
            self.assertNotIn('DO_NOT_EXPORT',json.dumps(action_summary(value)))
        self.assertEqual(action_summary('TryExec(AudioSocket(SECRET,127.0.0.1:9024))')['nested']['media_endpoint'],'127.0.0.1:9024')

    def test_environment_omits_credentials_and_reports_duplicates(self):
        row=gateway_environment_text('DEEPGRAM_API_KEY=DO_NOT_EXPORT\nGATEWAY_PORT=9024\nGATEWAY_PORT=DO_NOT_EXPORT\n')
        self.assertEqual(row['duplicates'],['GATEWAY_PORT'])
        self.assertEqual(row['values']['GATEWAY_PORT'],'<invalid>')
        self.assertNotIn('DO_NOT_EXPORT',json.dumps(row))

    def test_unit_resets_and_overrides_visible_without_inline_secrets(self):
        text='''# /etc/systemd/system/medicare-telephone-gateway.service
[Service]
LoadCredential=deepgram:/etc/medicare-telephone-gateway/credentials/deepgram
ExecStart=/opt/medicare-lab/voicebot/deploy/internal-gateway/run.py --secret DO_NOT_EXPORT
Environment=TOKEN=DO_NOT_EXPORT
# /etc/systemd/system/medicare-telephone-gateway.service.d/override.conf
[Service]
LoadCredential=
LoadCredential=deepgram:/etc/other/key
SetCredential=key:DO_NOT_EXPORT
'''
        rows=unit_fragments(text)
        mappings=[r['mapping'] for r in rows if r['directive']=='LoadCredential']
        self.assertEqual(mappings,['deepgram:/etc/medicare-telephone-gateway/credentials/deepgram','','deepgram:/etc/other/key'])
        self.assertNotIn('DO_NOT_EXPORT',json.dumps(rows))

    def test_runtime_peer_preserves_topology_not_authentication_contents(self):
        result=peer_runtime(' Context : from-vici\n Addr->IP : 192.0.2.11:5060\n Secret : <Set>\n Remote Secret : DO_NOT_EXPORT\n')
        self.assertEqual(result['Context'],'from-vici')
        self.assertTrue(result['Secret_set'])
        self.assertNotIn('DO_NOT_EXPORT',json.dumps(result))

    def test_review_plan_preserves_numeric_target_and_is_inactive(self):
        root=Path(__file__).resolve().parents[1]/'deploy/internal-gateway'
        plan=json.loads((root/'dedicated-integration.review.json').read_text())
        self.assertEqual(plan['ingress_extension'],'79791')
        self.assertEqual(plan['media']['port'],9024)
        self.assertFalse(plan['routing']['fallback_allowed'])
        self.assertFalse(plan['handoff']['enabled'])
        self.assertEqual(plan['handoff']['administrator_reconfirmation'],'pending')
        template=(root/'extensions-lisa.review.conf.example').read_text()
        self.assertTrue(all(not line.strip() or line.lstrip().startswith(';') for line in template.splitlines()))
        self.assertIn('127.0.0.1:9024',template)


if __name__=='__main__':unittest.main()
