import requests

API_KEY = "7mrhb1LReG4expEx2BCJUV7SEgf208"
API_SECRET = "ISiJdi6EkTtYcUccZkwjpbv7aUiD825gFolbRgnBnn5PqeAlHSgWDYII3qyF"

url = "https://api.delta.exchange/v2/profile"

headers = {
    "api-key": API_KEY,
    "User-Agent": "test",
}

response = requests.get(url, headers=headers)

print("STATUS:", response.status_code)
print("BODY:", response.text)