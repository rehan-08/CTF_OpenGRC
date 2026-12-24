from django.urls import path

from ai import views

app_name = "ai"

urlpatterns = [
    path("runs/", views.run_list, name="run_list"),
    path("runs/<uuid:pk>/", views.run_detail, name="run_detail"),
]
