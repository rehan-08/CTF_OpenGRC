from django.urls import path

from planning import views

app_name = "planning"

urlpatterns = [
    path("projects/<uuid:project_pk>/matrix/", views.matrix, name="matrix"),
    path("projects/<uuid:project_pk>/risks/<uuid:risk_pk>/score/", views.score_risk, name="score_risk"),
    path("projects/<uuid:project_pk>/risks/<uuid:risk_pk>/link/", views.link, name="link"),
    path("projects/<uuid:project_pk>/mitigations/<uuid:mitigation_pk>/unlink/", views.unlink, name="unlink"),
]
