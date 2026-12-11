"""Validation shared by HTTP and in-process callers."""

import re
from datetime import datetime, timedelta, timezone

from .catalog import ROOT, ROUTES, SALE_STATES, read_json

SCHEMAS = {name: read_json(ROOT / "schemas" / f"{name}.json")
           for name in ("request", "response", "error")}
KST = timezone(timedelta(hours=9), name="KST")
TIMESTAMP = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|[+-]\d\d:\d\d)")
JSON_TYPES = {
    "object": dict, "array": list, "string": str, "integer": int,
    "boolean": bool, "null": type(None),
}


class InputError(ValueError):
    def __init__(self, path, message):
        super().__init__(message)
        self.path = path


def timestamp(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def validate(value, schema, path="$", root=None):
    """Validate the limited JSON Schema keywords used by the bundled contracts."""
    root = schema if root is None else root
    if "$ref" in schema:
        return validate(value, root["$defs"][schema["$ref"].split("/")[-1]], path, root)
    if "type" in schema:
        names = schema["type"]
        names = [names] if isinstance(names, str) else names
        if not any(type(value) is JSON_TYPES[name] for name in names):
            raise InputError(path, f"expected {' or '.join(names)}")
    if "enum" in schema and value not in schema["enum"]:
        raise InputError(path, "value is outside the supported enum")
    if isinstance(value, dict):
        props = schema.get("properties", {})
        required = set(schema.get("required", [])) - value.keys()
        if required:
            raise InputError(path, f"missing field {min(required)}")
        for key, child in value.items():
            if key in props:
                validate(child, props[key], f"{path}.{key}", root)
            elif schema.get("additionalProperties") is False:
                raise InputError(f"{path}.{key}", "unexpected field")
            elif isinstance(schema.get("additionalProperties"), dict):
                validate(child, schema["additionalProperties"], f"{path}.{key}", root)
        if len(value) > schema.get("maxProperties", len(value)):
            raise InputError(path, "too many fields")
    if isinstance(value, list):
        if not schema.get("minItems", 0) <= len(value) <= schema.get("maxItems", len(value)):
            raise InputError(path, "array length is outside the permitted range")
        if schema.get("uniqueItems") and any(element in value[:i] for i, element in enumerate(value)):
            raise InputError(path, "duplicate array values")
        if "items" in schema:
            for i, child in enumerate(value):
                validate(child, schema["items"], f"{path}[{i}]", root)
    if isinstance(value, str):
        if not schema.get("minLength", 0) <= len(value) <= schema.get("maxLength", len(value)):
            raise InputError(path, "string length is outside the permitted range")
        if schema.get("pattern") and not re.search(schema["pattern"], value):
            raise InputError(path, "string does not match the permitted pattern")
        if schema.get("format") == "date-time":
            try:
                if not TIMESTAMP.fullmatch(value):
                    raise ValueError
                timestamp(value).astimezone(timezone.utc).astimezone(KST)
            except (ValueError, OverflowError):
                raise InputError(path, "expected ISO 8601 timestamp with timezone") from None
    if type(value) is int and not schema.get("minimum", value) <= value <= schema.get("maximum", value):
        raise InputError(path, "integer is outside the permitted range")


def validate_request(payload):
    validate(payload, SCHEMAS["request"])
    if payload.get("requested_at") and timestamp(payload["requested_at"]) > timestamp(payload["evaluated_at"]):
        raise InputError("$.requested_at", "request time must be at or before evaluated_at")
    rules = (payload.get("counterparty") or {}).get("rules") or []
    seen = set()
    for index, rule in enumerate(rules):
        path = f"$.counterparty.rules[{index}]"
        if rule["id"] in seen:
            raise InputError(f"{path}.id", "duplicate rule ID")
        seen.add(rule["id"])
        kind, value = rule["kind"], rule.get("value")
        if kind == "max_wish_gap" and (type(value) is not int or value < 0):
            raise InputError(f"{path}.value", "expected a non-negative integer")
        if kind == "received_sale_status" and value not in SALE_STATES:
            raise InputError(f"{path}.value", "expected a supported sale state")
        if kind == "received_acquisition_route" and value not in ROUTES:
            raise InputError(f"{path}.value", "expected a supported acquisition route")
        if kind == "forbid_received_item" and (not isinstance(value, str) or not value.strip()):
            raise InputError(f"{path}.value", "expected an item ID")
        if kind in ("same_quantity", "same_rarity", "wishlist_only", "unparsed") and value is not None:
            raise InputError(f"{path}.value", "this rule takes no value")
