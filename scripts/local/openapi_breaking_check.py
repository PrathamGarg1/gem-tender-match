#!/usr/bin/env python3
"""Detect breaking OpenAPI changes between a base document and the current one.

Breaking: removed paths or operations, removed response properties, removed
schemas, newly required request properties, removed enum values, or a changed
property type.

Usage: openapi_breaking_check.py <base.json> <current.json>
"""

from __future__ import annotations

import json
import sys
from typing import Any


def _schemas(doc: dict[str, Any]) -> dict[str, Any]:
    return dict(doc.get("components", {}).get("schemas", {}))


def _type_of(prop: dict[str, Any]) -> str:
    if "$ref" in prop:
        return str(prop["$ref"])
    if "anyOf" in prop:
        return "|".join(sorted(_type_of(p) for p in prop["anyOf"]))
    if prop.get("type") == "array":
        return "array<" + _type_of(prop.get("items", {})) + ">"
    return str(prop.get("type", "any"))


def compare(base: dict[str, Any], current: dict[str, Any]) -> list[str]:
    problems: list[str] = []
    for path, ops in base.get("paths", {}).items():
        if path not in current.get("paths", {}):
            problems.append(f"removed path {path}")
            continue
        for method in ops:
            if method not in current["paths"][path]:
                problems.append(f"removed operation {method.upper()} {path}")
    base_s, cur_s = _schemas(base), _schemas(current)
    for name, schema in base_s.items():
        if name not in cur_s:
            problems.append(f"removed schema {name}")
            continue
        new = cur_s[name]
        if "enum" in schema:
            removed = set(schema["enum"]) - set(new.get("enum", []))
            if removed:
                problems.append(f"{name}: removed enum values {sorted(removed)}")
        base_props = schema.get("properties", {})
        new_props = new.get("properties", {})
        for prop, definition in base_props.items():
            if prop not in new_props:
                problems.append(f"{name}: removed property {prop}")
            elif _type_of(definition) != _type_of(new_props[prop]):
                problems.append(f"{name}.{prop}: type changed")
        newly_required = set(new.get("required", [])) - set(schema.get("required", []))
        for prop in sorted(newly_required):
            if prop not in base_props:
                problems.append(f"{name}: new required property {prop}")
    return problems


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__)
        return 2
    with open(argv[0]) as a, open(argv[1]) as b:
        problems = compare(json.load(a), json.load(b))
    for problem in problems:
        print(f"BREAKING: {problem}")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
