from django.urls import path

from evidence import downloads, views

app_name = "evidence"

urlpatterns = [
    path("controls/<uuid:pk>/evidence/upload/", views.evidence_upload, name="upload"),
    path("evidence/<uuid:pk>/file/", downloads.evidence_file, name="file"),
]
