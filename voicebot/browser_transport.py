"""Browser WebSocket framing adapter; no conversation or audio policy."""
from __future__ import annotations

import json
from typing import Any, Protocol

from starlette.websockets import WebSocketDisconnect

from .session_ports import SessionInput, TransportClosed


class BrowserSocket(Protocol):
    async def accept(self) -> None: ...
    async def receive(self) -> dict[str, Any]: ...
    async def send_text(self, data: str) -> None: ...
    async def send_bytes(self, data: bytes) -> None: ...
    async def close(self) -> None: ...


class BrowserTransport:
    supports_quiet_speech = True

    def __init__(self, socket: BrowserSocket) -> None:
        self.socket = socket

    async def open(self) -> None:
        await self.socket.accept()

    async def receive(self) -> SessionInput:
        while True:
            try:
                message = await self.socket.receive()
            except WebSocketDisconnect as exc:
                raise TransportClosed() from exc
            if message.get("type") == "websocket.disconnect":
                return SessionInput("disconnect")
            if message.get("text") is not None:
                return SessionInput("text", text=message["text"])
            if message.get("bytes") is not None:
                return SessionInput("audio", audio=message["bytes"])

    async def send_event(self, payload: dict[str, Any]) -> None:
        # Keep the exact existing serializer, including spaces and ASCII escaping.
        await self.socket.send_text(json.dumps(payload))

    async def send_audio(self, encoded_audio: bytes) -> None:
        await self.socket.send_bytes(encoded_audio)

    async def close(self) -> None:
        await self.socket.close()
