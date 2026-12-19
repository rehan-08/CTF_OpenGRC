from django.urls import path

from controls import views

app_name = "controls"

urlpatterns = [
    path("", views.control_list, name="list"),
    path("<uuid:pk>/", views.control_detail, name="detail"),
]
