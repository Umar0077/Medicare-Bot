"""Live VICIdial AudioSocket gateway for Medicare Lab (extension 79791 -> 25003)."""
import asyncio
from dataclasses import replace
import logging
import os
from pathlib import Path
import signal
import sys
import uuid
from uuid import UUID

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from telephony.capacity import Capacity
from telephony.config import SimulationConfig
from telephony.internal_gateway import InternalTransport, provider_services
from telephony.journal import SyntheticJournal
from telephony.lifecycle import CallLifecycle, cleanup_resources
from telephony.models import CallIdentity, CallRecord
from telephony.preflight import validate_required_assets
from telephony.registry import CallRegistry
from voicebot.session import ConversationSession

LOG = logging.getLogger("medicare-live-gateway")


def read_credential(name: str) -> str:
    cred_dir = os.environ.get("CREDENTIALS_DIRECTORY", "/etc/medicare-live-gateway/credentials")
    data = (Path(cred_dir) / name).read_text().strip()
    if not data or any(c in data for c in "\r\n\x00"):
        raise ValueError(f"invalid_credential:{name}")
    return data


class AMIClient:
    """Minimal async Asterisk Manager Interface client for channel tracking & Redirect."""

    def __init__(self, host: str, port: int, username: str, secret: str):
        self.host = host
        self.port = port
        self.username = username
        self.secret = secret
        self.reader = None
        self.writer = None
        self.pending: dict[str, asyncio.Future] = {}
        self.session_channels: dict[str, str] = {}
        self._lock = asyncio.Lock()
        self._task = None
        self._ping_task = None
        self._stopping = False

    async def start(self):
        await self._connect()
        self._task = asyncio.create_task(self._read_loop())
        self._ping_task = asyncio.create_task(self._ping_loop())

    async def _connect(self):
        self.reader, self.writer = await asyncio.open_connection(self.host, self.port)
        banner = await asyncio.wait_for(self.reader.readline(), 5)
        LOG.info("AMI banner: %s", banner.decode(errors="replace").strip())
        resp = await self._send_raw(
            {
                "Action": "Login",
                "Username": self.username,
                "Secret": self.secret,
            },
            wait_direct=True,
        )
        if resp.get("Response") != "Success":
            raise RuntimeError(f"AMI login failed: {resp}")
        LOG.info("AMI logged in as %s", self.username)

    async def _send_raw(self, fields: dict[str, str], wait_direct: bool = False) -> dict[str, str]:
        action_id = fields.get("ActionID") or uuid.uuid4().hex
        payload_lines = [f"{k}: {v}" for k, v in fields.items()]
        if "ActionID" not in fields:
            payload_lines.append(f"ActionID: {action_id}")
        raw = ("\r\n".join(payload_lines) + "\r\n\r\n").encode("ascii")

        fut = None
        if not wait_direct:
            fut = asyncio.get_running_loop().create_future()
            self.pending[action_id] = fut

        async with self._lock:
            if not self.writer or self.writer.is_closing():
                raise ConnectionError("AMI writer closed")
            self.writer.write(raw)
            await asyncio.wait_for(self.writer.drain(), 5)

        if wait_direct:
            msg = await self._read_frame()
            return msg

        try:
            return await asyncio.wait_for(fut, 8)
        finally:
            self.pending.pop(action_id, None)

    async def _read_frame(self) -> dict[str, str]:
        buf = bytearray()
        while True:
            line = await self.reader.readline()
            if not line:
                raise EOFError("AMI EOF")
            if line in (b"\r\n", b"\n"):
                if not buf:
                    continue
                break
            buf.extend(line)
        msg: dict[str, str] = {}
        for raw_line in bytes(buf).splitlines():
            text = raw_line.decode(errors="replace")
            if ": " in text:
                k, v = text.split(": ", 1)
                msg[k] = v
        return msg

    async def _read_loop(self):
        while not self._stopping:
            try:
                msg = await self._read_frame()
                aid = msg.get("ActionID")
                if aid and aid in self.pending and not self.pending[aid].done():
                    self.pending[aid].set_result(msg)
                if msg.get("Event") == "UserEvent" and msg.get("UserEvent") == "MedLabCallStart":
                    msid = (msg.get("MediaSessionId") or "").strip().lower()
                    chan = (msg.get("Channel") or "").strip()
                    if msid and chan:
                        self.session_channels[msid] = chan
                        LOG.info("Tracked session %s -> channel %s", msid, chan)
            except asyncio.CancelledError:
                return
            except Exception as exc:
                LOG.warning("AMI read loop error (%s); reconnecting in 2s", exc)
                await self._reconnect()

    async def _ping_loop(self):
        while not self._stopping:
            await asyncio.sleep(25)
            try:
                if self.writer and not self.writer.is_closing():
                    await self.action({"Action": "Ping"})
            except Exception:
                pass

    async def _reconnect(self):
        if self.writer:
            self.writer.close()
        await asyncio.sleep(2)
        if not self._stopping:
            try:
                await self._connect()
            except Exception as exc:
                LOG.error("AMI reconnect failed: %s", exc)

    async def action(self, fields: dict[str, str]) -> dict[str, str]:
        if not self.writer or self.writer.is_closing():
            await self._connect()
        return await self._send_raw(fields, wait_direct=False)

    async def redirect(self, session_id: str, context: str, exten: str) -> bool:
        chan = self.session_channels.get(session_id.lower())
        if not chan:
            LOG.error("No AMI channel found for session %s", session_id)
            return False
        LOG.info("Issuing AMI Redirect channel=%s -> %s,%s,1", chan, context, exten)
        resp = await self.action(
            {
                "Action": "Redirect",
                "Channel": chan,
                "Context": context,
                "Exten": exten,
                "Priority": "1",
            }
        )
        LOG.info("AMI Redirect response for %s: %s", session_id, resp)
        return resp.get("Response") == "Success"

    async def close(self):
        self._stopping = True
        for t in (self._ping_task, self._task):
            if t and not t.done():
                t.cancel()
        if self.writer:
            self.writer.close()


