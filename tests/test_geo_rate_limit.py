from agent.modules import geo


def test_osm_rate_limiter_spaces_requests_per_process(monkeypatch):
    now = [100.0]
    sleeps = []
    monkeypatch.setattr(geo.time, "monotonic", lambda: now[0])

    def fake_sleep(delay):
        sleeps.append(delay)
        now[0] += delay

    monkeypatch.setattr(geo.time, "sleep", fake_sleep)
    monkeypatch.setattr(
        geo,
        "_LAST_REQUEST_AT",
        {"nominatim": 99.5, "overpass": 100.0},
    )

    geo._wait_for_rate_slot("nominatim", 1.0)

    assert sleeps == [0.5]
    assert geo._LAST_REQUEST_AT["nominatim"] == 100.5


def test_osm_rate_limiter_rejects_unknown_service():
    import pytest

    with pytest.raises(ValueError, match="invalid rate-limit"):
        geo._wait_for_rate_slot("unknown", 1.0)
