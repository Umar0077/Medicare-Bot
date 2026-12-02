"""One-shot internal test gateway. Synthetic providers/control; loopback only.

Not a production listener: no configurable network address, credentials, cloud
provider or dialer client. A caller must present the pre-registered random UUID.
"""
import asyncio
import hashlib
from dataclasses import replace
from .audiosocket import Frame, encode
from .audio import pcm16
from .capacity import Capacity
from .config import SimulationConfig
from .diagnostics import SimulationFailure, failure_report
from .journal import SyntheticJournal
from .lifecycle import CallLifecycle, cleanup_resources
from .models import CallIdentity, CallRecord
from .playout import RealClock
from .preflight import validate_required_assets
from .registry import CallRegistry
from .session import SimulationTransport
from .simulator import services_for
from .vicidial import SimulatedRemoteAgentControl, RemoteAgentIntent
from voicebot.session import ConversationSession


class MockCloserEndpoint:
    """Explicit lab response schema, NOT a parser for deployed VICIdial bodies."""
    def __init__(self, identity, registry, response='accepted'):
        if response not in ('accepted', 'rejected', 'unknown'):
            raise ValueError('unsupported_mock_response')
        self.identity, self.registry, self.response = identity, registry, response
        self.requests = []

    async def invoke(self, fields):
        fields = dict(fields)
        if fields.pop('function', None) != 'ra_call_control':
            raise ValueError('wrong_function')
        if fields.get('phone_number') != '25003':
            raise ValueError('unapproved_lab_destination')
        fields['phone_number'] = 'SIM_CLOSER'
        intent = RemoteAgentIntent.from_fixture(fields)
        if intent.stage != 'EXTENSIONTRANSFER':
            raise ValueError('wrong_stage')
        actual = intent.correlate(self.registry, self.identity.pbx)
        if actual.internal_id != self.identity.internal_id:
            raise ValueError('wrong_owner')
        if len(self.requests) >= 1:
            raise ValueError('duplicate_native_intent_requires_reconciliation')
        self.requests.append(intent)
        return {'lab_schema': 1, 'result': self.response, 'destination': '25003',
                'answered': False, 'caller_connected': False}


class NativeLabTransport(SimulationTransport):
    def __init__(self, *args, writer, **kwargs):
        super().__init__(*args, clock=RealClock(), **kwargs)
        self.writer = writer
        self.rx_bytes = self.tx_bytes = 0
        self.tx_energy = 0.0
        self.tx_hash = hashlib.sha256()

    async def feed_media(self, data):
        await super().feed_media(data)
        # Measure actual network input, excluding the initialization silence.
        self.rx_bytes += len(data)

    async def _dispatch(self, generation, data, when):
        self.writer.write(encode(Frame(0x10, data)))
        await asyncio.wait_for(self.writer.drain(), self.config.idle_timeout)
        self.tx_bytes += len(data)
        self.tx_energy += float((pcm16(data).astype('float64')**2).sum())
        self.tx_hash.update(data)
        await super()._dispatch(generation, data, when)

    async def close(self):
        try:
            await super().close()
        finally:
            self.writer.close()
            try:
                await asyncio.wait_for(self.writer.wait_closed(), self.config.cleanup_timeout)
            except (OSError, TimeoutError):
                pass


