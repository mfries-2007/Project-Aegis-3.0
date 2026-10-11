"""Parse-check one file (avoids the quoting layer for -c one-liners)."""
import ast
import sys

path = sys.argv[1]
ast.parse(open(path, encoding="utf-8").read())
print(f"PARSE OK {path}")