class LiveAMIRedirectControl:
    """CallLifecycle control adapter that triggers real Asterisk AMI Redirect."""

    def __init__(self, uid: UUID, ami: AMIClient, transfer_context: str, transfer_exten: str):
        self.uid = str(uid).lower()
        self.ami = ami
        self.transfer_context = transfer_context
        self.transfer_exten = transfer_exten
        self.cancelled = set()
        self.closed = False

    async def request_handoff(self, request):
        if self.closed or request.attempt_id in self.cancelled:
            return "cancelled"
        ok = await self.ami.redirect(self.uid, self.transfer_context, self.transfer_exten)
        return "accepted" if ok else "failed"

    async def cancel(self, attempt_id):
        self.cancelled.add(attempt_id)

    async def request_hangup(self, request):
        return "acknowledged"

    async def close(self):
        self.closed = True


class LiveAudioSocketGateway:
    def __init__(
        self,
        deepgram_key: str,
        ami: AMIClient,
        *,
        host: str = "127.0.0.1",
        port: int = 9026,
        max_sessions: int = 4,
        session_seconds: int = 180,
        transfer_context: str = "bot-qualified-transfer",
        transfer_exten: str = "25003",
    ):
        self.factory = provider_services(deepgram_key)
        self.ami = ami
        self.host = host
        self.port = port
        self.duration = session_seconds
        self.transfer_context = transfer_context
        self.transfer_exten = transfer_exten
        self.config = replace(
            SimulationConfig(),
            max_sessions=max_sessions,
            max_pending=max_sessions,
            provider_budget=max_sessions,
            global_queue_frames=max_sessions * 200,
            handoff_timeout=15,
        )
        self.capacity = Capacity(self.config)
        self.registry = CallRegistry(self.capacity)
        self.tasks: set[asyncio.Task] = set()
        self.active: dict[UUID, asyncio.Task] = {}
        self.server = None
        self.stopping = False

    async def start(self):
        self.server = await asyncio.start_server(self._accept, self.host, self.port, limit=8192)
        LOG.info("Listening on %s:%s (transfer -> %s,%s,1)", self.host, self.port, self.transfer_context, self.transfer_exten)

    def _accept(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        if self.stopping or len(self.active) >= self.config.max_sessions:
            LOG.warning("Rejecting AudioSocket connection (stopping=%s active=%s)", self.stopping, len(self.active))
            writer.close()
            return
        task = asyncio.create_task(self._handle(reader, writer))
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        transport = services = owner = identity = record = journal = control = None
        clients, children = [], []
        uid = None
        try:
            header = await asyncio.wait_for(reader.readexactly(19), 3)
            if header[:3] != b"\x01\x00\x10":
                raise ValueError("invalid_audiosocket_handshake")
            uid = UUID(bytes=header[3:])
            LOG.info("AudioSocket call started uid=%s", uid)
            self.active[uid] = asyncio.current_task()

            identity = CallIdentity(media_id=uid)
            owner = self.registry.expect(identity)
            record = CallRecord(identity)
            journal = SyntheticJournal()
            control = LiveAMIRedirectControl(uid, self.ami, self.transfer_context, self.transfer_exten)
            lifecycle = CallLifecycle(record, control, journal, self.config)
            transport = InternalTransport(
                identity,
                owner,
                self.registry,
                lifecycle,
                self.config,
                writer=writer,
                bot_first=True,
            )
            await transport.feed_media(header)
            services, clients = self.factory(transport)

            async def receive():
                while not transport.closed:
                    try:
                        data = await asyncio.wait_for(reader.read(4096), self.config.idle_timeout)
                    except ConnectionError:
                        await transport.media_eof()
                        return
                    if not data:
                        await transport.media_eof()
                        return
                    await transport.feed_media(data)
                    if transport.parser.ended:
                        return

            core = asyncio.create_task(
                ConversationSession(services).run(transport, "LIVE_VICIDIAL", session_id=str(identity.conversation_id))
            )
            incoming = asyncio.create_task(receive())
            children = [core, incoming]
            async with asyncio.timeout(self.duration):
                done, _ = await asyncio.wait(children, return_when=asyncio.FIRST_COMPLETED)
                for task in done:
                    task.result()
            LOG.info("AudioSocket call finished uid=%s outcome=%s handoff=%s", uid, record.conversation_outcome, record.handoff.value)
        except asyncio.CancelledError:
            pass
        except Exception as exc:
            LOG.exception("AudioSocket session error uid=%s: %s", uid, exc)
        finally:
            async def stop_children():
                for task in children:
                    if not task.done() and not task.cancelling():
                        task.cancel()
                await asyncio.gather(*children, return_exceptions=True)

            if transport:
                resources = {
                    "tasks": stop_children,
                    "media": transport.close,
                    "playout": transport.playout.close,
                    "decoder": transport.decoder.close,
                    "input_resampler": transport.input_resampler.close,
                    "output_resampler": transport.output_resampler.close,
                    "input_framer": transport.input_framer.close,
                    "output_framer": transport.output_framer.close,
                    "control": control.close,
                }
                if services:
                    resources["tts"] = services.tts_manager.close
                resources.update({f"stt_{i}": client.close for i, client in enumerate(clients)})
                await cleanup_resources(record, resources, self.config.cleanup_timeout)
            writer.close()
            try:
                await asyncio.wait_for(writer.wait_closed(), 1)
            except (OSError, TimeoutError):
                pass
            if identity and owner:
                self.registry.release(identity.internal_id, owner)
            if journal:
                await journal.close()
            if uid:
                self.active.pop(uid, None)
                self.ami.session_channels.pop(str(uid).lower(), None)

    async def close(self):
        self.stopping = True
        if self.server:
            self.server.close()
            await self.server.wait_closed()
        for task in list(self.tasks):
            if not task.done():
                task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)