class InternalTestGateway:
    def __init__(self, scenario='optout'):
        if scenario not in ('optout', 'refusal', 'handoff'):
            raise ValueError('unknown_scenario')
        self.scenario = scenario
        self.config = replace(SimulationConfig(), max_sessions=1, max_pending=1, provider_budget=1)
        self.identity = CallIdentity()
        self.capacity = Capacity(self.config)
        self.registry = CallRegistry(self.capacity)
        self.server = None
        self.tasks = set()
        self.claimed = False
        self.result = None

    async def start(self):
        validate_required_assets()
        self.result = asyncio.get_running_loop().create_future()
        self.server = await asyncio.start_server(self._accept, '127.0.0.1', 0, limit=8192)
        port = self.server.sockets[0].getsockname()[1]
        if port in {8380, 9021, 9022, 9023}:
            self.server.close()
            await self.server.wait_closed()
            raise RuntimeError('protected_existing_service_port')
        return port

    def _accept(self, reader, writer):
        if self.claimed:
            writer.close()
            return
        self.claimed = True
        task = asyncio.create_task(self._handle(reader, writer))
        self.tasks.add(task)

    async def _handle(self, reader, writer):
        owner = self.registry.expect(self.identity)
        record = CallRecord(self.identity)
        journal = SyntheticJournal()
        control = SimulatedRemoteAgentControl(self.identity, self.registry)
        lifecycle = CallLifecycle(record, control, journal, self.config)
        transport = NativeLabTransport(self.identity, owner, self.registry, lifecycle, self.config, writer=writer)
        session_task = input_task = None
        clients = []
        services = None
        error = None
        cleanup = {}
        mock_reply = None
        async def wait_completion(count):
            async with asyncio.timeout(self.config.initialization_timeout + 3):
                while not transport.turn_completed(count):
                    if record.technical_failure or (session_task and session_task.done()):
                        raise SimulationFailure(failure_report(transport, 'native_completion', 'session_failed', session_task))
                    await asyncio.sleep(.005)
        try:
            # Require the exact binary UUID frame before starting any AI work.
            handshake = await asyncio.wait_for(reader.readexactly(19), self.config.initialization_timeout)
            if handshake[:3] != b'\x01\x00\x10':
                raise ValueError('invalid_native_handshake')
            await transport.feed_media(handshake)
            async def incoming():
                try:
                    while data := await asyncio.wait_for(reader.read(4096), self.config.idle_timeout):
                        await transport.feed_media(data)
                    if not transport.closed:
                        await transport.media_eof()
                except asyncio.CancelledError:
                    raise
                except Exception:
                    await lifecycle.technical_failure('native_input_failure')
                    raise
            services, clients = services_for(transport)
            session_task = asyncio.create_task(ConversationSession(services).run(transport, 'SIM_NATIVE', session_id=str(self.identity.conversation_id)))
            input_task = asyncio.create_task(incoming())
            await wait_completion(1)
            phrases = {'optout': ['Please do not call me again'],
                       'refusal': ["I'm doing well", 'No'],
                       'handoff': ["I'm doing well", 'Yes', 'Both Part A and Part B', 'I am seventy four years old', 'Yes']}[self.scenario]
            for count, phrase in enumerate(phrases, 2):
                await transport.submit_transcript(phrase)
                await wait_completion(count)
            await asyncio.wait_for(session_task, self.config.initialization_timeout + 3)
            if self.scenario == 'handoff':
                endpoint = MockCloserEndpoint(self.identity, self.registry)
                mock_reply = await endpoint.invoke(dict(function='ra_call_control', stage='EXTENSIONTRANSFER',
                    agent_user=self.identity.agent, value=self.identity.native_call, status='RAXFER', phone_number='25003'))
                # Acceptance remains pending. Native endpoint reachability is a separate probe.
        except Exception as exc:
            error = exc
        finally:
            async def stop_tasks():
                for task in (session_task, input_task):
                    if task and not task.done():
                        task.cancel()
                await asyncio.gather(*(t for t in (session_task, input_task) if t), return_exceptions=True)
            resources = dict(tasks=stop_tasks, media=transport.close, decoder=transport.decoder.close,
                input_resampler=transport.input_resampler.close, output_resampler=transport.output_resampler.close,
                input_framer=transport.input_framer.close, output_framer=transport.output_framer.close,
                playout=transport.playout.close, control=control.close)
            if services:
                resources['tts'] = services.tts_manager.close
            resources.update({f'stt_{n}': client.close for n, client in enumerate(clients)})
            cleanup = await cleanup_resources(record, resources, self.config.cleanup_timeout)
            self.registry.release(self.identity.internal_id, owner)
            await journal.close()
        if not self.result.done():
            if error:
                self.result.set_exception(error)
            else:
                self.result.set_result(dict(scenario=self.scenario, rx_wire_bytes=transport.rx_bytes,
                    tx_pcm_bytes=transport.tx_bytes, tx_sha256=transport.tx_hash.hexdigest(), tx_energy=transport.tx_energy,
                    input_frames=transport.input_frames, completions=transport.completion_received,
                    outcome=record.conversation_outcome, handoff=record.handoff.value, mock_reply=mock_reply,
                    cleanup=cleanup, capacity=self.capacity.snapshot(), production_enabled=False))

    async def close(self):
        if self.server:
            self.server.close()
        for task in self.tasks:
            if not task.done():
                task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)
        if self.server:
            await self.server.wait_closed()
