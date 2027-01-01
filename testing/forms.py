from django import forms

from core.models import User
from testing.models import TestPlan


class PlanForm(forms.Form):
    frequency = forms.ChoiceField(choices=[("", "---------")] + list(TestPlan.Frequency.choices))
    sample_size = forms.IntegerField(
        required=False, min_value=1,
        help_text="Leave empty for the default for this frequency.",
    )
    reason = forms.CharField(
        required=False, widget=forms.Textarea,
        help_text="Required if the sample size is not the default.",
    )


class IssueFromTestForm(forms.Form):
    title = forms.CharField(max_length=200)
    severity = forms.CharField(max_length=50)
    description = forms.CharField(required=False, widget=forms.Textarea)
    owner = forms.ModelChoiceField(queryset=User.objects.none(), required=False)
    due_date = forms.DateField(required=False)

    def __init__(self, *args, organization, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["owner"].queryset = User.objects.filter(organization=organization, is_active=True)
