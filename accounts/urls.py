from django.urls import path

from accounts import views

app_name = "accounts"

urlpatterns = [
    path("login/", views.login_view, name="login"),
    path("logout/", views.logout_view, name="logout"),
    path("invites/new/", views.invite_create, name="invite_create"),
    path("invites/<str:token>/", views.invite_accept, name="invite_accept"),
]
