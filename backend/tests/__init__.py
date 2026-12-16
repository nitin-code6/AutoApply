"""Unit tests. They never touch this PC's real AutoApply data: all of it goes to a throwaway folder, and the daily
scheduler (started each time a test creates the app) never runs."""
import os
import tempfile

os.environ["JOBBOT_NO_SCHEDULER"] = "1"
os.environ["JOBBOT_STORAGE"] = tempfile.mkdtemp(prefix="jobbot-unit-")  # read when jobbot.core.config is imported
