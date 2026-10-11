import traceback
try:
    import decision.sandbox_leverage as s
    print("shim import OK")
    print("cap=", s.SANDBOX_LEVERAGE_CAP)
    r = s.resolve_sandbox_leverage(100.0, 1.4078, 1.4078*(1-0.00472))
    print("100x ->", r)
except Exception:
    traceback.print_exc()
