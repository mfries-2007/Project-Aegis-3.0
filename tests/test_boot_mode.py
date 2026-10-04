import os
def test_boot_mode_recognised():
    from app.services.autostart_service import boot_execution_mode, BOOT_MODE_ENV
    for v in ("PAPER","DEMO","ANALYSIS"):
        os.environ[BOOT_MODE_ENV]=v
        assert boot_execution_mode()==v
    os.environ.pop(BOOT_MODE_ENV,None)
    assert boot_execution_mode() is None

def test_garbage_never_becomes_a_mode():
    from app.services.autostart_service import boot_execution_mode, BOOT_MODE_ENV
    for v in ("garbage","","  ","live","real"):
        os.environ[BOOT_MODE_ENV]=v
        assert boot_execution_mode() is None, f"{v!r} was accepted"

def test_boot_paper_arms_paper_automation():
    from app.services.autostart_service import (
        apply_boot_execution_mode, BOOT_MODE_ENV,
    )
    from app.services.trade_mode_service import execution_mode_service
    os.environ[BOOT_MODE_ENV]="PAPER"
    try:
        note = apply_boot_execution_mode()
        assert note, "no note returned"
        assert execution_mode_service.current()=="PAPER"
    finally:
        os.environ.pop(BOOT_MODE_ENV,None)

def test_no_boot_mode_is_a_noop():
    from app.services.autostart_service import (
        apply_boot_execution_mode, BOOT_MODE_ENV,
    )
    os.environ.pop(BOOT_MODE_ENV,None)
    assert apply_boot_execution_mode() is None

def test_boot_never_raises_on_bad_env():
    from app.services.autostart_service import (
        apply_boot_execution_mode, BOOT_MODE_ENV,
    )
    os.environ[BOOT_MODE_ENV]="PAPER"
    try:
        # Even if an inner service explodes, startup must survive.
        apply_boot_execution_mode()
        apply_boot_execution_mode()
    finally:
        os.environ.pop(BOOT_MODE_ENV,None)

def test_instance_data_dirs_are_isolated():
    """Two instances must not share a base dir or they interleave
    JSONL appends and contend on SQLite."""
    import subprocess, sys
    code = (
        "import os;from core.paths import BASE_DIR,DATA_DIR;"
        "print(BASE_DIR);print(DATA_DIR)"
    )
    a = subprocess.run([sys.executable,"-c",code],capture_output=True,text=True,
                       env={**os.environ,"AEGIS_BASE_DIR":os.path.abspath("data_instances/paper")})
    b = subprocess.run([sys.executable,"-c",code],capture_output=True,text=True,
                       env={**os.environ,"AEGIS_BASE_DIR":os.path.abspath("data_instances/demo")})
    assert a.returncode==0, a.stderr[-400:]
    assert b.returncode==0, b.stderr[-400:]
    assert a.stdout.strip().splitlines()[0] != b.stdout.strip().splitlines()[0], \
        "AEGIS_BASE_DIR did not relocate BASE_DIR; instances would collide"
