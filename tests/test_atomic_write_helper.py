"""The one promise atomic_write makes, and the failure it must survive.

Two things are pinned here, and the pair is the point:

  * the target IS replaced on success, so "untouched when the write
    raises" cannot be satisfied by a function that does nothing at all;
  * when the write raises, the target keeps its previous bytes and no
    temporary file is left behind -- the crash-safety the helper exists
    for, asserted rather than assumed.

`mode` is gone (see the helper's docstring), so an append cannot be
requested: the temp file starts empty, so `"a"` would write only the new
text and rename it over the target, deleting what was there. The last
test guards that parameter from coming back.
"""

import pytest

from app.services.atomic_write_helper import atomic_write


def test_a_str_payload_replaces_the_target(tmp_path):
    target = tmp_path / "state.json"
    target.write_text('{"old": true}', encoding="utf-8")

    atomic_write(target, '{"new": true}')

    assert target.read_text(encoding="utf-8") == '{"new": true}'
    # Renamed into place, not left beside it.
    assert [p.name for p in tmp_path.iterdir()] == ["state.json"]


def test_a_failed_write_leaves_the_target_untouched(tmp_path):
    target = tmp_path / "state.json"
    target.write_text('{"old": true}', encoding="utf-8")

    # A dict is exactly what the old `str | dict | list` annotation
    # advertised. It cannot be written, so the raise happens after the
    # temp file already exists -- the moment a truncate-then-write
    # implementation would have destroyed the target.
    with pytest.raises(TypeError):
        atomic_write(target, {"new": True})

    assert target.read_text(encoding="utf-8") == '{"old": true}'
    # And no half-written temp file is left for a reader to pick up.
    assert [p.name for p in tmp_path.iterdir()] == ["state.json"]


def test_a_mode_cannot_be_requested(tmp_path):
    """An `"a"` would silently delete the target, so it must stay gone."""
    target = tmp_path / "state.json"
    target.write_text("keep me", encoding="utf-8")

    with pytest.raises(TypeError):
        atomic_write(target, " more", mode="a")

    assert target.read_text(encoding="utf-8") == "keep me"