async def run_service():
    validate_required_assets()
    deepgram_key = read_credential("deepgram")
    ami_secret = read_credential("ami")
    port = int(os.environ.get("LIVE_GATEWAY_PORT", "9026"))
    max_sessions = int(os.environ.get("LIVE_GATEWAY_MAX_SESSIONS", "4"))
    session_seconds = int(os.environ.get("LIVE_GATEWAY_SESSION_SECONDS", "180"))
    transfer_context = os.environ.get("ASTERISK_TRANSFER_CONTEXT", "bot-qualified-transfer")
    transfer_exten = os.environ.get("VICIDIAL_TRANSFER_EXTENSION", "25003")

    ami = AMIClient("127.0.0.1", 5038, "vicidialbot", ami_secret)
    await ami.start()

    gateway = LiveAudioSocketGateway(
        deepgram_key,
        ami,
        port=port,
        max_sessions=max_sessions,
        session_seconds=session_seconds,
        transfer_context=transfer_context,
        transfer_exten=transfer_exten,
    )
    await gateway.start()

    stopped = asyncio.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        asyncio.get_running_loop().add_signal_handler(sig, stopped.set)
    await stopped.wait()
    await gateway.close()
    await ami.close()


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    asyncio.run(run_service())


if __name__ == "__main__":
    main()