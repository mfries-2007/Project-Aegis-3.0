from delta_rest_client import DeltaRestClient

print("=" * 80)

methods = [
    name
    for name in dir(DeltaRestClient)
    if not name.startswith("_")
]

methods.sort()

for method in methods:
    print(method)