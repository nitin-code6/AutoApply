"""Saved answers are reused when a form words the question differently, and never for a different question."""
import unittest
from unittest import mock

from jobbot.ai import answers, llm
from jobbot.core import db
from tests.helpers import temp_db


class SavedAnswersTest(unittest.TestCase):
    def setUp(self):
        self.conn = temp_db()
        db.save_answer(self.conn, "Are you authorized to work in India?", "Yes")
        db.save_answer(self.conn, "How many years of Python experience do you have?", "2")

    def tearDown(self):
        self.conn.close()

    def test_exact_or_spelling_variants_need_no_ai(self):
        with mock.patch.object(llm, "ask_json") as ask:
            self.assertEqual(answers.find(self.conn, "Are you authorised to work in India")["answer"], "Yes")
        ask.assert_not_called()

    def test_reworded_question_reuses_the_answer_and_remembers_it(self):
        with mock.patch.object(llm, "ask_json", return_value={"match": 1}) as ask:
            row = answers.find(self.conn, "Are you legally authorized to work in India?")
        self.assertEqual(row["answer"], "Yes")
        self.assertIn("legally authorized", ask.call_args[0][1])                  # the AI saw the new wording
        with mock.patch.object(llm, "ask_json") as ask:                            # next time: instant
            self.assertEqual(answers.find(self.conn, "Are you legally authorized to work in India?")["answer"], "Yes")
        ask.assert_not_called()

    def test_a_different_question_is_not_matched(self):
        with mock.patch.object(llm, "ask_json", return_value={"match": None}):
            self.assertIsNone(answers.find(self.conn, "Are you authorized to work in the United States?"))
        with mock.patch.object(llm, "ask_json", return_value={"match": 9}):       # out of range: ignored
            self.assertIsNone(answers.find(self.conn, "Do you have a driving licence?"))
        with mock.patch.object(llm, "ask_json", side_effect=llm.LLMError("down")):  # AI unavailable: asks you
            self.assertIsNone(answers.find(self.conn, "Do you have a driving licence?"))


if __name__ == "__main__":
    unittest.main()
