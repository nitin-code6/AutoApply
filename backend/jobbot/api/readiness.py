"""Is this account ready for the bot to run? Checked before Start and before every scheduled run, so a run never
starts only to fail halfway. Returns the first thing to fix, in the order a new user sets things up."""
from jobbot.ai import llm
from jobbot.core import config


def first_problem(mode: str = "run") -> str | None:
    if llm.provider() == "gemini" and not config.secret("GEMINI_API_KEY"):
        return "Add your Gemini API key on the Setup page first."
    if llm.provider() == "gemini" and llm.key_bad() and not config.secret("GROQ_API_KEY"):
        # every job would be found and then left unscored: say what to fix instead of running for nothing
        return "Your Gemini API key stopped working (Google says it is not valid). Paste a new one on the Setup page first."
    if llm.provider() == "groq" and not config.secret("GROQ_API_KEY"):
        return "Add your Groq API key on the Setup page first."
    if not config.resume_files():
        return "Upload at least one resume on the Resumes & roles page first."
    try:
        roles = config.load_roles()
    except config.ConfigError as e:
        return f"Fix this on the Resumes & roles page first: {e}"
    if not roles:
        return "Switch on at least one resume (Apply with this resume) on the Resumes & roles page first."
    from jobbot.api.routes.extension import connected
    if mode == "apply" and not connected():  # searching needs nothing; a full run searches, then says so
        return "Connect the AutoApply Chrome extension on the Setup page first."
    if mode != "discover":
        missing = [m for m in config.profile_missing() if m != config.PHOTO_LABEL]
        if missing:
            return "Fill these required fields on the Profile page first: " + ", ".join(missing)
    return None
