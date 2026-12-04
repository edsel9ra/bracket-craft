from unittest.mock import AsyncMock

import pytest

from scripts import rotate_player_data_key as rotation

ADMIN = "postgresql+asyncpg://operator:fixture-dsn-password@localhost/fixture"
OLD = "fixture previous key (not a real secret)"
NEW = "fixture replacement key (not a real secret)"


@pytest.fixture
def cli_environment(monkeypatch, tmp_path):
    monkeypatch.setenv("DATABASE_ADMIN_URL", ADMIN)
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://runtime@localhost/fixture")
    for name, value in (("CURRENT", OLD), ("NEW", NEW)):
        mount = tmp_path / name
        mount.write_text(value, encoding="utf-8")
        monkeypatch.setenv(f"PLAYER_DATA_{name}_KEY_FILE", str(mount))


@pytest.mark.parametrize(("mode", "keys"), [("rotate", (OLD, NEW)), ("verify", (NEW,))])
def test_cli_reads_only_explicit_mounts(cli_environment, monkeypatch, capsys, mode, keys):
    if mode == "verify":
        monkeypatch.delenv("PLAYER_DATA_CURRENT_KEY_FILE")
    run = AsyncMock(return_value=rotation.Counts(3, 4, 2, 5, 1))
    monkeypatch.setattr(rotation, "run", run)
    assert rotation.main([mode]) == 0
    run.assert_awaited_once_with(ADMIN, mode, keys)
    output = capsys.readouterr().out
    assert "documentos=3" in output and "correos=2" in output
    assert all(secret not in output for secret in (ADMIN, OLD, NEW))


@pytest.mark.parametrize(
    "error", ["no_admin", "no_current", "no_new", "same_keys", "development_key", "positional_key"],
)
def test_cli_rejects_unsafe_inputs(cli_environment, monkeypatch, capsys, tmp_path, error):
    args = ["rotate"]
    if error == "no_admin":
        monkeypatch.delenv("DATABASE_ADMIN_URL")
    elif error == "no_current":
        monkeypatch.delenv("PLAYER_DATA_CURRENT_KEY_FILE")
    elif error == "no_new":
        monkeypatch.delenv("PLAYER_DATA_NEW_KEY_FILE")
    elif error == "same_keys":
        (tmp_path / "NEW").write_text(OLD, encoding="utf-8")
    elif error == "development_key":
        (tmp_path / "NEW").write_text(rotation.DEVELOPMENT_PLAYER_DATA_KEY, encoding="utf-8")
    else:
        args.append(NEW)
    run = AsyncMock()
    monkeypatch.setattr(rotation, "run", run)
    assert rotation.main(args) == 2
    run.assert_not_awaited()
    assert all(secret not in capsys.readouterr().err for secret in (ADMIN, OLD, NEW))


def test_cli_sanitizes_driver_errors(cli_environment, monkeypatch, capsys):
    monkeypatch.setattr(
        rotation, "run", AsyncMock(side_effect=RuntimeError(f"driver: {ADMIN} {OLD} {NEW}")),
    )
    assert rotation.main(["rotate"]) == 1
    captured = capsys.readouterr()
    assert "mediante verify" in captured.err
    assert all(secret not in captured.err + captured.out for secret in (ADMIN, OLD, NEW))
