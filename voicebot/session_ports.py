"""Transport-independent session I/O. Importing this module starts no services.

Text carries the existing session command language (or a typed user utterance).
Audio is input PCM16, or encoded TTS output: these are deliberately distinct
directions. A future media adapter must decode output, not reinterpret it as PCM.
Playback acknowledgments are supplied by the transport; sending is not playback.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal, Protocol


class TransportClosed(Exception):
    """The peer has disconnected; independent of any network framework."""


@dataclass(frozen=True)
class SessionInput:
    kind: Literal["text", "audio", "disconnect", "command", "media_ready", "playout_complete", "transcript"]
    text: str = ""
    audio: bytes = b""
    command: dict[str, Any] | None = None
    epoch: int = -1
    generation_id: int = -1
    input_ready: bool = False
    output_ready: bool = False
    confidence: float = 0.0
    ambiguous: bool = False
    transcription_failed: bool = False


class SessionTransport(Protocol):
    """One session owns one transport. Implementations must preserve send order.

receive() returns a disconnect input or raises TransportClosed on peer closure.
No method may infer consent, acknowledge playback, or initiate a telephone call.
The current event payloads remain backward compatible with the browser console.
"""

    async def open(self) -> None: ...
    async def receive(self) -> SessionInput: ...
    async def send_event(self, payload: dict[str, Any]) -> None: ...
    async def send_audio(self, encoded_audio: bytes) -> None: ...
    async def close(self) -> None: ...
