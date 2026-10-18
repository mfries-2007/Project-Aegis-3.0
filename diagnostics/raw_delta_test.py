import requests

from config.settings import settings

# Credentials come from .env through config.settings, the same source every
# other diagnostic uses (see diagnostics/minimal_key_test.py). The literal
# key/secret that used to sit on these two lines were committed in f06c438
# and pushed to origin/main, so removing them here does NOT un-publish them:
# the pair must be rotated at Delta Exchange and purged from history.
API_KEY = settings.delta_api_key
API_SECRET = settings.delta_api_secret

# The India instance, matching exchange.endpoints.BASE_URL. These keys are
# provisioned against api.india.delta.exchange, so a request to the global
# host would fail auth even with correct credentials.
url = "https://api.india.delta.exchange/v2/profile"

headers = {
    "api-key": API_KEY,
    "User-Agent": "test",
}

response = requests.get(url, headers=headers)

print("STATUS:", response.status_code)
print("BODY:", response.text)