import pytest
from fastapi_scaffold_cli import __version__
from fastapi_scaffold_cli.main import main


def test_no_arguments_lists_commands(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([]) == 0
    out = capsys.readouterr().out
    assert __version__ in out
    for command in ("new", "add", "remove", "update", "info"):
        assert f"\n  {command}" in out


@pytest.mark.parametrize("command", ["new", "add", "remove"])
def test_command_without_arguments_shows_its_help(
    command: str, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main([command]) == 0
    out = capsys.readouterr().out
    assert out.startswith(f"用法：fastapi-scaffold {command}")
    assert "选项" in out
    assert "示例" in out
    assert "--dry-run" in out or "--port" in out


def test_old_add_module_name_is_gone(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["add-module", "orders"])
    assert exc.value.code == 2
