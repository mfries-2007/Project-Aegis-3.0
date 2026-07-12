"""
Exchange Exceptions
"""


class ExchangeError(Exception):
    pass


class AuthenticationError(ExchangeError):
    pass


class RequestError(ExchangeError):
    pass