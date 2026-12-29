from django import forms


class EvidenceUploadForm(forms.Form):
    file = forms.FileField(
        label="Evidence file (PDF, TXT, EML, CSV, XLSX, PNG or JPG, up to 10 MB)"
    )
