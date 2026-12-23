"""Export canonical JSON Schema and matching TypeScript types from BuildingModel."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from archmind.intake.schemas import ChatResponse, ChatSessionState, SummaryUpdateRequest
from archmind.models.building import BuildingModel

REPO_ROOT = Path(__file__).resolve().parents[4]
SCHEMA_PATH = REPO_ROOT / "schemas" / "building_model.schema.json"
TS_PATH = REPO_ROOT / "frontend" / "src" / "types" / "building.ts"
INTAKE_TS_PATH = REPO_ROOT / "frontend" / "src" / "types" / "intake.ts"


def build_json_schema() -> dict[str, Any]:
    """Return the canonical JSON Schema dictionary for BuildingModel."""
    schema = BuildingModel.model_json_schema()
    schema["$schema"] = "https://json-schema.org/draft/2020-12/schema"
    schema["$id"] = "https://archmind.local/schemas/building_model.schema.json"
    return schema


def render_json_schema(schema: dict[str, Any]) -> str:
    """Serialize JSON Schema deterministically."""
    return json.dumps(schema, indent=2, sort_keys=False) + "\n"


def _ts_type(node: dict[str, Any]) -> str:
    if "$ref" in node:
        return node["$ref"].rsplit("/", 1)[-1]
    if "const" in node:
        return json.dumps(node["const"])
    if "enum" in node:
        return " | ".join(json.dumps(v) for v in node["enum"])
    if "anyOf" in node:
        parts = [_ts_type(sub) for sub in node["anyOf"]]
        deduped = list(dict.fromkeys(parts))
        return " | ".join(deduped)
    if "oneOf" in node:
        parts = [_ts_type(sub) for sub in node["oneOf"]]
        deduped = list(dict.fromkeys(parts))
        return " | ".join(deduped)

    schema_type = node.get("type")
    if schema_type == "string":
        return "string"
    if schema_type in ("integer", "number"):
        return "number"
    if schema_type == "boolean":
        return "boolean"
    if schema_type == "null":
        return "null"
    if schema_type == "array":
        items = node.get("items")
        if isinstance(items, dict):
            item_ts = _ts_type(items)
            if " | " in item_ts:
                return f"Array<{item_ts}>"
            return f"{item_ts}[]"
        return "unknown[]"
    if schema_type == "object":
        addl = node.get("additionalProperties")
        if isinstance(addl, dict):
            val_ts = _ts_type(addl)
            return f"Partial<Record<string, {val_ts}>>"
        return "Record<string, unknown>"
    return "unknown"


def _doc_comment(text: str | None, indent: str = "") -> list[str]:
    if not text:
        return []
    cleaned = " ".join(text.strip().split())
    return [f"{indent}/** {cleaned} */"]


def _emit_def(name: str, defn: dict[str, Any]) -> list[str]:
    lines: list[str] = []
    lines.extend(_doc_comment(defn.get("description")))

    if "enum" in defn:
        union = " | ".join(json.dumps(v) for v in defn["enum"])
        lines.append(f"export type {name} = {union};")
        return lines

    if defn.get("type") == "object" or "properties" in defn:
        lines.append(f"export interface {name} {{")
        required = set(defn.get("required", []))
        props: dict[str, dict[str, Any]] = defn.get("properties", {})
        for prop_name, prop_schema in props.items():
            lines.extend(_doc_comment(prop_schema.get("description"), indent="  "))
            ts_prop_type = _ts_type(prop_schema)
            optional = "?" if prop_name not in required else ""
            lines.append(f"  {prop_name}{optional}: {ts_prop_type};")
        lines.append("}")
        return lines

    lines.append(f"export type {name} = {_ts_type(defn)};")
    return lines


def render_typescript_types(schema: dict[str, Any]) -> str:
    """Generate clean, strict TypeScript types matching BuildingModel JSON Schema."""
    header = [
        "/*",
        " * AUTO-GENERATED from backend/src/archmind/models/ (BuildingModel JSON Schema).",
        " * Do not edit manually. Regenerate with:",
        " *   .venv/bin/python -m archmind.models.export_schema",
        " *",
        " * Units: all lengths, thicknesses, heights, offsets, and 2D coordinates are",
        " * integer millimetres (mm) in the plot-local frame (+X east, +Y north).",
        " */",
        "",
    ]

    blocks: list[str] = []
    defs: dict[str, dict[str, Any]] = schema.get("$defs", {})

    # Emit enums/aliases first, then interfaces, deterministically sorted by name.
    enum_names = sorted(k for k, v in defs.items() if "enum" in v)
    obj_names = sorted(k for k, v in defs.items() if k not in enum_names)

    for name in enum_names:
        blocks.append("\n".join(_emit_def(name, defs[name])))
    for name in obj_names:
        blocks.append("\n".join(_emit_def(name, defs[name])))

    root_schema = {k: v for k, v in schema.items() if k not in ("$defs", "$schema", "$id")}
    blocks.append("\n".join(_emit_def(schema.get("title", "BuildingModel"), root_schema)))

    return "\n".join(header) + "\n\n".join(blocks) + "\n"


def render_intake_typescript_types() -> str:
    """Generate TypeScript types for intake chat endpoints reusing building.ts enums/models."""
    building_schema = build_json_schema()
    building_defs = set(building_schema.get("$defs", {}).keys())

    # Combine schemas from ChatResponse and SummaryUpdateRequest into one unified $defs map.
    defs: dict[str, dict[str, Any]] = {}
    roots: list[tuple[str, dict[str, Any]]] = []
    for cls in (ChatResponse, SummaryUpdateRequest):
        s = cls.model_json_schema()
        defs.update(s.get("$defs", {}))
        roots.append((cls.__name__, {k: v for k, v in s.items() if k != "$defs"}))

    shared_imports = sorted(name for name in defs if name in building_defs)
    local_defs = {k: v for k, v in defs.items() if k not in building_defs}

    header = [
        "/*",
        " * AUTO-GENERATED from backend/src/archmind/intake/schemas.py.",
        " * Do not edit manually. Regenerate with:",
        " *   .venv/bin/python -m archmind.models.export_schema",
        " */",
        f'import type {{ {", ".join(shared_imports)} }} from "./building";',
        "",
    ]

    blocks: list[str] = []
    enum_names = sorted(k for k, v in local_defs.items() if "enum" in v)
    obj_names = sorted(k for k, v in local_defs.items() if k not in enum_names)
    for name in enum_names:
        blocks.append("\n".join(_emit_def(name, local_defs[name])))
    for name in obj_names:
        blocks.append("\n".join(_emit_def(name, local_defs[name])))
    for name, root_schema in roots:
        blocks.append("\n".join(_emit_def(name, root_schema)))

    return "\n".join(header) + "\n\n".join(blocks) + "\n"


def export_all(
    schema_path: Path = SCHEMA_PATH,
    ts_path: Path = TS_PATH,
    intake_ts_path: Path = INTAKE_TS_PATH,
) -> None:
    """Write JSON Schema and matching TypeScript definitions to disk."""
    schema = build_json_schema()
    schema_path.parent.mkdir(parents=True, exist_ok=True)
    ts_path.parent.mkdir(parents=True, exist_ok=True)
    intake_ts_path.parent.mkdir(parents=True, exist_ok=True)
    schema_path.write_text(render_json_schema(schema), encoding="utf-8")
    ts_path.write_text(render_typescript_types(schema), encoding="utf-8")
    intake_ts_path.write_text(render_intake_typescript_types(), encoding="utf-8")


def main() -> None:
    export_all()
    print(f"Wrote {SCHEMA_PATH}")
    print(f"Wrote {TS_PATH}")
    print(f"Wrote {INTAKE_TS_PATH}")


if __name__ == "__main__":
    main()
