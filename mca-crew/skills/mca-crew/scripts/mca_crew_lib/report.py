"""The structured report the worker must end with, and a dependency-free validator for it."""

from __future__ import annotations


# Passed with --json-schema, so mca's final answer arrives as structured_output.
REPORT_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "status": {"type": "string", "enum": ["complete", "partial", "blocked"]},
        "summary": {"type": "string"},
        "findings": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "severity": {"type": "string", "enum": ["high", "medium", "low", "info"]},
                    "title": {"type": "string"},
                    "file": {"type": "string"},
                    "line": {"type": "integer"},
                    "detail": {"type": "string"},
                },
                "required": ["severity", "title", "detail"],
            },
        },
        "changed_files": {"type": "array", "items": {"type": "string"}},
        "checks": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "command": {"type": "string"},
                    "status": {"type": "string", "enum": ["passed", "failed", "not_run", "denied"]},
                    "notes": {"type": "string"},
                },
                "required": ["command", "status"],
            },
        },
        "open_issues": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["status", "summary", "findings", "changed_files", "checks", "open_issues"],
}


def validate_report(value, schema=REPORT_SCHEMA, path="report"):
    """Validate the JSON Schema subset used by REPORT_SCHEMA, without dependencies."""
    kind = schema["type"]
    valid = {"object": isinstance(value, dict), "array": isinstance(value, list),
             "string": isinstance(value, str), "integer": type(value) is int}[kind]
    if not valid:
        return f"{path} must be {kind}"
    if "enum" in schema and value not in schema["enum"]:
        return f"{path} has an invalid value"
    if kind == "object":
        properties = schema["properties"]
        if set(schema.get("required", [])) - set(value):
            return f"{path} is missing required fields"
        if schema.get("additionalProperties") is False and set(value) - set(properties):
            return f"{path} contains unexpected fields"
        for key, item in value.items():
            error = validate_report(item, properties[key], f"{path}.{key}")
            if error:
                return error
    elif kind == "array":
        for index, item in enumerate(value):
            error = validate_report(item, schema["items"], f"{path}[{index}]")
            if error:
                return error
    return None
