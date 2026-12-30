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
from .models import Assessment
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

    def test_partner_publication(self):
        def publish():
            return self.send("paper", paper=self.paper)
        response = publish()
        self.assertEqual(response.status_code, 200, response.data)
        exam = Assessment.objects.get(pk=response.data["exam"])
        self.assertNotIn("code", response.data)
        self.assertEqual(exam.status, "approved")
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
        self.assertEqual(Assessment.objects.get(pk=response.data["exam"]).status, "scheduled")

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
