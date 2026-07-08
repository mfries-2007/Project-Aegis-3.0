import hashlib
import hmac
import time

import requests

from config.settings import settings

BASE_URL = "https://api.delta.exchange"

METHOD = "GET"

PATH = "/v2/profile"

timestamp = str(int(time.time()))

payload = METHOD + timestamp + PATH

signature = hmac.new(
    settings.delta_api_secret.encode(),
    payload.encode(),
    hashlib.sha256,
).hexdigest()

headers = {
    "Accept": "application/json",
    "Content-Type": "application/json",
    "User-Agent": "python-3.14",
    "api-key": settings.delta_api_key,
    "signature": signature,
    "timestamp": timestamp,
}

response = requests.get(
    BASE_URL + PATH,
    headers=headers,
)

print("=" * 80)
print("STATUS :", response.status_code)
print("=" * 80)
print(response.text)