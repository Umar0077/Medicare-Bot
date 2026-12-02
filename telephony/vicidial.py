"""Documentation contract only. No request builder, URL, credential or network code."""
from dataclasses import dataclass
from .models import synthetic_id
from .call_control import SimulatedCallControl

REQUIRED_CAPABILITIES=(
    'asterisk_version','chan_sip_module','audiosocket_module','vicidial_build',
    'remote_agent_topology','call_identity_propagation','caller_only_media',
    'native_extensiontransfer_parameters','approved_closer_route','handoff_evidence',
    'disposition_mapping','calling_authorization','provider_license','durable_optout',
)


@dataclass(frozen=True)
class VICIdialRequirements:
    target_version: str = '2.14-934a'
    target_build: str = '250103-0843'
    intended_driver: str = 'chan_sip'
    agent_mode: str = 'remote_agent'
    candidate_operation: str = 'ra_call_control/EXTENSIONTRANSFER (unverified)'
    required: tuple[str,...] = REQUIRED_CAPABILITIES


@dataclass(frozen=True)
class RemoteAgentIntent:
    """Local semantic fixture, not an executable HTTP request."""
    agent: str
    native_call: str
    stage: str
    destination: str | None
    status: str

    @classmethod
    def from_fixture(cls, fields):
        if 'val' in fields: raise ValueError('val_is_not_a_documented_status_alias')
        if set(fields)-{'agent_user','value','stage','phone_number','status'}: raise ValueError('unknown_contract_field')
        agent=synthetic_id(fields['agent_user']); native=synthetic_id(fields['value'])
        stage=fields['stage']; destination=fields.get('phone_number'); status=fields.get('status','RAXFER')
        if stage not in {'EXTENSIONTRANSFER','HANGUP'}: raise ValueError('unsupported_simulated_stage')
        if (stage=='EXTENSIONTRANSFER' and destination!='SIM_CLOSER') or (stage=='HANGUP' and destination is not None):
            raise ValueError('unapproved_simulated_destination')
        if not isinstance(status,str) or not 1<=len(status)<=6 or not status.isalnum() or not status.isascii():
            raise ValueError('invalid_disposition_status')
        return cls(agent,native,stage,destination,status)

    def correlate(self, registry, pbx):
        identity=registry.correlate(pbx,native_call=self.native_call)
        if identity.agent!=self.agent: raise ValueError('remote_agent_call_mismatch')
        return identity


class SimulatedRemoteAgentControl(SimulatedCallControl):
    def __init__(self, identity, registry, **kwargs):
        super().__init__(**kwargs); self.identity=identity; self.registry=registry

    def _check(self, call_id, stage, destination=None):
        fields={'agent_user':self.identity.agent,'value':self.identity.native_call,'stage':stage}
        if destination is not None: fields['phone_number']=destination
        intent=RemoteAgentIntent.from_fixture(fields)
        actual=intent.correlate(self.registry,self.identity.pbx)
        if actual.internal_id!=call_id: raise ValueError('call_owner_mismatch')

    async def request_handoff(self, request):
        self._check(request.call_id,'EXTENSIONTRANSFER',request.destination)
        return await super().request_handoff(request)

    async def request_hangup(self, request):
        self._check(request.call_id,'HANGUP')
        return await super().request_hangup(request)


class ProductionAdapterDisabled:
    async def request_handoff(self, request): raise RuntimeError('Production call control is not implemented')
    async def cancel(self, attempt_id): raise RuntimeError('Production call control is not implemented')
    async def synchronize(self, record): raise RuntimeError('Production dispositions are not implemented')
