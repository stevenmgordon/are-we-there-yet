import json

from cli_tool import main


def test_happy_path_json(capsys) -> None:
    rc = main(["10", "4", "--json"])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload == {"ok": True, "result": 2.5}
