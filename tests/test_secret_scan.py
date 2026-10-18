"""The secret scan must be able to fail.

The gate it replaces printed a warning and exited 0 whatever it found, so
it reported a clean tree and a leaked key identically. These tests pin the
two halves of that: a credential-shaped literal is a finding, and the
shapes that merely look like one (placeholders, env lookups, metadata
names) are not.
"""

from tools.secret_scan import main, scan, scan_line


def _write(tmp_path, name, body):
    path = tmp_path / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    return path


def test_provider_shaped_key_is_a_finding():
    # The fixture is the point of the test; say so on the line.
    findings = scan_line('KEY = "sk-abcdefghijklmnopqrstuvwx"')  # pragma: allowlist secret
    assert findings and "provider-shaped" in findings[0]


def test_aws_key_is_a_finding():
    findings = scan_line('aws = "AKIAIOSFODNN7EXAMPLE"')  # pragma: allowlist secret
    assert findings


def test_long_literal_on_a_secret_name_is_a_finding():
    findings = scan_line('client_secret = "8f14e45fceea167a5a36dedd4bea2543"')
    assert findings and "client_secret" in findings[0]


def test_placeholder_is_not_a_finding():
    assert scan_line('API_KEY = "your_key_here"') == []
    assert scan_line('API_KEY = "<token>"') == []
    assert scan_line('API_KEY = "REDACTED"') == []
    assert scan_line('API_KEY = "changeme"') == []


def test_environment_lookup_is_not_a_finding():
    assert scan_line('API_KEY = os.environ["DELTA_API_KEY"]') == []
    assert scan_line('API_KEY = os.getenv("DELTA_API_KEY", "")') == []


def test_metadata_name_is_not_a_finding():
    # `token_type` promises a label, not a credential.
    assert scan_line('token_type = "Bearer nothing-to-see-here-1234"') == []


def test_short_value_is_not_a_finding():
    assert scan_line('API_KEY = "abc123"') == []


def test_url_is_not_a_finding():
    assert scan_line(
        'API_KEY = "https://example.com/keys/not-a-secret-value"'
    ) == []


def test_allowlist_marker_clears_a_single_line():
    """An intentional fixture must say so, and only on its own line."""
    marked = 'API_KEY = "sk-abcdefghijklmnopqrstuvwx"  # pragma: allowlist secret'
    assert scan_line(marked) == []
    unmarked = 'API_KEY = "sk-abcdefghijklmnopqrstuvwx"'  # pragma: allowlist secret
    assert scan_line(unmarked) != []


def test_scan_finds_a_secret_in_a_file(tmp_path):
    _write(
        tmp_path,
        "sample.py",
        'TOKEN = "sk-abcdefghijklmnopqrstuvwx"\n',  # pragma: allowlist secret
    )
    findings, scanned, _ = scan(tmp_path)
    assert scanned == 1
    assert len(findings) == 1
    assert findings[0]["line"] == 1


def test_vendored_directory_is_skipped_and_named(tmp_path):
    _write(
        tmp_path,
        "node_modules/vendored.py",
        'TOKEN = "sk-abcdefghijklmnopqrstuvwx"\n',  # pragma: allowlist secret
    )
    findings, scanned, skipped = scan(tmp_path)
    assert findings == []
    assert scanned == 0
    assert "node_modules" in skipped


def test_main_exit_codes(tmp_path):
    _write(tmp_path, "clean.py", 'API_KEY = "your_key_here"\n')
    assert main(["--root", str(tmp_path)]) == 0

    _write(
        tmp_path,
        "leaky.py",
        'API_KEY = "sk-abcdefghijklmnopqrstuvwx"\n',  # pragma: allowlist secret
    )
    assert main(["--root", str(tmp_path)]) == 1
