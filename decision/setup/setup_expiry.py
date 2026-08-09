"""
Setup Expiry
"""

import time


class SetupExpiry:

    def __init__(self):

        self.created = time.time()

    def expired(

        self,

        seconds=60,

    ):

        return (

            time.time()

            - self.created

            > seconds

        )