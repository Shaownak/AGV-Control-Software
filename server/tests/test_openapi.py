"""The UI's TypeScript types are generated from ui/openapi.json; it must match the backend."""

from fcs_server import openapi


def test_ui_openapi_schema_is_current() -> None:
    assert openapi.main(["--check"]) == 0, (
        "ui/openapi.json is stale: run `python -m fcs_server.openapi` and `npm --prefix ui run gen:api`"
    )
