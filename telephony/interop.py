"""Disposable loopback AudioSocket peer pair. Never accepts a PBX address.

The peer uses real TCP; cloud providers and call control remain synthetic.
Local receipt counters are test observations, not AudioSocket acknowledgments.
"""
import asyncio
import hashlib
import json
import time
from .audiosocket import AudioSocketParser, Frame, encode
from .capacity import Capacity
from .config import SimulationConfig
from .playout import RealClock
from .registry import CallRegistry
from .session import SimulationTransport
from .simulator import run_one
from .diagnostics import SimulationFailure, SimulationTimeout


class LoopbackWire:
    def __init__(self, consume, timeout=5):
        self.consume = consume
        self.timeout = timeout
        self.server = self.client = self.writer = None
        self.tasks = set()
        self.accepted = asyncio.Event()
        self.progress = asyncio.Event()
        self.lock = asyncio.Lock()
        self.error = None
        self.sent = self.consumed = self.output = self.received = self.frames = 0
        self.tx_hash = hashlib.sha256()
        self.rx_hash = hashlib.sha256()
        self.closed = False

    async def start(self):
        self.server = await asyncio.start_server(self._accept, '127.0.0.1', 0, limit=8192)
        try:
            reader, self.client = await asyncio.open_connection('127.0.0.1', self.server.sockets[0].getsockname()[1], limit=8192)
            await asyncio.wait_for(self.accepted.wait(), self.timeout)
            self.tasks.add(asyncio.create_task(self._receive(reader)))
        except BaseException:
            await self.close()
            raise

    def _accept(self, reader, writer):
        if self.writer is not None or self.closed:
            writer.close()
            return
        self.writer = writer
        self.accepted.set()
        self.tasks.add(asyncio.create_task(self._consume(reader)))

    async def _consume(self, reader):
        try:
            while data := await reader.read(4096):
                await self.consume(data)
                self.consumed += len(data)
                self.progress.set()
        except Exception as exc:
            self.error = exc
        finally:
            if not self.closed and self.error is None:
                self.error = ConnectionError('synthetic_peer_eof')
            self.progress.set()

    async def _receive(self, reader):
        parser = AudioSocketParser(require_handshake=False)
        try:
            while data := await reader.read(4096):
                for frame in parser.feed(data):
                    if frame.kind != 0x10:
                        raise ValueError('unexpected_output_format')
                    self.frames += 1
                self.rx_hash.update(data)
                self.received += len(data)
                self.progress.set()
            parser.eof()
        except Exception as exc:
            self.error = exc
        finally:
            if not self.closed and self.error is None:
                self.error = ConnectionError('synthetic_output_eof')
            self.progress.set()

    async def wait(self, predicate):
        async with asyncio.timeout(self.timeout):
            while True:
                if self.error:
                    raise self.error
                if predicate():
                    return
                self.progress.clear()
                await self.progress.wait()

    async def feed(self, data):
        async with self.lock:
            if self.closed:
                raise ConnectionError('wire_closed')
            if self.server is None:
                await self.start()
            # Deliberately split headers across TCP writes; parser must also accept coalescing.
            for piece in (data[:1], data[1:3], data[3:]):
                if piece:
                    self.client.write(piece)
                    await asyncio.wait_for(self.client.drain(), self.timeout)
                    await asyncio.sleep(0)
            self.sent += len(data)
            await self.wait(lambda: self.consumed == self.sent)

    async def send(self, generation, data, timestamp):
        if self.closed or self.writer is None:
            raise ConnectionError('wire_unavailable')
        packet = encode(Frame(0x10, data))
        self.writer.write(packet)
        await asyncio.wait_for(self.writer.drain(), self.timeout)
        self.tx_hash.update(packet)
        self.output += len(packet)

    async def flush(self):
        await self.wait(lambda: self.received == self.output)
        if self.tx_hash.digest() != self.rx_hash.digest():
            raise AssertionError('wire_payload_mismatch')

    async def close(self):
        if self.closed:
            return
        self.closed = True
        if self.server:
            self.server.close()
        for writer in (self.client, self.writer):
            if writer:
                writer.close()
        for task in self.tasks:
            task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)
        for writer in (self.client, self.writer):
            if writer:
                try:
                    await asyncio.wait_for(writer.wait_closed(), self.timeout)
                except (OSError, TimeoutError):
                    pass
        if self.server:
            await asyncio.wait_for(self.server.wait_closed(), self.timeout)
        self.progress.set()

    def snapshot(self):
        return dict(input_bytes=self.consumed, output_bytes=self.received,
                    output_frames=self.frames, payload_match=self.tx_hash.digest() == self.rx_hash.digest(),
                    closed=self.closed, tasks_finished=all(t.done() for t in self.tasks),
                    error=type(self.error).__name__ if self.error else None)


class LoopbackTransport(SimulationTransport):
    def __init__(self, *args, **kwargs):
        kwargs['clock'] = RealClock()
        super().__init__(*args, **kwargs)
        self.wire = LoopbackWire(super().feed_media, self.config.initialization_timeout)

    async def feed_media(self, data):
        await self.wire.feed(data)

    async def _dispatch(self, generation, data, timestamp):
        await self.wire.send(generation, data, timestamp)
        await super()._dispatch(generation, data, timestamp)

    async def close(self):
        if self.closed:
            return
        try:
            await super().close()
            await self.wire.flush()
        finally:
            await self.wire.close()


async def run_interop(count=1, scenario='optout'):
    config = SimulationConfig()
    if not 1 <= count <= config.max_sessions:
        raise ValueError('session_count_out_of_bounds')
    capacity = Capacity(config)
    registry = CallRegistry(capacity)
    transports = []
    def factory(*args, **kwargs):
        transport = LoopbackTransport(*args, **kwargs)
        transports.append(transport)
        return transport
    started = time.perf_counter()
    try:
        results = await asyncio.gather(*(run_one(config, registry, scenario=scenario,
                                    transport_factory=factory) for _ in range(count)), return_exceptions=True)
    finally:
        # Independently close sockets even if setup fails or the runner is cancelled.
        await asyncio.gather(*(t.wire.close() for t in transports))
    for result in results:
        if isinstance(result, BaseException):
            raise result
        if any(value != 'completed' for value in result['cleanup_results'].values()):
            raise AssertionError('independent_cleanup_failed')
    if registry.entries or any(capacity.snapshot().values()):
        raise AssertionError('resources_not_released')
    wires = [t.wire.snapshot() for t in transports]
    if not all(w['payload_match'] and w['output_frames'] > 0 and w['tasks_finished'] and not w['error'] for w in wires):
        raise AssertionError('wire_verification_failed')
    return dict(mode='loopback_synthetic', sessions=count, scenario=scenario, results=results,
                wires=wires, capacity_after_cleanup=capacity.snapshot(),
                elapsed_ms=round((time.perf_counter()-started)*1000, 2),
                native_asterisk_verified=False, caller_audibility_verified=False,
                external_connections=False, production_enabled=False)


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sessions', type=int, choices=range(1, 11), default=1)
    parser.add_argument('--scenario', choices=('optout', 'refusal', 'handoff'), default='optout')
    args = parser.parse_args()
    try:
        result = asyncio.run(run_interop(args.sessions, args.scenario))
    except (SimulationFailure, SimulationTimeout) as exc:
        import sys
        print(json.dumps(exc.report, indent=2), file=sys.stderr)
        raise SystemExit(1)
    print(json.dumps(result, indent=2))
