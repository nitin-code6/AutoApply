"""The form snapshot tells the AI what a field accepts: number-only fields, their limits, and the field's own error, so a
rejected answer is changed instead of retyped (forms went in circles typing words into number fields)."""
import unittest

from jobbot.automation import snapshot

FORM = """<div role="dialog" aria-modal="true">
  <label for="hours-numeric">How many hours can you give per day?</label>
  <input id="hours-numeric" aria-describedby="hours-err" aria-invalid="true" value="8 hours">
  <div id="hours-err">Enter a whole number between 1 and 24</div>
  <label for="ctc">Expected CTC</label>
  <input id="ctc" type="number" min="0" max="100">
  <label for="why">Why us?</label>
  <textarea id="why" maxlength="20" aria-describedby="why-count"></textarea><span id="why-count">0/20</span>
  <label for="name">Name</label><input id="name" value="Nitin">
</div>"""


class SnapshotFieldsTest(unittest.TestCase):
    def test_field_hints(self):
        try:
            from playwright.sync_api import sync_playwright
            from tests_e2e.harness import launch_browser
            pw = sync_playwright().start()
            browser = launch_browser(pw)
        except Exception as e:  # no browser on this machine
            self.skipTest(f"no browser: {e}")
        try:
            page = browser.new_page()
            page.set_content(FORM)
            els = {e.get("label", ""): e for e in snapshot.take(page)["elements"]}
        finally:
            browser.close()
            pw.stop()
        hours = els["How many hours can you give per day?"]
        self.assertTrue(hours["numeric"] and hours["invalid"])
        self.assertEqual(hours["hint"], "Enter a whole number between 1 and 24")
        ctc = els["Expected CTC"]
        self.assertEqual((ctc["numeric"], ctc["min"], ctc["max"]), (True, "0", "100"))
        why = els["Why us?"]
        self.assertEqual((why["maxlength"], why["hint"]), ("20", "0/20"))
        self.assertNotIn("numeric", why)
        self.assertNotIn("hint", els["Name"])   # plain fields stay as short as before
        self.assertIn('"numeric": true', snapshot.describe({"elements": [hours], "errors": [], "in_dialog": True,
                                                              "url": "", "title": "", "text": ""}))


if __name__ == "__main__":
    unittest.main()
