from app.models.atlas import Board, Card, Alert, AlertRead, UserPref


def test_models_have_expected_tables():
    assert Board.__tablename__ == "atlas_boards"
    assert Card.__tablename__ == "atlas_cards"
    assert Alert.__tablename__ == "atlas_alerts"
    assert AlertRead.__tablename__ == "atlas_alert_reads"
    assert UserPref.__tablename__ == "atlas_user_prefs"
