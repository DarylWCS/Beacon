from app.atlas.seed import series_from


def test_series_from_is_deterministic_and_matches_prototype():
    # Ported from data.jsx seriesFrom(7, 16, 90, 8, 0.25) — first three points.
    out = series_from(7, 16, 90, 8, 0.25)
    assert len(out) == 16
    assert out[:3] == [90, 91, 87]
    assert all(v >= 0 for v in out)
