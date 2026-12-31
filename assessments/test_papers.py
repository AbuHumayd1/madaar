import base64
import io
import json
import os
import uuid
from datetime import timedelta
from unittest.mock import patch

from django.utils import timezone
from docx import Document
from reportlab.pdfgen.canvas import Canvas
from .models import Assessment, QuickPublication
from . import test_portal as fixtures
from .papers import preview


from django.test import TestCase


class TeacherPaperTests(TestCase):
    base = fixtures.PortalTests.base
    PIN = fixtures.PortalTests.PIN
    make_question = staticmethod(fixtures.PortalTests.make_question)
    make_assessment = staticmethod(fixtures.PortalTests.make_assessment)
    setUpTestData = classmethod(fixtures.PortalTests.setUpTestData.__func__)
    send = fixtures.PortalTests.send
    redeem = fixtures.PortalTests.redeem
    admit_device = fixtures.PortalTests.admit_device

    def setUp(self):
        fixtures.PortalTests.setUp(self)
        self.enterContext(patch.dict(os.environ, MADAAR_PORTAL_CATALOGUES=json.dumps(
            {"dic": {"institution": self.school.pk, "first_exam": self.quick_assessment.pk + 1}})))
        self.paper = dict(request_id=str(uuid.uuid4()), title="Class exam", reviewed=True,
            action="publish", starts=timezone.now().isoformat(),
            ends=(timezone.now()+timedelta(hours=2)).isoformat(), minutes=30, release="manual",
            questions=[dict(text="Two plus two?", options=["Three", "Four"], answers=[1])])

    def test_uploads(self):
        lines = ["1. Which number is equal to two plus two?", "A. Three", "B. Four", "Answer: B"]
        for ext in ["docx", "pdf"]:
            stream = io.BytesIO()
            if ext == "docx":
                doc = Document()
                for line in lines:
                    doc.add_paragraph(line)
                doc.save(stream)
            else:
                canvas = Canvas(stream)
                for i, line in enumerate(lines):
                    canvas.drawString(50, 750-25*i, line)
                canvas.save()
            result = preview(dict(format=ext, content=base64.b64encode(stream.getvalue()).decode()))
            self.assertEqual(result["questions"][0]["answers"], [1], result)

    def test_invalid_upload_recovers_and_combines_reviewed_papers(self):
        from attempts.models import Attempt
        from attempts.tests import grade_accepted_attempt
        from results.models import Result
        from results.services import publish_result

        documents = []
        for extension in ("docx", "pdf"):
            buffer = io.BytesIO()
            lines = [f"1. Which is correct in {extension}?", "A. Wrong", "B. Correct", "Answer: A"]
            if extension == "docx":
                doc = Document()
                for line in lines:
                    doc.add_paragraph(line)
                doc.save(buffer)
            else:
                canvas = Canvas(buffer)
                for i, line in enumerate(lines):
                    canvas.drawString(50, 750 - 25*i, line)
                canvas.save()
            documents.append(dict(action="preview", format=extension,
                                  content=base64.b64encode(buffer.getvalue()).decode()))

        before = Assessment.objects.count()
        for ext in ("docx", "pdf"):
            invalid = self.send("paper", paper=dict(action="preview", format=ext,
                content=base64.b64encode(b"invalid upload").decode()))
            self.assertEqual(invalid.status_code, 400, invalid.data)
        questions = []
        for document in documents:
            response = self.send("paper", paper=document)
            self.assertEqual(response.status_code, 200, response.data)
            self.assertEqual(len(response.data["questions"]), 1)
            row = response.data["questions"][0]
            self.assertEqual(row["answers"], [0])
            questions.append(dict(text=row["text"], options=row["options"], answers=[1]))
        self.assertEqual(Assessment.objects.count(), before)

        self.paper.update(questions=questions, reviewed=False)
        self.assertEqual(self.send("paper", paper=self.paper).status_code, 400)
        self.paper["reviewed"] = True
        response = self.send("paper", paper=self.paper)
        self.assertEqual(response.status_code, 200, response.data)
        exam = Assessment.objects.get(pk=response.data["exam"])
        self.assertEqual(response.data["count"], 2)
        self.assertEqual(self.send("paper", paper=self.paper).data, response.data)
        changed = self.send("paper", paper={**self.paper, "group": 99})
        self.assertEqual(changed.status_code, 400, changed.data)
        self.assertEqual(QuickPublication.objects.filter(assessment=exam).count(), 1)
        self.assertEqual(Assessment.objects.count(), before + 1)

        self.quick_assessment = exam
        for subject in ("a"*64, "b"*64):
            self.assertEqual(self.send("register", subject=subject).status_code, 200)
        self.assertEqual(self.redeem(self.send("launch").data).status_code, 200)
        self.assertEqual(self.client.post(self.base+"start/", {}, format="json").status_code, 403)
        from .models import PortalRegistration
        briefing = self.client.get(self.base+"session/").data
        entry = PortalRegistration.objects.get(assessment=exam, subject="a"*64).pk
        self.assertEqual(self.send("admit", entry=entry, officer=42,
                                   code=briefing["hall"]["code"]).status_code, 200)
        started = self.client.post(self.base+"start/", {}, format="json")
        self.assertEqual(started.status_code, 201, started.data)
        attempt = Attempt.objects.get(pk=started.data["id"])
        self.assertEqual(self.send("register", subject="c"*64).status_code, 400)
        route = self.base + f"attempt/{attempt.pk}/"
        for attached in exam.assessment_questions.all():
            question = attached.question
            answer = list(question.options.filter(is_correct=True).values_list("pk", flat=True))
            self.assertEqual(len(answer), 1)
            saved = self.client.put(route + f"questions/{question.pk}/answer/",
                                    {"selected_options": answer}, format="json")
            self.assertEqual(saved.status_code, 200, saved.data)
            detail = self.client.get(route + f"questions/{question.pk}/")
            self.assertEqual(detail.data["selected_options"], answer)
        self.assertEqual(self.client.post(route+"submit/", {}, format="json").status_code, 200)
        grade_accepted_attempt(attempt)
        self.assertIsNone(self.send("status").data["result"])
        result = Result.objects.get(attempt=attempt)
        self.school.can_release_candidate_results = True
        self.school.save(update_fields=["can_release_candidate_results"])
        # A DIC paper is now deliberately held until its combined Dawana report.
        from rest_framework.exceptions import ValidationError
        with self.assertRaises(ValidationError):
            publish_result(result.pk, actor=self.admin)
        self.assertIsNone(self.send("status").data["result"])
        roster = self.send("assessment_roster", officer=42)
        self.assertEqual(roster.status_code, 200, roster.data)
        self.assertTrue(roster.data["held"])
        marked = next(row for row in roster.data["rows"] if row["subject"] == "a"*64)
        self.assertEqual(marked["result"]["marks"], "2.00")

    def test_partner_publication(self):
        def publish():
            return self.send("paper", paper=self.paper)
        response = publish()
        self.assertEqual(response.status_code, 200, response.data)
        exam = Assessment.objects.get(pk=response.data["exam"])
        self.assertNotIn("code", response.data)
        self.assertEqual(exam.status, "approved")
        self.assertTrue(exam.dic_results_held)
        self.assertEqual(exam.result_visibility, "hidden")
        self.assertFalse(exam.show_score_immediately)
        self.assertEqual(exam.result_release_mode, "manual_release")
        self.assertEqual(publish().data, response.data)
        self.quick_assessment = exam
        r = self.send("register")
        self.assertEqual(r.status_code, 200, r.data)
        exam.refresh_from_db()
        self.assertEqual(exam.status, "scheduled")
        self.assertTrue(r.data["availability"]["can_start"])
        self.redeem(self.send("launch").data)
        self.assertEqual(self.client.post(self.base+"start/", {}, format="json").status_code, 403)
        self.admit_device()
        self.assertEqual(self.client.post(self.base+"start/", {}, format="json").status_code, 201)

    def test_native_publication(self):
        path = f"/api/v1/assessments/quick-paper/?institution={self.school.pk}"
        self.client.force_authenticate(self.admin)
        self.paper["candidates"] = ["Test Candidate"]
        def publish():
            return self.client.post(path, self.paper, format="json")
        response = publish()
        self.assertEqual(response.status_code, 200, response.data)
        self.assertTrue(response.data["tickets"][0]["pin"])
        self.assertEqual(publish().data["tickets"], [])
        exam = Assessment.objects.get(pk=response.data["exam"])
        self.assertEqual(exam.status, "scheduled")
        self.assertFalse(exam.dic_results_held)
        self.assertEqual(exam.result_visibility, "after_submission")

    def test_bad_paper_and_missing_permission(self):
        self.paper["questions"][0]["answers"] = []
        self.assertEqual(self.send("paper", paper=self.paper).status_code, 400)
        self.assertFalse(Assessment.objects.filter(title="Class exam").exists())
        self.admin.institution_memberships.update(is_active=False)
        self.assertEqual(self.send("paper", paper=self.paper).status_code, 403)

    def test_managed_publication(self):
        self.school.workspace_mode = "managed_exam"
        self.school.save(update_fields=["workspace_mode"])
        cfg = {**self.config, "admin": "managed_creator", "client_admin_email": self.admin.email}
        with patch.dict(os.environ, MADAAR_PORTALS=json.dumps({"dic": cfg})):
            self.assertEqual(self.send("paper", paper=self.paper).status_code, 403)
            self.staff.is_superuser = True
            self.staff.save(update_fields=["is_superuser"])
            response = self.send("paper", paper=self.paper)
            self.assertEqual(response.status_code, 200, response.data)
            self.assertEqual(Assessment.objects.get(pk=response.data["exam"]).created_by, self.staff)

    def test_large_paper_is_locked_and_audited(self):
        from audit.models import AuditEvent
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        from django.core.exceptions import ValidationError
        self.paper["questions"] = [dict(text=f"Question {i}", options=["A", "B", "C", "D"],
                                         answers=[0, 2]) for i in range(100)]
        with CaptureQueriesContext(connection) as queries:
            response = self.send("paper", paper=self.paper)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertLess(len(queries), 300)
        exam = Assessment.objects.get(pk=response.data["exam"])
        self.assertEqual(exam.total_marks, 100)
        self.assertEqual(exam.assessment_questions.count(), 100)
        self.assertEqual(AuditEvent.objects.filter(event_type="assessment_question_attached",
            metadata__assessment_id=exam.pk).count(), 100)
        question = exam.assessment_questions.first().question
        self.assertTrue(question.content_locked)
        self.assertEqual(question.options.filter(is_correct=True).count(), 2)
        with self.assertRaises(ValidationError):
            question.text = "Changed"
            question.save()

    def test_late_error_rolls_back_entire_paper(self):
        from questions.models import Question
        before = Question.objects.count()
        self.client.force_authenticate(self.admin)
        self.paper["candidates"] = ["First", "@unknown-id"]
        response = self.client.post(f"/api/v1/assessments/quick-paper/?institution={self.school.pk}",
                                    self.paper, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(Question.objects.count(), before)
        self.assertFalse(Assessment.objects.filter(title=self.paper["title"]).exists())

    def test_direct_dawana_entry_after_first_attempt_and_hall_gate(self):
        from attempts.models import Attempt
        from .models import PortalRegistration, AssessmentCandidate
        exam = Assessment.objects.get(pk=self.send("paper", paper=self.paper).data["exam"])
        self.quick_assessment = exam
        self.assertEqual(self.send("access").data["state"], "open")
        self.assertEqual(PortalRegistration.objects.filter(assessment=exam).count(), 0)
        self.assertEqual(self.send("enter", key="wrong").status_code, 403)
        first = self.send("enter")
        self.assertEqual(first.status_code, 200, first.data)
        self.assertEqual(self.redeem(first.data).status_code, 200)
        self.assertEqual(self.client.post(self.base+"start/", {}, format="json").status_code, 403)
        self.admit_device()
        started = self.client.post(self.base+"start/", {}, format="json")
        self.assertEqual(started.status_code, 201, started.data)
        self.assertEqual(self.send("register", "b"*64).status_code, 400)
        self.assertFalse(self.send("roster").data["can_delete"])
        self.assertEqual(self.send("retire", officer=42).status_code, 400)
        self.assertEqual(self.send("access", "b"*64).data["state"], "open")
        second = self.send("enter", "b"*64)
        self.assertEqual(second.status_code, 200, second.data)
        self.assertEqual(self.redeem(second.data).status_code, 200)
        self.assertEqual(self.client.post(self.base+"start/", {}, format="json").status_code, 403)
        briefing = self.client.get(self.base+"session/").data
        self.assertEqual(self.send("admit", entry=PortalRegistration.objects.get(
            assessment=exam, subject="b"*64).pk, officer=42, code=briefing["hall"]["code"]).status_code, 200)
        self.assertEqual(self.client.post(self.base+"start/", {}, format="json").status_code, 201)
        self.assertEqual(self.send("enter", "b"*64).status_code, 200)
        self.assertEqual(PortalRegistration.objects.filter(assessment=exam).count(), 2)
        self.assertEqual(AssessmentCandidate.objects.filter(assessment=exam).count(), 2)
        self.assertEqual(Attempt.objects.filter(assessment=exam).count(), 2)

    def test_delete_unused_exam_invalidates_tickets_and_keeps_audit_history(self):
        from .models import PortalRegistration, QuickExamConfiguration
        exam = Assessment.objects.get(pk=self.send("paper", paper=self.paper).data["exam"])
        self.quick_assessment = exam
        self.assertTrue(self.send("roster").data["can_delete"])
        ticket = self.send("enter").data
        self.assertEqual(self.send("retire").status_code, 403)
        self.assertEqual(self.send("retire", officer=42, key="wrong").status_code, 403)
        self.assertEqual(self.send("retire", officer=42).status_code, 200)
        self.assertEqual(self.send("retire", officer=42).status_code, 200)
        exam.refresh_from_db()
        self.assertEqual(exam.status, "archived")
        self.assertFalse(QuickExamConfiguration.objects.get(assessment=exam).enabled)
        self.assertEqual(PortalRegistration.objects.filter(assessment=exam).count(), 1)
        self.assertEqual(self.redeem(ticket).status_code, 403)
        self.assertEqual(self.send("enter", "b"*64).status_code, 400)
        self.assertEqual(self.send("catalogue").data["exams"], [])
        self.assertEqual(self.send("paper", paper=self.paper).status_code, 400)
