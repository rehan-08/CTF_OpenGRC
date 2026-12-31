"""Forms for the audit pages (KAN-59). Every related-record choice is limited to
the signed-in user's organization. Each form carries expected_version, so an
edit can be checked against the record version."""
import uuid

from django import forms
from django.core.exceptions import ValidationError

from audit.models import Action, ControlTest, Issue, Objective, Risk, Sample
from core.custom_fields import collect_values, form_fields, validate_definitions
from core.models import Control, Evidence, Project, ProjectType, User


class OrgScopedForm(forms.ModelForm):
    expected_version = forms.CharField(widget=forms.HiddenInput, required=False)

    def __init__(self, *args, organization, **kwargs):
        super().__init__(*args, **kwargs)
        self.organization = organization
        scopes = {
            "project": Project.objects.for_org(organization),
            "objective": Objective.objects.for_org(organization),
            "control": Control.objects.for_org(organization),
            "controls": Control.objects.for_org(organization),
            "control_test": ControlTest.objects.for_org(organization),
            "evidence": Evidence.objects.for_org(organization).filter(status=Evidence.Status.CLEAN),
            "issue": Issue.objects.for_org(organization),
            "owner": User.objects.filter(organization=organization, is_active=True),
        }
        for name, queryset in scopes.items():
            if name in self.fields:
                self.fields[name].queryset = queryset


class CustomFieldMixin:
    """Adds the project type's custom fields to a form and keeps the answers."""

    entity = None

    def __init__(self, *args, organization, project_id=None, **kwargs):
        super().__init__(*args, organization=organization, **kwargs)
        self.custom_values = {}
        self._project_type = None
        project = self._project_for(project_id)
        if project is None:
            return
        self._project_type = project.project_type
        for name, field in form_fields(self._project_type, self.entity).items():
            self.fields[name] = field
        if not self.is_bound:
            for key, value in (self.instance.custom_values or {}).items():
                self.initial[f"cf_{key}"] = value

    def _project_for(self, pk):
        try:
            pk = uuid.UUID(str(pk))
        except (TypeError, ValueError):
            return None
        return (Project.objects.for_org(self.organization)
                .select_related("project_type").filter(pk=pk).first())

    def clean(self):
        cleaned = super().clean()
        if self._project_type is not None:
            self.custom_values = collect_values(cleaned, self._project_type, self.entity)
        return cleaned

    def save(self, commit=True):
        obj = super().save(commit=False)
        obj.custom_values = self.custom_values
        if commit:
            obj.save()
            self.save_m2m()
        return obj


class ObjectiveForm(CustomFieldMixin, OrgScopedForm):
    entity = "objective"

    class Meta:
        model = Objective
        fields = ["project", "code", "title", "description"]


class RiskForm(CustomFieldMixin, OrgScopedForm):
    entity = "risk"

    class Meta:
        model = Risk
        fields = ["project", "objective", "code", "title", "description",
                  "likelihood", "impact", "owner", "controls"]


class IssueForm(CustomFieldMixin, OrgScopedForm):
    entity = "issue"

    class Meta:
        model = Issue
        fields = ["project", "control", "title", "description", "condition", "criteria",
                  "cause", "effect", "recommendation", "date_found", "severity",
                  "owner", "due_date"]


class ControlTestForm(OrgScopedForm):
    class Meta:
        model = ControlTest
        fields = ["control", "round", "performed_on", "result", "notes"]


class SampleForm(OrgScopedForm):
    class Meta:
        model = Sample
        fields = ["control_test", "evidence", "sample_ref", "result", "notes"]


class ActionForm(OrgScopedForm):
    # Not a model field: needed when a published issue's action due date changes.
    reason = forms.CharField(required=False, max_length=500)

    class Meta:
        model = Action
        fields = ["issue", "owner", "title", "due_date"]


class ProjectTypeForm(forms.ModelForm):
    expected_version = forms.CharField(widget=forms.HiddenInput, required=False)

    class Meta:
        model = ProjectType
        fields = ["name", "code", "control_label", "rating_scale", "testing_rounds",
                  "labels", "custom_fields"]

    def clean_labels(self):
        labels = self.cleaned_data.get("labels") or {}
        if not isinstance(labels, dict):
            raise ValidationError('Labels must be an object, for example {"risk": "Hazard"}.')
        unknown = sorted(set(labels) - set(ProjectType.DEFAULT_LABELS))
        if unknown:
            raise ValidationError(f"Unknown record type: {', '.join(unknown)}.")
        cleaned = {}
        for key, value in labels.items():
            if not isinstance(value, str) or not value.strip() or len(value) > 60:
                raise ValidationError(f"The label for {key} must be 1 to 60 characters.")
            cleaned[key] = value.strip()
        return cleaned

    def clean_custom_fields(self):
        return validate_definitions(self.cleaned_data.get("custom_fields") or [])
