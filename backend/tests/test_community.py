"""Community: shared between accounts, names without emails, authors-only edits, owner moderation, limits, and the
owner hearing about new issues."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from jobbot.api import security
from jobbot.core import accounts, community, config
from jobbot.integrations import mailer, notify

H = {"X-JobBot": "1"}


class CommunityApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = Path(tempfile.mkdtemp())
        cls.patches = [mock.patch.dict(os.environ, {"DATABASE_URL": f"sqlite:///{tmp / 'accounts.db'}"}),
                       mock.patch.object(config, "USERS_DIR", tmp / "users"),
                       mock.patch.object(config, "APP_DATA", tmp / "app"),  # screenshots stay in the test folder
                       mock.patch.object(config, "OWNER_WORKSPACE", tmp / "users" / "owner"),
                       mock.patch.object(accounts, "owner_email", lambda: "owner@example.com"),
                       mock.patch.object(mailer, "send_code", lambda *a: None)]
        for p in cls.patches:
            p.start()
        accounts._engine, community._ready = None, False
        accounts.create_user("owner@example.com", "Nitin Owner", "secret123")
        accounts.create_user("riya@example.com", "Riya Sharma", "secret123")
        accounts.create_user("amit@example.com", "amit", "secret123")
        from jobbot.api.app import create_app
        cls.app = create_app()

    @classmethod
    def tearDownClass(cls):
        for p in reversed(cls.patches):
            p.stop()
        accounts._engine, community._ready = None, False

    def signed_in(self, email):
        security._failures.clear()
        c = TestClient(self.app)
        self.assertEqual(c.post("/api/auth/login", json={"email": email, "password": "secret123"}).status_code, 200)
        return c

    def test_everything(self):
        riya, amit, owner = (self.signed_in(e) for e in ("riya@example.com", "amit@example.com", "owner@example.com"))

        # Ratings: one per user, changeable; the average and spread are shared.
        self.assertEqual(riya.put("/api/community/rating", json={"stars": 6}, headers=H).status_code, 400)
        riya.put("/api/community/rating", json={"stars": 4}, headers=H)
        riya.put("/api/community/rating", json={"stars": 5}, headers=H)
        r = amit.put("/api/community/rating", json={"stars": 3}, headers=H).json()["rating"]
        self.assertEqual((r["average"], r["count"], r["mine"]), (4.0, 2, 3))

        # Posts: shared with everyone, author shown as first name and last initial, never the email.
        with mock.patch.object(notify, "alert") as alert:
            pid = riya.post("/api/community/posts", json={"kind": "suggestion", "body": "The extension stops after one job."},
                            headers=H).json()["id"]
            riya.post("/api/community/posts", json={"kind": "issue", "body": "My resume upload fails."}, headers=H)
            riya.post("/api/community/posts", json={"kind": "achievement", "body": "Two interview calls this week!"}, headers=H)
        self.assertEqual(alert.call_count, 1)                      # only the issue reaches the owner
        self.assertIn("Riya S.", alert.call_args[0][0])
        self.assertEqual(riya.post("/api/community/posts", json={"kind": "rant", "body": "xxxx"}, headers=H).status_code, 400)
        self.assertEqual(riya.post("/api/community/posts", json={"kind": "issue", "body": "x"}, headers=H).status_code, 400)
        feed = amit.get("/api/community", headers=H)
        for private in ("riya@example.com", "Sharma", "user_id", "email"):
            self.assertNotIn(private, feed.text)                   # no email, surname, account id or email field
        self.assertEqual(set(feed.json()["posts"][0]) - {"replies"},
                         {"id", "kind", "body", "status", "hidden", "private", "screenshot", "created_at", "edited",
                          "helpful", "voted", "stars", "author", "team", "mine"})
        posts = feed.json()["posts"]
        self.assertEqual([p["author"] for p in posts], ["Riya S.", "Riya S."])   # not her issue: that is private
        self.assertEqual(posts[1]["stars"], 5)
        self.assertEqual(amit.get("/api/community?kind=suggestion", headers=H).json()["posts"][0]["id"], pid)

        # Only the author edits; others get 403. Helpful: not on your own post; toggles.
        self.assertEqual(amit.patch(f"/api/community/posts/{pid}", json={"body": "hacked text"}, headers=H).status_code, 403)
        riya.patch(f"/api/community/posts/{pid}", json={"body": "The extension stops after one job, every time."}, headers=H)
        self.assertEqual(riya.post(f"/api/community/posts/{pid}/helpful", headers=H).status_code, 400)
        self.assertTrue(amit.post(f"/api/community/posts/{pid}/helpful", headers=H).json()["voted"])
        self.assertTrue(owner.post(f"/api/community/posts/{pid}/helpful", headers=H).json()["voted"])
        self.assertEqual(amit.get("/api/community?sort=helpful", headers=H).json()["posts"][0]["helpful"], 2)
        self.assertFalse(amit.post(f"/api/community/posts/{pid}/helpful", headers=H).json()["voted"])

        # Public replies; the owner's show as Team.
        amit.post(f"/api/community/posts/{pid}/replies", json={"body": "Same here. Reloading the extension helped."}, headers=H)
        owner.post(f"/api/community/posts/{pid}/replies", json={"body": "Thanks, fixed in the next update."}, headers=H)
        replies = next(p for p in riya.get("/api/community", headers=H).json()["posts"] if p["id"] == pid)["replies"]
        self.assertEqual([(r["author"], r["team"]) for r in replies], [("Amit", False), ("Nitin O.", True)])

        # Owner only: status and hiding. A hidden post is gone for others, still visible to its author and the owner.
        self.assertEqual(amit.put(f"/api/community/posts/{pid}/status", json={"status": "fixed"}, headers=H).status_code, 403)
        owner.put(f"/api/community/posts/{pid}/status", json={"status": "fixed"}, headers=H)
        self.assertEqual(riya.get("/api/community?kind=suggestion", headers=H).json()["posts"][0]["status"], "fixed")
        owner.put(f"/api/community/posts/{pid}/hidden", json={"hidden": True}, headers=H)
        self.assertEqual(len(amit.get("/api/community", headers=H).json()["posts"]), 1)
        self.assertEqual(len(riya.get("/api/community", headers=H).json()["posts"]), 3)  # with her own issue
        self.assertEqual(amit.post(f"/api/community/posts/{pid}/replies", json={"body": "hello there"}, headers=H).status_code, 404)
        owner.put(f"/api/community/posts/{pid}/hidden", json={"hidden": False}, headers=H)

        # Deleting: others can't, the author and the owner can (replies go with the post).
        self.assertEqual(amit.delete(f"/api/community/posts/{pid}", headers=H).status_code, 403)
        self.assertEqual(owner.delete(f"/api/community/posts/{pid}", headers=H).status_code, 200)
        self.assertEqual(len(amit.get("/api/community", headers=H).json()["posts"]), 1)

        # A daily limit stops floods.
        with mock.patch.object(community, "POSTS_PER_DAY", 1):
            r = riya.post("/api/community/posts", json={"kind": "experience", "body": "Works well for me."}, headers=H)
        self.assertEqual(r.status_code, 400)
        self.assertIn("up to 1 post a day", r.json()["detail"])

        # Signed out: nothing.
        self.assertEqual(TestClient(self.app).get("/api/community", headers=H).status_code, 401)


class PrivateIssuesTest(CommunityApiTest):
    """An issue, its replies and its screenshot are seen only by the person who reported it and the owner."""

    def test_everything(self):  # (the shared-feed test above runs once, in CommunityApiTest)
        pass

    def test_issues_are_private(self):
        riya, amit, owner = (self.signed_in(e) for e in ("riya@example.com", "amit@example.com", "owner@example.com"))
        with mock.patch.object(notify, "alert"):
            iid = riya.post("/api/community/posts", json={"kind": "issue", "body": "Gemini key test fails."}, headers=H).json()["id"]
        jpg = b"\xff\xd8\xff\xe0" + b"0" * 500
        self.assertEqual(amit.post(f"/api/community/posts/{iid}/screenshot", files={"file": ("s.jpg", jpg, "image/jpeg")},
                                   headers=H).status_code, 404)                # not his issue
        self.assertEqual(riya.post(f"/api/community/posts/{iid}/screenshot", files={"file": ("s.pdf", b"%PDF-1", "image/jpeg")},
                                   headers=H).status_code, 400)                # pictures only
        self.assertEqual(riya.post(f"/api/community/posts/{iid}/screenshot", files={"file": ("s.jpg", jpg, "image/jpeg")},
                                   headers=H).status_code, 200)
        owner.post(f"/api/community/posts/{iid}/replies", json={"body": "Looking into it now."}, headers=H)

        ids = lambda c: [p["id"] for p in c.get("/api/community", headers=H).json()["posts"]]  # noqa: E731
        self.assertIn(iid, ids(riya))
        self.assertIn(iid, ids(owner))
        self.assertNotIn(iid, ids(amit))
        self.assertNotIn(iid, [p["id"] for p in amit.get("/api/community?kind=issue", headers=H).json()["posts"]])
        mine = next(p for p in riya.get("/api/community", headers=H).json()["posts"] if p["id"] == iid)
        self.assertEqual((mine["private"], mine["screenshot"], len(mine["replies"])), (True, True, 1))
        # the screenshot: the author and the owner, nobody else
        self.assertEqual(riya.get(f"/api/community/posts/{iid}/screenshot", headers=H).content, jpg)
        self.assertEqual(owner.get(f"/api/community/posts/{iid}/screenshot", headers=H).status_code, 200)
        self.assertEqual(amit.get(f"/api/community/posts/{iid}/screenshot", headers=H).status_code, 404)
        self.assertEqual(TestClient(self.app).get(f"/api/community/posts/{iid}/screenshot", headers=H).status_code, 401)
        # nor can anyone else reply, vote or edit
        self.assertEqual(amit.post(f"/api/community/posts/{iid}/replies", json={"body": "me too"}, headers=H).status_code, 404)
        self.assertEqual(amit.post(f"/api/community/posts/{iid}/helpful", headers=H).status_code, 404)
        self.assertEqual(amit.patch(f"/api/community/posts/{iid}", json={"body": "edited"}, headers=H).status_code, 404)
        # a screenshot only on issues; deleting the issue removes its screenshot
        sid = riya.post("/api/community/posts", json={"kind": "suggestion", "body": "Dark mode please."}, headers=H).json()["id"]
        self.assertEqual(riya.post(f"/api/community/posts/{sid}/screenshot", files={"file": ("s.jpg", jpg, "image/jpeg")},
                                   headers=H).status_code, 400)
        self.assertEqual(riya.delete(f"/api/community/posts/{iid}", headers=H).status_code, 200)
        self.assertIsNone(community.screenshot(iid))


class DisplayNameTest(unittest.TestCase):
    def test_names(self):
        u = accounts.User(name="riya kumari sharma")
        self.assertEqual(community.display_name(u), "Riya S.")
        self.assertEqual(community.display_name(accounts.User(name="")), "AutoApply user")
        self.assertEqual(community.display_name(None), "Former user")
        # Whatever was typed into the name box, only name words are shown: never an email, phone number or link.
        for typed, shown in (("riya.sharma@gmail.com", "AutoApply user"), ("Riya riya@gmail.com", "Riya"),
                             ("Riya Sharma 9876543210", "Riya S."), ("+91 98765 43210", "AutoApply user"),
                             ("Riya linkedin.com/in/riya", "Riya"), ("Amit www.amit.dev", "Amit"),
                             ("Riya Sharma.", "Riya S.")):
            self.assertEqual(community.display_name(accounts.User(name=typed)), shown, typed)


if __name__ == "__main__":
    unittest.main()
