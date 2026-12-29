from django.urls import path

from evidence import views

app_name = "evidence"

urlpatterns = [
    path("controls/<uuid:pk>/evidence/upload/", views.evidence_upload, name="upload"),
]
