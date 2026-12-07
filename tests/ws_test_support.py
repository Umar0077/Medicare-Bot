"""Bounded synchronous ASGI WebSocket tests; no production timeout changes.

Starlette's synchronous receive has no timeout. Bound its AnyIO portal operations
and ASGI task, so a missing expected frame fails instead of hanging discovery.
"""
import time
import anyio
from fastapi.testclient import TestClient as BaseTestClient


class TestClient(BaseTestClient):
    receive_timeout = 5.0
    session_timeout = 30.0

    def websocket_connect(self, *args, **kwargs):
        session = super().websocket_connect(*args, **kwargs)
        deadline = time.monotonic() + self.session_timeout
        original_run = session._run

        async def bounded_run(*, task_status):
            with anyio.fail_after(self.session_timeout):
                await original_run(task_status=task_status)

        async def bounded_receive():
            remaining = min(self.receive_timeout, deadline-time.monotonic())
            if remaining <= 0:
                raise TimeoutError('WebSocket test session deadline exceeded')
            try:
                with anyio.fail_after(remaining):
                    return await session._send_rx.receive()
            except TimeoutError:
                raise TimeoutError('Expected WebSocket frame did not arrive before test deadline') from None

        async def bounded_send(message):
            with anyio.fail_after(self.receive_timeout):
                await session._receive_tx.send(message)

        session._run = bounded_run
        session.receive = lambda: session.portal.call(bounded_receive)
        session.send = lambda message: session.portal.call(bounded_send, message)
        return session
