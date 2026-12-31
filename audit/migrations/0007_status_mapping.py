"""Map the old statuses to the architecture's statuses (section 9).

Issue: REMEDIATED becomes OPEN. Action: DONE becomes CLOSED. SUBMITTED is new.
"""
import pathlib

from django.db import migrations



def forwards(apps, schema_editor):
    Issue = apps.get_model("audit", "Issue")
    Action = apps.get_model("audit", "Action")
    Issue.objects.filter(status="REMEDIATED").update(status="OPEN")
    Action.objects.filter(status="DONE").update(status="CLOSED")


def backwards(apps, schema_editor):
    Issue = apps.get_model("audit", "Issue")
    Action = apps.get_model("audit", "Action")
    Issue.objects.filter(status="DRAFT").update(status="OPEN")
    Action.objects.filter(status="SUBMITTED").update(status="OPEN")
    Action.objects.filter(status="CLOSED").update(status="DONE")


class Migration(migrations.Migration):
    dependencies = [("audit", "0006_action_auditor_comment_action_closed_at_and_more")]
    operations = [migrations.RunPython(forwards, backwards)]
