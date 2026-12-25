"""The examples of docs/SERVER.md and the serve section of docs/CLI.md are real."""

from __future__ import annotations

import json
import re
from pathlib import Path

from fastapi.testclient import TestClient

from ivotrace.cli import build_parser
from ivotrace.server.settings import ServerSettings, load_settings

DOCS = Path(__file__).resolve().parents[2] / "docs"
SERVER_MD = (DOCS / "SERVER.md").read_text(encoding="utf-8")


def _block(language: str) -> str:
    [block] = re.findall(rf"```{language}\n(.*?)```", SERVER_MD, flags=re.DOTALL)
    return block


def test_the_configuration_example_is_valid(tmp_path: Path) -> None:
    (tmp_path / "config.toml").write_text(_block("toml"), encoding="utf-8")
    settings = load_settings(data_dir=tmp_path)
    assert settings.port == 8100
    assert settings.database_url == "postgresql+psycopg://ivotrace@db.example:5432/ivotrace"


def test_the_settings_table_lists_every_setting() -> None:
    rows = re.findall(r"^\| `(\w+)` \|(.*?)\| `(IVOTRACE_\w+)` \|", SERVER_MD, flags=re.M)
    assert {name for name, _, _ in rows} == set(ServerSettings.model_fields)
    assert all(variable == f"IVOTRACE_{name.upper()}" for name, _, variable in rows)


def test_the_error_example_is_what_the_api_returns(client: TestClient) -> None:
    client.post("/api/v1/projects", json={"name": "warehouse"})
    response = client.post("/api/v1/projects", json={"name": "warehouse"})
    assert response.status_code == 409
    assert response.json() == json.loads(_block("json"))


def test_the_cli_reference_lists_every_serve_option() -> None:
    cli_md = (DOCS / "CLI.md").read_text(encoding="utf-8")
    section = cli_md.split("## `ivotrace serve`", 1)[1].split("\n## ", 1)[0]
    documented = set(re.findall(r"^\| `(--[\w-]+)", section, flags=re.M))
    sub = next(a for a in build_parser()._subparsers._group_actions)  # type: ignore[union-attr]
    serve = sub.choices["serve"]  # type: ignore[attr-defined]
    options = {
        option
        for action in serve._actions
        for option in action.option_strings
        if option.startswith("--") and option not in {"--help", "--quiet", "--verbose"}
    }
    assert documented == options
