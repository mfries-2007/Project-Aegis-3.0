import requests
from config.settings import settings

url = "https://api.delta.exchange/v2/tickers"

headers = {
    "api-key": settings.delta_api_key,
    "User-Agent": "test",
}

response = requests.get(url, headers=headers)

print("STATUS:", response.status_code)
print("BODY:", response.text)