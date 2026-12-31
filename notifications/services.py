"""Action assignment (KAN-61). Creates an action under an Issue and queues the email.

The email is queued only after the database commits, so a rolled-back save never
sends mail about an action that does not exist.

Assigning the same open action to the same owner under the same issue twice
returns the existing action and queues no second email.
"""
from django.db import transaction
from django_q.tasks import async_task

from audit.models import Action


def assign_action(*, organization, owner, title, due_date, issue):
    if owner.organization_id != organization.pk:
        raise ValueError("An action can only be assigned to a user in the same organization.")
    if issue.organization_id != organization.pk:
        raise ValueError("The issue must belong to the same organization.")

    existing = (
        Action.objects.for_org(organization)
        .filter(issue=issue, owner=owner, title=title, due_date=due_date, status=Action.Status.OPEN)
        .first()
    )
    if existing is not None:
        return existing

    action = Action.objects.create(
        organization=organization, issue=issue, owner=owner, title=title, due_date=due_date,
    )
    recipient, name, org_name = owner.email, owner.get_full_name() or owner.username, organization.name
    transaction.on_commit(lambda: async_task(
        "notifications.emails.send_assignment_email",
        recipient, name, title, due_date.isoformat(), org_name,
    ))
    return action


def notify_assigned(action):
    """Queue the assignment email for an action whose owner has just changed.

    Queued only after the database commits, like assign_action.
    """
    owner = action.owner
    recipient = owner.email
    name = owner.get_full_name() or owner.username
    title = action.title
    due = action.due_date.isoformat()
    org_name = action.organization.name
    transaction.on_commit(lambda: async_task(
        "notifications.emails.send_assignment_email", recipient, name, title, due, org_name))


def notify_issue_published(issue):
    """Email the issue's owner when the issue is published. Queued after commit."""
    owner = issue.owner
    if owner is None:
        return
    recipient = owner.email
    name = owner.get_full_name() or owner.username
    title = f"Issue published: {issue.title}"
    due = issue.due_date.isoformat() if issue.due_date else "not set"
    org_name = issue.organization.name
    transaction.on_commit(lambda: async_task(
        "notifications.emails.send_assignment_email", recipient, name, title, due, org_name))
