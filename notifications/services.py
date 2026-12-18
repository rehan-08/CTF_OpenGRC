"""Action assignment (KAN-61). Creates the action and queues the email through django-q2."""
from django_q.tasks import async_task

from core.models import Action


def assign_action(*, organization, owner, title, due_date, control=None):
    if owner.organization_id != organization.pk:
        raise ValueError("An action can only be assigned to a user in the same organization.")
    action = Action.objects.create(
        organization=organization,
        owner=owner,
        title=title,
        due_date=due_date,
        control=control,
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
