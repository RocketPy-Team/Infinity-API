#!/usr/bin/env python3
"""OpenAPI response-typing quality gate (Phase 1 item 4).

Exports the API's OpenAPI schema and fails if any **response** field is
untyped — i.e. serializes to the empty JSON Schema ``{}`` (what a pydantic
``Any`` field produces) at a property, array-item, or additional-property
position inside a typed response model.

Opaque, non-model responses (file downloads that declare an empty
``application/json`` body, ``application/octet-stream`` blobs) are ignored:
they are not typed models, so they have no "field" to type. The point of the
gate is that the generated TypeScript client is *genuinely typed* — no ``any``.

Usage:
    python scripts/check_openapi_types.py
Exit code 0 = clean, 1 = violations found.
"""

from __future__ import annotations

import sys

# Keys that make a (sub)schema "typed". A schema carrying none of these is the
# empty schema == Any.
_TYPE_KEYS = frozenset(
    {"type", "$ref", "anyOf", "oneOf", "allOf", "enum", "const", "not"}
)


def _is_any(schema) -> bool:
    if schema is True:  # boolean schema `true` matches anything
        return True
    if not isinstance(schema, dict):
        return False
    return not (_TYPE_KEYS & schema.keys())


def _ref_name(schema: dict) -> str | None:
    ref = schema.get("$ref")
    if isinstance(ref, str) and ref.startswith("#/components/schemas/"):
        return ref.rsplit("/", 1)[-1]
    return None


def _walk(schema, crumb, components, visited_components, violations):
    """Recurse a schema, recording untyped positions in ``violations``."""
    if not isinstance(schema, dict):
        return

    name = _ref_name(schema)
    if name is not None:
        if name in visited_components:
            return
        visited_components.add(name)
        _walk(
            components.get(name, {}),
            name,
            components,
            visited_components,
            violations,
        )
        return

    for combinator in ("anyOf", "oneOf", "allOf"):
        for i, sub in enumerate(schema.get(combinator, [])):
            _check(
                sub,
                f"{crumb}/{combinator}[{i}]",
                components,
                visited_components,
                violations,
            )

    for prop, sub in schema.get("properties", {}).items():
        _check(
            sub, f"{crumb}.{prop}", components, visited_components, violations
        )

    items = schema.get("items")
    if items is not None:
        _check(items, f"{crumb}[]", components, visited_components, violations)

    add = schema.get("additionalProperties")
    if add is not None and add is not False:
        _check(add, f"{crumb}{{}}", components, visited_components, violations)


def _check(schema, crumb, components, visited_components, violations):
    if _is_any(schema):
        violations.append(crumb)
        return
    _walk(schema, crumb, components, visited_components, violations)


def find_untyped_response_fields(openapi: dict) -> list[str]:
    """Return breadcrumbs of untyped fields inside typed response bodies."""
    components = openapi.get("components", {}).get("schemas", {})
    visited_components: set[str] = set()
    violations: list[str] = []

    for path, item in openapi.get("paths", {}).items():
        for method, op in item.items():
            if method.lower() not in {"get", "post", "put", "delete", "patch"}:
                continue
            responses = op.get("responses", {})
            for code, resp in responses.items():
                if not str(code).startswith("2"):
                    continue
                schema = (
                    resp.get("content", {})
                    .get("application/json", {})
                    .get("schema")
                )
                if not schema:
                    continue
                # A wholly-empty top-level body is an opaque download, not a
                # typed model — skip it (nothing to type).
                if _is_any(schema):
                    continue
                crumb = f"{method.upper()} {path} ({code})"
                _walk(
                    schema, crumb, components, visited_components, violations
                )
    return violations


def _build_openapi() -> dict:
    from src.api import rest_app

    return rest_app.openapi()


def main() -> int:
    violations = find_untyped_response_fields(_build_openapi())
    if violations:
        print("OpenAPI typing gate FAILED — untyped (Any) response fields:")
        for v in sorted(set(violations)):
            print(f"  - {v}")
        print(f"\n{len(set(violations))} untyped field(s).")
        return 1
    print("OpenAPI typing gate PASSED — no untyped (Any) response fields.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
