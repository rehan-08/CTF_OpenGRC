from django.urls import path

from audit import views

app_name = "audit"

urlpatterns = [
    path("objectives/", views.objective_list, name="objective_list"),
    path("objectives/new/", views.objective_create, name="objective_create"),
    path("objectives/<uuid:pk>/", views.objective_detail, name="objective_detail"),
    path("risks/", views.risk_list, name="risk_list"),
    path("risks/new/", views.risk_create, name="risk_create"),
    path("risks/<uuid:pk>/", views.risk_detail, name="risk_detail"),
    path("tests/", views.control_test_list, name="control_test_list"),
    path("tests/new/", views.control_test_create, name="control_test_create"),
    path("tests/<uuid:pk>/", views.control_test_detail, name="control_test_detail"),
    path("samples/", views.sample_list, name="sample_list"),
    path("samples/new/", views.sample_create, name="sample_create"),
    path("samples/<uuid:pk>/", views.sample_detail, name="sample_detail"),
    path("issues/", views.issue_list, name="issue_list"),
    path("issues/new/", views.issue_create, name="issue_create"),
    path("issues/<uuid:pk>/", views.issue_detail, name="issue_detail"),
    path("actions/", views.action_list, name="action_list"),
    path("actions/new/", views.action_create, name="action_create"),
    path("actions/<uuid:pk>/", views.action_detail, name="action_detail"),
    path("project-types/", views.project_type_list, name="project_type_list"),
    path("project-types/new/", views.project_type_create, name="project_type_create"),
    path("project-types/<uuid:pk>/edit/", views.project_type_edit, name="project_type_edit"),
    path("report.csv", views.audit_report, name="report"),
]
