import json

with open('data/candles/XRPUSD/1m.json') as f:
    content = f.read()

print('File length:', len(content))
print('First char:', repr(content[0]))
print('Last char:', repr(content[-1]))

# Try to find where first array ends
depth = 0
in_string = False
escape = False
for i, ch in enumerate(content):
    if escape:
        escape = False
        continue
    if ch == '\\':
        escape = True
        continue
    if in_string:
        if ch == '"':
            in_string = False
        continue
    if ch == '"':
        in_string = True
        continue
    if ch == '[':
        depth += 1
    elif ch == ']':
        depth -= 1
        if depth == 0:
            print(f'First array closes at position {i}')
            after = content[i:i+200]
            print(f'Content after array (next 200 chars): {repr(after)}')
            break
else:
    print('Array never closes - depth ended at', depth)

# Try json.load
try:
    data = json.loads(content)
    print('json.loads succeeded, type:', type(data))
    if isinstance(data, list):
        print('List length:', len(data))
except Exception as e:
    print('json.loads failed:', e)
    # Try raw_decode
    decoder = json.JSONDecoder()
    obj, end = decoder.raw_decode(content)
    print('raw_decode succeeded, type:', type(obj))
    print('End position:', end)
    print('Content after (next 100):', repr(content[end:end+100]))
