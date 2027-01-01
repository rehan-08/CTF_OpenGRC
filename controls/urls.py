from django.urls import path

from controls import views

app_name = "controls"

urlpatterns = [
    path("", views.control_list, name="list"),
    path("new/", views.control_create, name="create"),
    path("<uuid:pk>/", views.control_detail, name="detail"),
    path("<uuid:pk>/edit/", views.control_edit, name="edit"),
]
