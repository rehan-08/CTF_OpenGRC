"""Writing and updating the AI execution log (KAN-73).

Other apps call these functions; they never write AIExecution rows directly.
The Groq client (KAN-70) calls log_execution once per call. The suggestion
screens call record_user_action when a person accepts, edits or discards.
"""
from django.db import transaction
from django.utils import timezone

from ai.models import AIExecution

Result = AIExecution.Result
UserAction = AIExecution.UserAction


def log_execution(
    *,
    organization,
    feature,
    record_type,
    model,
    result,
    user=None,
    record_id=None,
    prompt_version="",
    input_tokens=None,
    output_tokens=None,
    duration_ms=None,
    error_code="",
    raw_output="",
):
    """Write one row for one finished AI call and return it."""
    if organization is None:
        raise ValueError("An AI execution needs an organization.")
    if user is not None and user.organization_id != organization.pk:
        raise ValueError("The user belongs to another organization.")
    if feature not in AIExecution.Feature.values:
        raise ValueError(f"Unknown AI feature: {feature!r}")
    if result not in Result.values:
        raise ValueError(f"Unknown AI result: {result!r}")
    if result != Result.OK and not error_code:
        raise ValueError("A call that did not succeed needs an error_code.")

    return AIExecution.objects.create(
        organization=organization,
        user=user,
        feature=feature,
        record_type=record_type,
        record_id=record_id,
        model=model,
        prompt_version=prompt_version,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        duration_ms=duration_ms,
        result=result,
        error_code=error_code,
        raw_output=raw_output,
    )


def record_user_action(execution, action, *, user):
    """Record what the person did with a suggestion. Allowed once, from PENDING."""
    if action not in (UserAction.ACCEPTED, UserAction.EDITED, UserAction.DISCARDED):
        raise ValueError(f"Not a user action: {action!r}")
    if user.organization_id != execution.organization_id:
        # Same answer as for a record that does not exist.
        raise AIExecution.DoesNotExist
    if execution.result != Result.OK:
        raise ValueError("Only a successful call has a suggestion to act on.")

    with transaction.atomic():
        locked = AIExecution.objects.select_for_update().get(pk=execution.pk)
        if locked.user_action != UserAction.PENDING:
            raise ValueError(f"This suggestion was already {locked.user_action.lower()}.")
        locked.user_action = action
        locked.action_at = timezone.now()
        locked.action_by = user
        locked.save(update_fields=["user_action", "action_at", "action_by"])
    execution.user_action = locked.user_action
    execution.action_at = locked.action_at
    execution.action_by = locked.action_by
    return execution
