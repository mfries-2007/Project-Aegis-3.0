"""
Entry Trigger
"""


class Trigger:

    def check(

        self,

        valid,

        expired,

    ):

        if expired:

            return "EXPIRED"

        if valid:

            return "READY"

        return "WAIT"