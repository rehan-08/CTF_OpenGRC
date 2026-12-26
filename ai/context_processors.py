from ai.client import AINotConfigured, is_configured


def ai_status(request):
    """Lets templates disable AI buttons and say "AI is not set up" when there is no key."""
    return {"ai_configured": is_configured(), "ai_not_set_up_message": AINotConfigured.user_message}
