from django.urls import path

from audit import views

app_name = "audit"

urlpatterns = [
    path("risks/", views.risk_list, name="risk_list"),
    path("risks/new/", views.risk_create, name="risk_create"),
    path("risks/<uuid:pk>/", views.risk_detail, name="risk_detail"),
    path("tests/", views.control_test_list, name="control_test_list"),
    path("tests/new/", views.control_test_create, name="control_test_create"),
    path("tests/<uuid:pk>/", views.control_test_detail, name="control_test_detail"),
    path("issues/", views.issue_list, name="issue_list"),
    path("issues/new/", views.issue_create, name="issue_create"),
    path("issues/<uuid:pk>/", views.issue_detail, name="issue_detail"),
    path("report.csv", views.audit_report, name="report"),
]
