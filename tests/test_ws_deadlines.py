import unittest
from fastapi import FastAPI, WebSocket
from starlette.websockets import WebSocketDisconnect
from ws_test_support import TestClient


class WebSocketDeadlineTests(unittest.TestCase):
    def test_missing_frame_fails_and_session_closes(self):
        app = FastAPI()
        closed = []
        @app.websocket('/silent')
        async def silent(ws: WebSocket):
            await ws.accept()
            try:
                await ws.receive_text()
            except WebSocketDisconnect:
                pass
            finally:
                closed.append(True)
        client = TestClient(app)
        client.receive_timeout = .05
        with client.websocket_connect('/silent') as ws:
            with self.assertRaisesRegex(TimeoutError, 'Expected WebSocket frame'):
                ws.receive_text()
        self.assertTrue(closed)

    def test_valid_frame_and_close_are_unchanged(self):
        app = FastAPI()
        @app.websocket('/echo')
        async def echo(ws: WebSocket):
            await ws.accept()
            await ws.send_text(await ws.receive_text())
            await ws.close()
        with TestClient(app).websocket_connect('/echo') as ws:
            ws.send_text('fictional')
            self.assertEqual(ws.receive_text(), 'fictional')
            self.assertEqual(ws.receive()['type'], 'websocket.close')
