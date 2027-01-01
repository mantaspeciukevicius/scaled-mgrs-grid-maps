import pytest
import render_admission


@pytest.fixture(autouse=True)
def reset_render_rate_limits(monkeypatch):
    monkeypatch.setattr(render_admission, 'buckets', {})
