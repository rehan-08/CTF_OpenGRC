"""Operations endpoints (architecture section 13). Internal network only: the proxy
must block them from the public internet (DevOps)."""
from django.contrib.auth.models import AnonymousUser
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.http import JsonResponse

from core.models import User
from core.scoping import scoped_queryset


def live(request):
    return JsonResponse({"status": "ok"})


def _check(fn):
    try:
        fn()
        return "ok"
    except Exception:
        return "fail"


def ready(request):
    def database():
        # The ORM answers with a query; no raw SQL (architecture D3).
        User.objects.exists()


    def migrations():
        executor = MigrationExecutor(connection)
        if executor.migration_plan(executor.loader.graph.leaf_nodes()):
            raise RuntimeError("pending migrations")

    def broker():
        from django_q.models import OrmQ
        OrmQ.objects.count()

    def user_filter():
        if scoped_queryset(User, AnonymousUser()).exists():
            raise RuntimeError("anonymous users can see rows")

    checks = {
        "database": _check(database),
        "migrations": _check(migrations),
        "broker": _check(broker),
        "user_filter": _check(user_filter),
    }
    healthy = all(value == "ok" for value in checks.values())
    return JsonResponse({"status": "ok" if healthy else "fail", "checks": checks},
                        status=200 if healthy else 503)
