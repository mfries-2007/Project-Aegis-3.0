from config.settings import settings
from config.constants import DELTA_REST_URL
from exchange.auth import AuthenticationManager

print("=" * 60)
print("BASE URL :", DELTA_REST_URL)
print("KEY START:", settings.delta_api_key[:8])
print("KEY LEN  :", len(settings.delta_api_key))
print("SECRET LEN:", len(settings.delta_api_secret))
print("=" * 60)

auth = AuthenticationManager()

headers = auth.build_headers(
    method="GET",
    path="/v2/profile",
)

print(headers)