import json

import pytest
from cli_tool import main


@pytest.mark.parametrize(
    "argv",
    [
        ["10", "0", "--json"],
        ["abc", "2", "--json"],
        ["nan", "2", "--json"],
        ["inf", "2", "--json"],
        ["10", "--json"],
    ],
)
def test_json_mode_errors_return_structured_json(argv: list[str], capsys) -> None:
    rc = main(argv)
    captured = capsys.readouterr()
    assert rc == 2
    payload = json.loads(captured.out)
    assert payload["ok"] is False
    assert isinstance(payload["error"], str) and len(payload["error"].strip()) > 0


def test_plain_mode_zero_division_writes_stderr(capsys) -> None:
    rc = main(["10", "0"])
    captured = capsys.readouterr()
    assert rc == 2
    assert captured.out.strip() == ""
    assert len(captured.err.strip()) > 0
