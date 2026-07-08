from exchange.websocket_manager import WebSocketManager


def printer(message):

    print(message)


manager = WebSocketManager()

manager.callback(printer)

manager.start()

manager.subscribe(
    "ticker",
    [
        "BTCUSDT",
        "ETHUSDT",
    ],
)

try:

    while True:
        pass

except KeyboardInterrupt:

    manager.stop()