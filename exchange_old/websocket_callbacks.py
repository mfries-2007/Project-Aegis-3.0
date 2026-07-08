"""
Callback Registry
"""

from __future__ import annotations

from collections import defaultdict


class CallbackRegistry:

    def __init__(self):

        self._callbacks = defaultdict(list)

    def register(
        self,
        message_type: str,
        callback,
    ):

        self._callbacks[message_type].append(callback)

    def dispatch(self, message: dict):

        message_type = message.get("type")

        for callback in self._callbacks.get(message_type, []):

            callback(message)

    def clear(self):

        self._callbacks.clear()