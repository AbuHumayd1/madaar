"""DIC staff-only subject evidence, source headings, and corruption handling."""
import base64
import io
from decimal import Decimal
from unittest.mock import patch

from django.test import TestCase
from docx import Document

from attempts.models import Attempt, AttemptQuestion
from attempts.tests import grade_accepted_attempt, save_prepared_fixture
from results.models import Result, ResultQuestion
from . import test_dic_results as fixtures


class DICBreakdownTests(TestCase):
    base = fixtures.DICResultTests.base
    PIN = fixtures.DICResultTests.PIN
    make_question = staticmethod(fixtures.DICResultTests.make_question)
    make_assessment = staticmethod(fixtures.DICResultTests.make_assessment)
    setUpTestData = classmethod(fixtures.DICResultTests.setUpTestData.__func__)
    setUp = fixtures.DICResultTests.setUp
    send = fixtures.DICResultTests.send
    redeem = fixtures.DICResultTests.redeem
    admit_device = fixtures.DICResultTests.admit_device
    create_exam = fixtures.DICResultTests.create_exam
    enter = fixtures.DICResultTests.enter
    hall = fixtures.DICResultTests.hall
    start = fixtures.DICResultTests.start
    admin_roster = fixtures.DICResultTests.admin_roster
    finish_attempt = fixtures.DICResultTests.finish_attempt

    def make_paper(self):
        self.paper["questions"] = [
            {"text": "First question?", "options": ["Yes", "No"], "answers": [0], "section": "Fiqh"},
            {"text": "Second question?", "options": ["Yes", "No"], "answers": [1], "section": "Seerah"},
            {"text": "Third question?", "options": ["Yes", "No"], "answers": [0]},
        ]
        return self.create_exam()

    def run_grade(self):
        exam = self.make_paper()
        # Exercise the true randomized delivery path and force a different order
        # so a positional (rather than immutable-id) mapping definitely fails.
        exam.randomize_questions = True
        save_prepared_fixture(exam, update_fields=["randomize_questions"])
        self.enter()
        code = self.hall("open").data["hall_code"]
        with patch("attempts.services.secrets.SystemRandom.shuffle", side_effect=lambda items: items.reverse()):
            started = self.start(code)
        self.assertEqual(started.status_code, 201, started.data)
        attempt = Attempt.objects.get(pk=started.data["id"])
        canonical = list(exam.assessment_questions.order_by("order").values_list("question_id", flat=True))
        actual = list(attempt.attempt_questions.order_by("order").values_list("question_id", flat=True))
        self.assertEqual(actual, list(reversed(canonical)))
        self.finish_attempt(attempt, correct=True)
        pending = self.admin_roster(breakdown=True)
        self.assertEqual(pending.status_code, 200, pending.data)
        self.assertIsNone(pending.data["rows"][0]["question_marks"])
        grade_accepted_attempt(attempt)
        return exam, attempt, canonical

    def test_signed_canonical_order_marks_and_no_public_leak(self):
        exam, attempt, canonical = self.run_grade()
        private = self.admin_roster(breakdown=True)
        self.assertEqual(private.status_code, 200, private.data)
        self.assertEqual(private["Cache-Control"], "no-store, private")
        questions = private.data["questions"]
        self.assertEqual([q["id"] for q in questions], canonical)
        self.assertEqual([q["number"] for q in questions], [1, 2, 3])
        self.assertEqual([q["total"] for q in questions], ["1.00"] * 3)
        self.assertEqual([q.get("section") for q in questions], ["Fiqh", "Seerah", None])
        for question in questions:
            self.assertEqual(set(question), {"id", "number", "text", "total"} |
                ({"section"} if "section" in question else set()))
        row = private.data["rows"][0]
        self.assertEqual([q["id"] for q in row["question_marks"]], canonical)
        self.assertEqual([q["marks"] for q in row["question_marks"]], ["1.00", "0.00", "0.00"])
        self.assertEqual(row["result"]["marks"], "1.00")
        for item in row["question_marks"]:
            self.assertEqual(set(item), {"id", "marks", "total"})
        ordinary = self.admin_roster()
        self.assertNotIn("questions", ordinary.data)
        self.assertNotIn("question_marks", ordinary.data["rows"][0])
        for action in ("status", "roster", "launch", "catalogue"):
            self.assertEqual(self.send(action, breakdown=True).status_code, 403)
        self.assertEqual(self.send("assessment_roster", breakdown=True).status_code, 403)
        self.assertEqual(self.admin_roster(breakdown=True, key="wrong").status_code, 403)
        for path in ("session/", "attempt/", f"attempt/{attempt.pk}/"):
            response = self.client.get(self.base+path)
            self.assertEqual(response.status_code, 200, response.data)
            self.assertNotIn("question_marks", response.data)
            self.assertNotIn("questions", response.data)
            self.assertNotIn("section", response.data)
        self.assertIsNone(self.send("status").data["result"])

    def test_mismatched_aggregate_snapshot_and_missing_details_fail_closed(self):
        exam, attempt, canonical = self.run_grade()
        result = Result.objects.get(attempt=attempt)
        self.assertIsNotNone(self.admin_roster(breakdown=True).data["rows"][0]["question_marks"])
        Result.objects.filter(pk=result.pk).update(marks_obtained=Decimal("2.00"))
        altered = self.admin_roster(breakdown=True).data["rows"][0]
        self.assertEqual(altered["result"]["marks"], "2.00")
        self.assertIsNone(altered["question_marks"])
        Result.objects.filter(pk=result.pk).update(marks_obtained=result.marks_obtained)
        Result.objects.filter(pk=result.pk).update(percentage=Decimal("99.00"))
        self.assertIsNone(self.admin_roster(breakdown=True).data["rows"][0]["question_marks"])
        Result.objects.filter(pk=result.pk).update(percentage=result.percentage)
        detail = ResultQuestion.objects.get(result=result, attempt_question__question_id=canonical[-1])
        ResultQuestion.objects.filter(pk=detail.pk).update(marks_available=Decimal("2.00"))
        self.assertIsNone(self.admin_roster(breakdown=True).data["rows"][0]["question_marks"])
        ResultQuestion.objects.filter(pk=detail.pk).update(marks_available=detail.marks_available)
        AttemptQuestion.objects.filter(pk=detail.attempt_question_id).update(marks_available=Decimal("2.00"))
        self.assertIsNone(self.admin_roster(breakdown=True).data["rows"][0]["question_marks"])
        AttemptQuestion.objects.filter(pk=detail.attempt_question_id).update(marks_available=detail.marks_available)
        detail.delete()
        self.assertIsNone(self.admin_roster(breakdown=True).data["rows"][0]["question_marks"])

    def test_preview_and_publish_preserve_source_heading_without_schema(self):
        doc = Document()
        for n, heading in enumerate(("Fiqh", "Seerah"), start=1):
            doc.add_heading(heading, level=1)
            doc.add_paragraph(f"{n}. Question {n}?")
            doc.add_paragraph("A. Yes")
            doc.add_paragraph("B. No")
            doc.add_paragraph("Answer: A")
        stream = io.BytesIO()
        doc.save(stream)
        preview = self.send("paper", paper={"action": "preview", "format": "docx",
            "content": base64.b64encode(stream.getvalue()).decode()})
        self.assertEqual(preview.status_code, 200, preview.data)
        self.assertEqual([q["section"] for q in preview.data["questions"]], ["Fiqh", "Seerah"])
        self.paper["questions"] = [dict(text=q["text"], options=q["options"],
            answers=q["answers"], section=q["section"]) for q in preview.data["questions"]]
        exam = self.create_exam()
        self.assertEqual(list(exam.assessment_questions.order_by("order").values_list(
            "question__source_metadata", flat=True)), [{"dic_section": "Fiqh"}, {"dic_section": "Seerah"}])
        rows = self.admin_roster(breakdown=True)
        self.assertEqual(rows.status_code, 200, rows.data)
        self.assertEqual([q["section"] for q in rows.data["questions"]], ["Fiqh", "Seerah"])
