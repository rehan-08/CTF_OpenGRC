"""Reply schemas for the AI features (KAN-70).

Each prompt version has exactly one schema: SCHEMAS maps a prompt version id
(see ai.prompting) to the Pydantic model its reply must match. Changing a
schema means releasing a new prompt version, so one id always means one prompt
and one schema. Groq gets a strict JSON schema built from the model, and the
reply is validated again here with the full Pydantic rules.
"""
from __future__ import annotations

import copy
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

Line = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TestStepDraft(StrictModel):
    """test_step_drafter/v1: test attributes, evidence to request, population."""

    __test__ = False  # not a unittest class, despite the name

    attributes: list[
        Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    ] = Field(min_length=2, max_length=6)
    evidence_to_request: list[Line] = Field(min_length=1, max_length=10)
    population: Line

    @field_validator("attributes")
    @classmethod
    def no_repeats(cls, attributes):
        seen = set()
        for attribute in attributes:
            key = attribute.casefold()
            if key in seen:
                raise ValueError(f"repeated attribute: {attribute!r}")
            seen.add(key)
        return attributes


SCHEMAS: dict[str, type[StrictModel]] = {
    "test_step_drafter/v1": TestStepDraft,
}


def schema_for(version_id: str) -> type[StrictModel]:
    try:
        return SCHEMAS[version_id]
    except KeyError:
        raise LookupError(f"No reply schema registered for prompt {version_id!r}") from None


# Keywords Groq's strict mode is not documented to accept. They are removed from
# what Groq sees; Pydantic still enforces every one of them on the reply.
_DROP = {
    "title", "default", "examples",
    "minLength", "maxLength", "minItems", "maxItems", "uniqueItems",
    "minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum", "multipleOf",
    "pattern", "format",
}


def groq_json_schema(model: type[BaseModel]) -> dict:
    """The model's JSON schema in the shape Groq strict mode requires:
    every object lists all its properties as required and sets
    additionalProperties to false."""
    schema = copy.deepcopy(model.model_json_schema())

    def clean(node):
        if isinstance(node, dict):
            for key in list(node):
                if key in _DROP:
                    del node[key]
            if node.get("type") == "object" or "properties" in node:
                node["additionalProperties"] = False
                node["required"] = list(node.get("properties", {}))
            for value in node.values():
                clean(value)
        elif isinstance(node, list):
            for item in node:
                clean(item)

    for definition in schema.get("$defs", {}).values():
        clean(definition)
    clean(schema)
    return schema
