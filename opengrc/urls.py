from django.contrib import admin
from django.urls import include, path
from django.views.generic import RedirectView

urlpatterns = [
    path("", RedirectView.as_view(pattern_name="controls:list", permanent=False)),
    path("django-admin/", admin.site.urls),
    path("", include("accounts.urls")),
    path("controls/", include("controls.urls")),
    path("", include("evidence.urls")),
    path("audit/", include("audit.urls")),
    path("manage/", include("accounts.manage_urls")),
]
