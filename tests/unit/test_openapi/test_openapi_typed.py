"""OpenAPI response-typing quality gate (Phase 1 item 4).

Runs the exported-schema check in-suite (so `make test` enforces it) and proves
the checker actually has teeth by feeding it hand-built schemas.
"""

from scripts.check_openapi_types import (
    find_untyped_response_fields,
    _is_any,
)


def test_live_api_has_no_untyped_response_fields():
    from src.api import rest_app

    violations = find_untyped_response_fields(rest_app.openapi())
    assert (
        violations == []
    ), "Untyped (Any) response fields found:\n  " + "\n  ".join(violations)


def test_is_any_recognizes_empty_schema():
    assert _is_any({}) is True
    assert _is_any({"title": "X", "description": "y"}) is True
    assert _is_any(True) is True
    assert _is_any({"type": "number"}) is False
    assert _is_any({"$ref": "#/components/schemas/Foo"}) is False
    assert _is_any({"anyOf": [{"type": "string"}]}) is False


def _openapi_with(component_schema: dict) -> dict:
    return {
        "paths": {
            "/thing/{id}": {
                "get": {
                    "responses": {
                        "200": {
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "$ref": "#/components/schemas/Thing"
                                    }
                                }
                            }
                        }
                    }
                }
            }
        },
        "components": {"schemas": {"Thing": component_schema}},
    }


def test_gate_detects_plain_any_property():
    schema = {
        "type": "object",
        "properties": {
            "ok": {"type": "boolean"},
            "blob": {},  # Optional[Any]
        },
    }
    violations = find_untyped_response_fields(_openapi_with(schema))
    assert any("blob" in v for v in violations)
    assert not any("ok" in v for v in violations)


def test_gate_detects_untyped_array_items():
    schema = {
        "type": "object",
        "properties": {
            "series": {"type": "array", "items": {}},  # list[Any]
        },
    }
    violations = find_untyped_response_fields(_openapi_with(schema))
    assert any("series[]" in v for v in violations)


def test_gate_ignores_opaque_download_body():
    # A wholly-empty application/json body is an opaque download, not a model.
    openapi = {
        "paths": {
            "/download": {
                "get": {
                    "responses": {
                        "200": {
                            "content": {"application/json": {"schema": {}}}
                        }
                    }
                }
            }
        },
        "components": {"schemas": {}},
    }
    assert find_untyped_response_fields(openapi) == []
