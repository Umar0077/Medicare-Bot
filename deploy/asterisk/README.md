# Inactive Asterisk 18 lab review templates

These files are documentation, not deployable configuration. All sample
directives start with `;@` and are Asterisk comments. No file is included by the
application; no production host, SIP registration or call-control route exists.
Examples use TEST-NET addresses and placeholders. Do not remove markers, merge,
reload or install without separately authorized isolated-lab work.

## Supplied production specification, kept separate from examples

Target: Asterisk 18 / chan_sip; VICIdial 2.14-934a, build 250103-0843; remote-agent
inventory 15051–15099 (availability unknown); bot 79791; closer 25003 (not 25002).
Required codecs: ulaw/alaw. Direct media disabled. Incoming context:
`from-vicidial-bot`. Proposed transfer context: `bot-qualified-transfer`.

The request says three dialers have separate inbound/outbound peer definitions,
but the six actual stanzas, source IP/port relationships and authentication
settings were not included in the attachment. The user confirmed these are
currently unavailable. A local text/configuration search, including scratch
documentation, found no production SIP peer stanzas; only these new examples.
Thus real host relationships, ports, transport, NAT, authentication and registration
cannot be reconstructed. No values from examples are installation evidence.
No exact peer-by-peer sign-off or conflict-free deployment claim is possible
without them. No production IP was guessed, inserted or contacted.
The examples deliberately leave transport unconfigured; UDP/TCP/TLS selection
and certificate requirements must come from administrator evidence. The fictional
digest-secret fields illustrate a possible lab method, not verified production auth.

## Review findings and decisions

- **Peer matching:** two `type=peer` definitions sharing the same reachable
  source IP/port can overlap; naming them inbound/outbound does not isolate
  incoming matching. NAT/shared source addresses can broaden the conflict.
  A single canonical peer per endpoint is illustrated. Separate definitions
  require a proven match discriminator on the installed build; config order
  must not be treated as an authentication boundary.
- **Authentication/trust:** inspect type, source port, NAT, aliases, secrets,
  digest identity and ACLs together. `insecure=port` relaxes port matching and
  `insecure=invite` waives incoming INVITE authentication; neither appears in
  these examples. Explicit IP trust requires approved isolation/firewall design,
  not just private-address assumptions. Placeholder secrets are not real secrets.
- **Codecs/media:** disallow all then allow ulaw/alaw consistently on each peer.
  Confirm translation modules and negotiated payloads. `directmedia=no` and
  `directrtpsetup=no` preserve Asterisk media anchoring; inspect inherited settings
  and legacy canreinvite aliases for conflicting overrides.
- **Contexts:** incoming peers share only the restricted ingress context, with
  reject-only placeholder extensions. No include of outbound/toll contexts and
  no arbitrary destination pattern leading to a dial operation is present.
  Reject-only placeholders in the transfer context are not a native API route.
  Confirm whether VICIdial's default-context native operation reaches the proposed
  context at all; destination ownership remains unresolved.
- **AudioSocket:** Asterisk 18 application/resource modules and 8 kHz signed
  PCM must be verified as installed. SIP ulaw/alaw is translated by Asterisk;
  compressed codec payloads are not PCM AudioSocket frames. Answer/progress,
  UUID propagation, caller-only versus mixed audio and EOF ownership remain lab
  requirements. The examples do not start AudioSocket.
- **AMI:** remains disabled, loopback bound, with no write privileges. The initial
  read classes must be checked against needed events/conference technology.
  Do not grant command/originate/config actions merely to observe calls.
- **Existing-config conflicts:** inspect included/generated VICIdial files,
  duplicate section names/hosts/ports, inherited templates, chan_sip/PJSIP port
  collisions, contexts/includes, NAT external/localnet settings, RTP ranges,
  existing AMI users/filters and module autoload policy. Never replace global
  config with these subsets; VICIdial may regenerate managed files.

## Validation and outstanding evidence

`scripts/lint_asterisk_examples.py` performs offline structural and safety checks:
all lines inactive; section/key grammar; unique peers/endpoints; matching codec,
ACL, context and direct-media policy; reject-only extension grammar; disabled
manager/no write privileges; module subset and RTP placeholders. Tests also
inject duplicate-IP and active-route defects to ensure rejection.

This is **not** Asterisk's native parser or a dry-run startup. Asterisk is not
installed/tested here and placeholders need administrator resolution. Native
syntax, dependency loading and interactions with the full generated configuration
must be checked on a separately approved isolated clone, without production
registration/routing. Read-only evidence requirements remain in
`docs/telephony-admin-evidence.md` and the isolated lab acceptance plan.

Official sources used for review:
[Asterisk 18 SIP sample](https://github.com/asterisk/asterisk/blob/18/configs/samples/sip.conf.sample),
[manager sample](https://github.com/asterisk/asterisk/blob/18/configs/samples/manager.conf.sample),
[RTP sample](https://github.com/asterisk/asterisk/blob/18/configs/samples/rtp.conf.sample),
[AudioSocket application](https://github.com/asterisk/asterisk/blob/18/apps/app_audiosocket.c).
