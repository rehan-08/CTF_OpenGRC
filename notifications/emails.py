"""Email bodies, sent by the django-q2 worker. Mail goes to Mailpit only (KAN-61)."""
from django.core.mail import EmailMessage


def send_invite_email(to_email, link, organization_name):
    message = EmailMessage(
        subject=f"You are invited to {organization_name} on openGRC",
        body=(
            f"You have been invited to {organization_name} on openGRC.\n\n"
            f"Set your password here (single use, valid for 7 days):\n{link}\n"
        ),
        to=[to_email],
    )
    return message.send()


def send_reminder_email(to_email, name, due_soon, overdue):
    lines = [f"Hello {name},", ""]
    if overdue:
        lines.append("Overdue actions:")
        lines += [f"  - {a.title} (due {a.due_date:%Y-%m-%d})" for a in overdue]
        lines.append("")
    if due_soon:
        lines.append("Actions due in the next 7 days:")
        lines += [f"  - {a.title} (due {a.due_date:%Y-%m-%d})" for a in due_soon]
        lines.append("")
    lines.append("Sign in to openGRC to update them.")
    message = EmailMessage(
        subject=f"openGRC: {len(overdue)} overdue, {len(due_soon)} due in 7 days",
        body="\n".join(lines),
        to=[to_email],
    )
    return message.send()


def send_assignment_email(to_email, name, title, due_date, organization_name):
    message = EmailMessage(
        subject=f"openGRC: new action assigned: {title}",
        body=(
            f"Hello {name},\n\n"
            f"You have been assigned an action in {organization_name} on openGRC:\n"
            f"  - {title} (due {due_date})\n\n"
            "Sign in to openGRC to view it.\n"
        ),
        to=[to_email],
    )
    return message.send()
