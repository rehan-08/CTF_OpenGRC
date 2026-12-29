from django import forms

from audit.models import ControlTest, Issue, Objective, Risk
from core.models import Control, Project, User


class OrgScopedForm(forms.ModelForm):
    """Limits every related-record choice to the current organization."""

    def __init__(self, *args, organization, **kwargs):
        super().__init__(*args, **kwargs)
        self.organization = organization
        if "project" in self.fields:
            self.fields["project"].queryset = Project.objects.for_org(organization)
        if "objective" in self.fields:
            self.fields["objective"].queryset = Objective.objects.for_org(organization)
        if "control" in self.fields:
            self.fields["control"].queryset = Control.objects.for_org(organization)
        if "controls" in self.fields:
            self.fields["controls"].queryset = Control.objects.for_org(organization)
        if "owner" in self.fields:
            self.fields["owner"].queryset = User.objects.filter(
                organization=organization, is_active=True
            )


class RiskForm(OrgScopedForm):
    class Meta:
        model = Risk
        fields = ["project", "objective", "code", "title", "description",
                  "likelihood", "impact", "owner", "controls"]


class ControlTestForm(OrgScopedForm):
    class Meta:
        model = ControlTest
        fields = ["control", "round", "performed_on", "result", "notes"]


class IssueForm(OrgScopedForm):
    class Meta:
        model = Issue
        fields = ["project", "control", "title", "description", "severity",
                  "status", "owner", "due_date"]
