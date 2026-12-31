from django.urls import path

from audit import views

app_name = "audit"

urlpatterns = [
    path("objectives/", views.objective_list, name="objective_list"),
    path("objectives/new/", views.objective_create, name="objective_create"),
    path("objectives/<uuid:pk>/", views.objective_detail, name="objective_detail"),
    path("objectives/<uuid:pk>/edit/", views.objective_edit, name="objective_edit"),
    path("risks/", views.risk_list, name="risk_list"),
    path("risks/new/", views.risk_create, name="risk_create"),
    path("risks/<uuid:pk>/", views.risk_detail, name="risk_detail"),
    path("risks/<uuid:pk>/edit/", views.risk_edit, name="risk_edit"),
    path("tests/", views.control_test_list, name="control_test_list"),
    path("tests/new/", views.control_test_create, name="control_test_create"),
    path("tests/<uuid:pk>/", views.control_test_detail, name="control_test_detail"),
    path("tests/<uuid:pk>/edit/", views.control_test_edit, name="control_test_edit"),
    path("samples/", views.sample_list, name="sample_list"),
    path("samples/new/", views.sample_create, name="sample_create"),
    path("samples/<uuid:pk>/", views.sample_detail, name="sample_detail"),
    path("samples/<uuid:pk>/edit/", views.sample_edit, name="sample_edit"),
    path("issues/", views.issue_list, name="issue_list"),
    path("issues/new/", views.issue_create, name="issue_create"),
    path("issues/<uuid:pk>/", views.issue_detail, name="issue_detail"),
    path("issues/<uuid:pk>/edit/", views.issue_edit, name="issue_edit"),
    path("actions/", views.action_list, name="action_list"),
    path("actions/new/", views.action_create, name="action_create"),
    path("actions/<uuid:pk>/", views.action_detail, name="action_detail"),
    path("actions/<uuid:pk>/edit/", views.action_edit, name="action_edit"),
    path("project-types/", views.project_type_list, name="project_type_list"),
    path("project-types/new/", views.project_type_create, name="project_type_create"),
    path("project-types/<uuid:pk>/edit/", views.project_type_edit, name="project_type_edit"),
    path("records/<str:model_key>/<uuid:pk>/delete/", views.record_delete, name="record_delete"),
    path("records/<str:model_key>/<uuid:pk>/restore/", views.record_restore, name="record_restore"),
    path("records/<str:model_key>/<uuid:pk>/history/", views.record_history, name="record_history"),
    path("deleted/", views.deleted_list, name="deleted_list"),
    path("records/<str:model_key>/<uuid:pk>/delete/confirm/", views.record_delete_confirm,
         name="record_delete_confirm"),
    path("report.csv", views.audit_report, name="report"),
]
