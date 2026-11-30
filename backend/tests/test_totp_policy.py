from base64 import b32encode
from datetime import datetime, timezone

import pytest

from app.modules.totp.policy import matching_step

RFC_6238_SHA1_KEY = b32encode(b"12345678901234567890").decode("ascii")


@pytest.mark.parametrize(
    ("timestamp", "code"),
    [(59, "287082"), (1111111109, "081804"), (1111111111, "050471"), (20000000000, "353130")],
)
def test_rfc_6238_vectors_and_replay(timestamp, code):
    step = timestamp // 30
    now = datetime.fromtimestamp(timestamp, timezone.utc)
    assert matching_step(RFC_6238_SHA1_KEY, code, now, step - 1) == step
    assert matching_step(RFC_6238_SHA1_KEY, code, now, step) is None
    assert matching_step(RFC_6238_SHA1_KEY, "not a code", now, None) is None


def test_totp_accepts_only_the_adjacent_steps():
    assert matching_step(RFC_6238_SHA1_KEY, "287082", datetime.fromtimestamp(60, timezone.utc), None) == 1
    assert matching_step(RFC_6238_SHA1_KEY, "287082", datetime.fromtimestamp(29, timezone.utc), None) == 1
    assert matching_step(RFC_6238_SHA1_KEY, "287082", datetime.fromtimestamp(90, timezone.utc), None) is None
