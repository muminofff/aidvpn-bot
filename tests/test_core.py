import hashlib
import hmac
import json
import time
from urllib.parse import urlencode

import pytest

from app.catalog import get_plan
from app.telegram_auth import InitDataError, validate_init_data


def signed_data(token="test-token", user_id=42, auth_date=None):
    fields = {
        "auth_date": str(auth_date or int(time.time())),
        "query_id": "AAHtest",
        "user": json.dumps({"id": user_id, "first_name": "Test", "username": "tester"}, separators=(",", ":")),
    }
    check = "\n".join(f"{k}={v}" for k, v in sorted(fields.items()))
    secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    fields["hash"] = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    return urlencode(fields)


def test_valid_init_data():
    result = validate_init_data(signed_data(), "test-token")
    assert result.id == 42
    assert result.username == "tester"


def test_wrong_signature_rejected():
    with pytest.raises(InitDataError):
        validate_init_data(signed_data(), "another-token")


def test_expired_session_rejected():
    with pytest.raises(InitDataError):
        validate_init_data(signed_data(auth_date=int(time.time()) - 90000), "test-token")


def test_catalog_integrity():
    assert get_plan("month").days == 30
    assert get_plan("quarter").stars == 390
    assert get_plan("__unknown") is None
