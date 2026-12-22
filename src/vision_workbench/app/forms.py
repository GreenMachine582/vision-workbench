"""Turn a pipeline's `config_model` into form fields, and a posted form back into its values.

It reads the JSON schema alone. A setting it has no control for is edited as JSON.
"""

import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, ValidationError

type Control = Literal["switch", "select", "number", "text", "json"]


@dataclass(frozen=True)
class Field:
    name: str
    label: str
    control: Control
    value: Any
    help: str | None = None
    options: tuple[str, ...] = ()
    minimum: float | None = None
    maximum: float | None = None
    step: str | None = None


def fields(model: type[BaseModel], values: Mapping[str, Any] | None = None) -> list[Field]:
    """One field for each setting, showing `values` where given and the default elsewhere."""
    schema = model.model_json_schema()
    definitions = schema.get("$defs", {})
    found = []
    for name, spec in schema.get("properties", {}).items():
        if "$ref" in spec:
            spec = {**definitions[spec["$ref"].rsplit("/", 1)[-1]], **spec}
        control = _control(spec)
        value = (values or {}).get(name, spec.get("default"))
        if control == "json" and not isinstance(value, str):
            value = json.dumps(value)
        found.append(
            Field(
                name=name,
                label=spec.get("title") or name.replace("_", " ").capitalize(),
                control=control,
                value=value,
                help=spec.get("description"),
                options=tuple(str(option) for option in spec.get("enum", ())),
                minimum=spec.get("minimum", spec.get("exclusiveMinimum")),
                maximum=spec.get("maximum", spec.get("exclusiveMaximum")),
                step={"integer": "1", "number": "any"}.get(spec.get("type", "")),
            )
        )
    return found


def read(model: type[BaseModel], form: Mapping[str, str]) -> tuple[dict[str, Any], dict[str, str]]:
    """The posted values, and an error message for each one the model refuses.

    With no errors the values are the model's own. An error about the settings together is under
    the name "".
    """
    values: dict[str, Any] = {}
    errors: dict[str, str] = {}
    for field in fields(model):
        if field.control == "switch":
            values[field.name] = field.name in form  # an unticked box isn't posted
            continue
        text = form.get(field.name, "")
        values[field.name] = text
        if field.control == "json":
            try:
                values[field.name] = json.loads(text)
            except json.JSONDecodeError as error:
                errors[field.name] = f"Not JSON: {error.msg}"
    if not errors:
        try:
            values = model.model_validate(values).model_dump(mode="json")
        except ValidationError as error:
            for problem in error.errors():
                name = str(problem["loc"][0]) if problem["loc"] else ""
                errors.setdefault(name, problem["msg"])
    return values, errors


def _control(spec: Mapping[str, Any]) -> Control:
    if "enum" in spec:
        return "select"
    match spec.get("type"):
        case "boolean":
            return "switch"
        case "integer" | "number":
            return "number"
        case "string":
            return "text"
        case _:
            return "json"
