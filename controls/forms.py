from django import forms

from core.models import Control, Project, User


class ControlForm(forms.ModelForm):
    """On create, the project is chosen. On edit, the project cannot change."""

    expected_version = forms.CharField(widget=forms.HiddenInput, required=False)

    class Meta:
        model = Control
        fields = ["project", "code", "title", "owner"]

    def __init__(self, *args, organization, editing=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["project"].queryset = Project.objects.for_org(organization)
        self.fields["owner"].queryset = User.objects.filter(organization=organization, is_active=True)
        self.fields["owner"].required = False
        if editing:
            del self.fields["project"]
