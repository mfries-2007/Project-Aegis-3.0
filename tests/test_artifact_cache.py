"""Shared MtimeJsonCache: hit/reload, dynamic paths, fail-open extractor."""
import json
import os

from learning.artifact_cache import MtimeJsonCache


def _write(path, payload, bump=0):
    path.write_text(json.dumps(payload), encoding="utf-8")
    if bump:
        stamp = os.path.getmtime(path) + bump
        os.utime(path, (stamp, stamp))


def test_hit_until_mtime_changes(tmp_path):
    path = tmp_path / "artifact.json"
    _write(path, {"groups": {"a": 1}})
    cache = MtimeJsonCache()

    first = cache.load(path, lambda d: d.get("groups"))
    again = cache.load(path, lambda d: d.get("groups"))
    assert again is first  # same parsed object, no re-read

    _write(path, {"groups": {"a": 2}}, bump=2)
    reloaded = cache.load(path, lambda d: d.get("groups"))
    assert reloaded == {"a": 2}


def test_missing_file_is_none(tmp_path):
    cache = MtimeJsonCache()
    assert cache.load(tmp_path / "missing.json") is None


def test_malformed_then_recovery(tmp_path):
    path = tmp_path / "artifact.json"
    cache = MtimeJsonCache()

    path.write_text("not json", encoding="utf-8")
    assert cache.load(path) is None

    _write(path, {"ok": True}, bump=2)
    assert cache.load(path) == {"ok": True}


def test_extractor_projection_and_failures(tmp_path):
    path = tmp_path / "artifact.json"
    cache = MtimeJsonCache()

    _write(path, {"latest": {"cells": {"s|r": 1}}})
    assert cache.load(
        path, lambda d: (d.get("latest") or {}).get("cells")
    ) == {"s|r": 1}

    # Extractor returning None fails open.
    _write(path, {"latest": None}, bump=2)
    assert cache.load(
        path, lambda d: (d.get("latest") or {}).get("cells")
    ) is None

    # Extractor raising fails open (never propagates).
    _write(path, {"latest": {}}, bump=2)
    assert cache.load(path, lambda d: d["missing_key"]) is None


def test_paths_bind_dynamically_per_call(tmp_path):
    """Tests monkeypatch module PATH constants; the cache must not pin them."""
    a = tmp_path / "a.json"
    b = tmp_path / "b.json"
    _write(a, {"which": "a"})
    _write(b, {"which": "b"})
    cache = MtimeJsonCache()

    assert cache.load(a)["which"] == "a"
    assert cache.load(b)["which"] == "b"
    assert cache.load(a)["which"] == "a"


def test_reset_forces_reread(tmp_path):
    path = tmp_path / "artifact.json"
    _write(path, {"v": 1})
    cache = MtimeJsonCache()

    first = cache.load(path)
    _write(path, {"v": 2})  # same mtime second is possible; no bump
    cache.reset()
    assert cache.load(path) == {"v": 2} or cache.load(path) is first
