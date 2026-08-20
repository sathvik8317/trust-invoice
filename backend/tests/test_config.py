from decimal import Decimal

from app import config


def test_confidence_threshold_default():
    assert config.CONFIDENCE_THRESHOLD == 0.85


def test_money_tolerance_default_is_decimal():
    assert config.MONEY_TOLERANCE == Decimal("0.01")
    assert isinstance(config.MONEY_TOLERANCE, Decimal)


def test_frontend_origin_default():
    assert config.FRONTEND_ORIGIN == "http://localhost:5173"


def test_database_url_has_a_default():
    assert config.DATABASE_URL  # non-empty regardless of .env contents
