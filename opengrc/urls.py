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


from core import membership_views  # noqa: E402
urlpatterns += [
    path("projects/<uuid:project_pk>/members/", membership_views.members, name="project_members"),
    path("projects/<uuid:project_pk>/members/add/", membership_views.member_add, name="project_member_add"),
    path("projects/<uuid:project_pk>/members/<uuid:membership_pk>/remove/",
         membership_views.member_remove, name="project_member_remove"),
]

urlpatterns += [path("planning/", include("planning.urls"))]

from accounts import directory_views  # noqa: E402
urlpatterns += [
    path("directory/users/", directory_views.user_directory, name="directory_users"),
    path("directory/users/<int:pk>/", directory_views.user_detail, name="directory_user"),
]

from evidence import links as evidence_links  # noqa: E402
urlpatterns += [path("evidence/<uuid:pk>/download-url/", evidence_links.download_url,
                    name="evidence_download_url")]
from audit import my_issues  # noqa: E402
from integrations import views as integration_views  # noqa: E402
urlpatterns += [
    path("my-issues/", my_issues.my_issues, name="my_issues"),
    path("api-clients/", integration_views.api_client_create, name="api_client_create"),
    path("api-clients/list/", integration_views.api_client_list, name="api_client_list"),
    path("api-clients/<uuid:pk>/secret-rotation/", integration_views.api_client_rotate, name="api_client_rotate"),
    path("api-clients/<uuid:pk>/disable/", integration_views.api_client_disable, name="api_client_disable"),
    path("integrations/controls/", integration_views.integration_controls, name="integration_controls"),
]
