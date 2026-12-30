"""Custom fields defined on each project type (KAN-59).

A project type stores a list of definitions. A record answers them in
custom_values, keyed by the definition key. Every check runs on the server.
"""
import datetime
import decimal
import re

from django import forms
from django.core.exceptions import ValidationError

ENTITIES = ("objective", "risk", "control_test", "sample", "issue", "action")
FIELD_TYPES = ("text", "number", "date", "choice", "yes_no")
MAX_DEFINITIONS = 20
_KEY = re.compile(r"^[a-z][a-z0-9_]{1,39}$")


def validate_definitions(definitions):
    if not isinstance(definitions, list):
        raise ValidationError("Custom fields must be a list.")
    if len(definitions) > MAX_DEFINITIONS:
        raise ValidationError(f"At most {MAX_DEFINITIONS} custom fields are allowed.")
    seen = set()
    for item in definitions:
        if not isinstance(item, dict):
            raise ValidationError("Each custom field must be an object.")
        key = item.get("key")
        if not isinstance(key, str) or not _KEY.match(key):
            raise ValidationError(
                f"Field key {key!r}: use 2 to 40 lower case letters, digits or underscores, "
                "starting with a letter."
            )
        if key in seen:
            raise ValidationError(f"Field key {key!r} is used twice.")
        seen.add(key)
        label = item.get("label")
        if not isinstance(label, str) or not label.strip() or len(label) > 100:
            raise ValidationError(f"Field {key!r} needs a label of 1 to 100 characters.")
        kind = item.get("type")
        if kind not in FIELD_TYPES:
            raise ValidationError(f"Field {key!r}: type must be one of {', '.join(FIELD_TYPES)}.")
        applies = item.get("applies_to")
        if not isinstance(applies, list) or not applies or not all(a in ENTITIES for a in applies):
            raise ValidationError(
                f"Field {key!r}: applies_to must list one or more of {', '.join(ENTITIES)}."
            )
        if kind == "choice":
            choices = item.get("choices")
            if (not isinstance(choices, list) or not 1 <= len(choices) <= 50
                    or not all(isinstance(c, str) and c.strip() for c in choices)):
                raise ValidationError(f"Field {key!r}: a choice field needs 1 to 50 text choices.")
        if not isinstance(item.get("required", False), bool):
            raise ValidationError(f"Field {key!r}: required must be true or false.")
    return definitions


def definitions_for(project_type, entity):
    return [d for d in (project_type.custom_fields or []) if entity in d.get("applies_to", [])]


def form_fields(project_type, entity):
    fields = {}
    for d in definitions_for(project_type, entity):
        name, label, kind = f"cf_{d['key']}", d["label"], d["type"]
        required = bool(d.get("required", False))
        if kind == "text":
            field = forms.CharField(label=label, max_length=500, required=required)
        elif kind == "number":
            field = forms.DecimalField(label=label, required=required, max_digits=18, decimal_places=4)
        elif kind == "date":
            field = forms.DateField(label=label, required=required)
        elif kind == "choice":
            options = [("", "---------")] + [(c, c) for c in d["choices"]]
            field = forms.ChoiceField(label=label, choices=options, required=required)
        else:
            field = forms.BooleanField(label=label, required=False)
        fields[name] = field
    return fields


def collect_values(cleaned_data, project_type, entity):
    values = {}
    for d in definitions_for(project_type, entity):
        raw = cleaned_data.get(f"cf_{d['key']}")
        if raw in (None, ""):
            if d["type"] == "yes_no":
                values[d["key"]] = False
            continue
        if isinstance(raw, decimal.Decimal):
            values[d["key"]] = str(raw)
        elif isinstance(raw, datetime.date):
            values[d["key"]] = raw.isoformat()
        else:
            values[d["key"]] = raw
    return values
