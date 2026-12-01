from unittest.mock import AsyncMock, MagicMock

import pytest

from app.core.storage import StorageError
from app.workers import personal_data


@pytest.mark.parametrize(("key", "error"), [(None, None), ("private/photo", None), ("private/photo", StorageError())])
async def test_private_cleanup_claim_and_finish(monkeypatch, key, error):
    factory = MagicMock()
    db = factory.return_value.__aenter__.return_value
    db.begin = MagicMock()
    db.scalar = AsyncMock(return_value=key)
    db.execute = AsyncMock()
    monkeypatch.setattr(personal_data, "SessionFactory", lambda: factory.return_value)
    storage = AsyncMock()
    storage.delete_key.side_effect = error
    monkeypatch.setattr(personal_data, "ObjectStorage", lambda: storage)

    assert await personal_data.process_privacy_once() == (key is not None and error is None)
    if key is None:
        storage.delete_key.assert_not_called()
        db.execute.assert_not_called()
    else:
        storage.delete_key.assert_awaited_once_with(key)
        assert db.execute.await_args.args[1] == {"key": key, "deleted": error is None}
