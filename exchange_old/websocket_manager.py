from __future__ import annotations

import threading
import time

from exchange.websocket_client import DeltaWebSocketClient


class WebSocketManager:

    def __init__(self):

        self.client = DeltaWebSocketClient()

        self.subscriptions = []

        self.ping_thread = None

    def start(self):

        self.client.connect()

        self.ping_thread = threading.Thread(
            target=self._heartbeat,
            daemon=True,
        )

        self.ping_thread.start()

    def stop(self):

        self.client.disconnect()

    def subscribe(
        self,
        channel,
        symbols,
    ):

        self.subscriptions.append(
            (channel, symbols)
        )

        while not self.client.connected:

            time.sleep(0.2)

        self.client.subscribe(
            channel,
            symbols,
        )

    def callback(
        self,
        fn,
    ):

        self.client.add_callback(fn)

    def _heartbeat(self):

        while self.client.running:

            time.sleep(30)

            if self.client.connected:

                self.client.send(
                    {
                        "type": "ping"
                    }
                )