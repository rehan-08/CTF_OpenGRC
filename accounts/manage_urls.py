from django.urls import path

from accounts import user_views as views

app_name = "manage"

urlpatterns = [
    path("users/", views.user_list, name="user_list"),
    path("users/<int:pk>/deactivate/", views.user_deactivate, name="user_deactivate"),
    path("users/<int:pk>/reactivate/", views.user_reactivate, name="user_reactivate"),
    path("users/<int:pk>/role/", views.user_role, name="user_role"),
]
