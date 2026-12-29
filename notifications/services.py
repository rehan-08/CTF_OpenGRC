"""Action assignment (KAN-61). Creates an action under an Issue and queues the email.

Assigning the same open action to the same owner under the same issue twice
returns the existing action and queues no second email.
"""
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
    async_task(
        "notifications.emails.send_assignment_email",
        owner.email,
        owner.get_full_name() or owner.username,
        title,
        due_date.isoformat(),
        organization.name,
    )
    return action
