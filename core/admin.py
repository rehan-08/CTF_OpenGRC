from django.contrib import admin

from core.models import ProjectType


@admin.register(ProjectType)
class ProjectTypeAdmin(admin.ModelAdmin):
    """Edit project types here: names, rating scales and testing rounds (KAN-59)."""

    list_display = ("name", "code", "organization", "control_label")
    list_filter = ("organization",)
    search_fields = ("name", "code")
