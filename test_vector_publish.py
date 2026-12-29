import importlib.util
from pathlib import Path
import pytest


spec = importlib.util.spec_from_file_location(
    "vector_updater", Path(__file__).parent / "scripts" / "update-vector-map.py"
)
updater = importlib.util.module_from_spec(spec)
spec.loader.exec_module(updater)


def test_publish_and_rollback_preserve_previous_archive(tmp_path, monkeypatch):
    def validate(path):
        if not path.read_bytes().startswith(b"valid"):
            raise ValueError("Invalid archive")

    monkeypatch.setattr(updater, "validate", validate)
    first, second = tmp_path / "first", tmp_path / "second"
    first.write_bytes(b"valid first")
    second.write_bytes(b"valid second")
    root = tmp_path / "store"
    root.mkdir()
    original = updater.activate(root, first, {})
    updated = updater.activate(root, second, original, {"ETag": "later"})
    assert updated["previous"] == original["active"]
    assert (root / f'{original["active"]}.pmtiles').read_bytes() == first.read_bytes()
    second.write_bytes(b"corrupt")
    with pytest.raises(ValueError):
        updater.activate(root, second, updated)
    assert updater.read_state(root) == updated
    updater.rollback(root, updated)
    rolled_back = updater.read_state(root)
    assert rolled_back["active"] == original["active"]
    assert rolled_back["previous"] == updated["active"]
    assert rolled_back["last_processed"] == {"ETag": "later"}
