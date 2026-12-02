"""Manager-confirmed inventory metadata. Never consumed as connection settings."""
from dataclasses import dataclass


@dataclass(frozen=True)
class TargetEnvironment:
    asterisk_major: int = 18
    vicidial_version: str = '2.14-934a'
    vicidial_build: str = '250103-0843'
    remote_agent_first: int = 15051
    remote_agent_last: int = 15099
    remote_agent_count: int = 49
    bot_extension: str = '79791'
    closer_extension: str = '25003'

    def __post_init__(self):
        if self.remote_agent_last-self.remote_agent_first+1 != self.remote_agent_count:
            raise ValueError('inventory_count_mismatch')
        if (self.asterisk_major,self.vicidial_version,self.vicidial_build,self.bot_extension,self.closer_extension) != (18,'2.14-934a','250103-0843','79791','25003'):
            raise ValueError('unreviewed_target_change')


TARGET = TargetEnvironment()
# Slots are fictional, not aliases exposed to a real dialer.
SIMULATED_AGENT_ROSTER = tuple(f'SIM_RA_{n:02d}' for n in range(1,TARGET.remote_agent_count+1))
