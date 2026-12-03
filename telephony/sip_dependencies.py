"""Reviewed Asterisk 18.10 private SIP dependency manifest (no autoload)."""
from .asterisk_lab import MODULES

PRELOAD = ('res_sorcery_config', 'res_pjproject', 'res_speech')
EXTRA = (*PRELOAD, 'res_rtp_asterisk', 'codec_ulaw', 'codec_alaw',
         'chan_sip', 'app_dial', 'app_exec', 'res_agi')
# The one-shot native harness needs these, but the persistent SIP dialplan does not.
ONE_SHOT_ONLY = ('res_clioriginate', 'app_playback', 'format_sln')
ORDER = (*PRELOAD, *(m for m in (*MODULES, *EXTRA) if m not in (*PRELOAD,*ONE_SHOT_ONLY)))
REQUIRES = {
    'res_pjproject': ('res_sorcery_config',),
    'res_rtp_asterisk': ('res_pjproject',),
    'res_agi': ('res_speech',),
    'app_audiosocket': ('res_audiosocket',),
    'chan_sip': ('ccss', 'dnsmgr', 'udptl'),
    'app_dial': ('ccss',),
}
BUILTINS = ('ccss', 'dnsmgr', 'udptl')
# Optional crypto/websocket backends are deliberately not loaded for UDP loopback.
