from __future__ import annotations

import json
import logging
import threading
import time

import websocket


class DeltaWebSocketClient:

    SOCKET_URL = "wss://socket.delta.exchange"

    def __init__(self):

        self.logger = logging.getLogger(__name__)

        self.ws = None

        self.connected = False

        self.running = False

        self.thread = None

        self.callbacks = []

    def connect(self):

        if self.running:
            return

        self.running = True

        self.ws = websocket.WebSocketApp(
            self.SOCKET_URL,
            on_open=self._on_open,
            on_message=self._on_message,
            on_error=self._on_error,
            on_close=self._on_close,
        )

        self.thread = threading.Thread(
            target=self.ws.run_forever,
            daemon=True,
        )

        self.thread.start()

    def disconnect(self):

        self.running = False

        if self.ws:
            self.ws.close()

    def send(self, payload):

        if self.connected:
            self.ws.send(json.dumps(payload))

    def subscribe(
        self,
        channel,
        symbols,
    ):

        payload = {
            "type": "subscribe",
            "payload": {
                "channels": [
                    {
                        "name": channel,
                        "symbols": symbols,
                    }
                ]
            },
        }

        self.send(payload)

    def add_callback(self, callback):

        self.callbacks.append(callback)

    def _on_open(self, ws):

        self.connected = True

        self.logger.info("Connected.")

        ws.send(
            json.dumps(
                {
                    "type": "disable_heartbeat"
                }
            )
        )

    def _on_message(
        self,
        ws,
        message,
    ):

        data = json.loads(message)

        if data.get("type") == "heartbeat":
            return

        for callback in self.callbacks:
            callback(data)

    def _on_error(
        self,
        ws,
        error,
    ):

        self.logger.error(error)

    def _on_close(
        self,
        ws,
        code,
        reason,
    ):

        self.connected = False

        self.logger.warning(
            "Disconnected."
        )

        if self.running:

            time.sleep(3)

            self.connect()