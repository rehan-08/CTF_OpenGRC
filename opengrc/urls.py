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


from opengrc import health  # noqa: E402
from accounts import user_views  # noqa: E402

urlpatterns += [
    path("health/live/", health.live, name="health_live"),
    path("health/ready/", health.ready, name="health_ready"),
    path("users/me/", user_views.me, name="me"),
    path("testing/", include("testing.urls")),
]
