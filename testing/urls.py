from django.urls import path

from testing import views

app_name = "testing"

urlpatterns = [
    path("my-work/", views.my_work, name="my_work"),
    path("tests/<uuid:pk>/", views.workspace, name="workspace"),
    path("tests/<uuid:pk>/plan/", views.plan, name="plan"),
    path("tests/<uuid:pk>/plan/resize/", views.plan_resize, name="plan_resize"),
    path("tests/<uuid:pk>/sign/preparer/", views.sign_preparer, name="sign_preparer"),
    path("tests/<uuid:pk>/sign/reviewer/", views.sign_reviewer, name="sign_reviewer"),
    path("tests/<uuid:pk>/notes/", views.note_add, name="note_add"),
    path("notes/<uuid:pk>/close/", views.note_close, name="note_close"),
    path("tests/<uuid:pk>/issues/new/", views.issue_from_test, name="issue_from_test"),
]
