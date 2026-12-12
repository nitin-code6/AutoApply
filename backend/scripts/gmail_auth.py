"""One-time Gmail login. Needs credentials.json in the project folder. Creates token.json."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from jobbot.integrations import gmail  # noqa: E402

creds = gmail.authorize(interactive=True)
from googleapiclient.discovery import build  # noqa: E402

profile = build("gmail", "v1", credentials=creds, cache_discovery=False).users().getProfile(userId="me").execute()
print(f"Connected to {profile['emailAddress']}. token.json saved.")
print("Make sure APPLY_EMAIL in .env is this same address.")
