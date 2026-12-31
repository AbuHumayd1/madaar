"""Shared-code entry retains identity, eligibility, session and old hall guards."""
from datetime import timedelta
from django.utils import timezone
from rest_framework.test import APIClient
from attempts.models import Attempt
from .models import Assessment, QuickExamConfiguration
from django.test import TestCase
from . import test_papers as fixtures


class SharedHallTests(TestCase):
    base = fixtures.TeacherPaperTests.base
    PIN = fixtures.TeacherPaperTests.PIN
    make_question = staticmethod(fixtures.TeacherPaperTests.make_question)
    make_assessment = staticmethod(fixtures.TeacherPaperTests.make_assessment)
    setUpTestData = classmethod(fixtures.TeacherPaperTests.setUpTestData.__func__)
    setUp = fixtures.TeacherPaperTests.setUp
    send = fixtures.TeacherPaperTests.send
    redeem = fixtures.TeacherPaperTests.redeem
    admit_device = fixtures.TeacherPaperTests.admit_device
    def create_exam(self):
        exam = Assessment.objects.get(pk=self.send("paper", paper=self.paper).data["exam"])
        self.quick_assessment = exam
        return exam

    def make_client(self):
        client = APIClient(enforce_csrf_checks=True)
        client.defaults["HTTP_X_CSRFTOKEN"] = client.get("/api/v1/auth/csrf/").data["csrfToken"]
        return client

    def hall(self, operation="status", **extra):
        return self.send("hall_code", officer=42, operation=operation, **extra)

    def enter(self, subject="a"*64):
        ticket = self.send("enter", subject, shared_hall=True)
        self.assertEqual(ticket.status_code, 200, ticket.data)
        redeemed = self.redeem(ticket.data)
        self.assertEqual(redeemed.status_code, 200, redeemed.data)
        self.assertEqual(redeemed.data["session"]["hall"], {"mode": "shared"})
        self.assertEqual(self.client.get(self.base+"session/").data["hall"], {"mode": "shared"})
        return redeemed

    def start(self, code=None):
        return self.client.post(self.base+"start/", {"hall_code": code} if code else {}, format="json")

    def test_shared_hall_code_two_candidates_and_resume(self):
        exam = self.create_exam()
        self.assertEqual(self.send("hall_code", operation="open").status_code, 403)
        self.assertEqual(self.hall("open", key="wrong").status_code, 403)
        self.assertFalse(self.hall().data["hall_open"])
        first = self.client
        self.enter()
        self.assertEqual(self.start().data["reason"], "hall_required")
        self.assertEqual(self.start("12345").data["reason"], "hall_closed")
        self.assertEqual(self.client.get(self.base+"attempt/").status_code, 403)
        self.assertFalse(Attempt.objects.filter(assessment=exam).exists())
        admin = self.hall("open")
        self.assertEqual(admin.status_code, 200, admin.data)
        code = admin.data["hall_code"]
        self.assertRegex(code, r"^[0-9]{5}$")
        self.assertEqual(admin["Cache-Control"], "no-store, private")
        self.assertEqual(self.hall("open").data, admin.data)
        self.assertEqual(self.client.get(self.base+"session/").data["hall"], {"mode": "shared"})
        self.assertNotIn("hall_code", self.send("status").data)
        self.assertNotIn("hall_code", self.send("roster").data)
        invalid = "00000" if code != "00000" else "00001"
        self.assertEqual(self.start(invalid).data["reason"], "hall_invalid")
        first_started = self.start(code)
        self.assertEqual(first_started.status_code, 201, first_started.data)
        attempt = Attempt.objects.get(pk=first_started.data["id"])
        original_deadline = attempt.expires_at
        self.client = self.make_client()
        second = self.client
        self.enter("b"*64)
        self.assertEqual(self.client.get(self.base+f"attempt/{attempt.pk}/questions/").status_code, 403)
        self.assertEqual(self.start(code).status_code, 201)
        self.assertEqual(Attempt.objects.filter(assessment=exam).count(), 2)
        self.assertEqual(self.hall("close").data,
                         {"hall_open": False, "hall_code": None, "hall_expires_at": None})
        self.client = first
        recovered = self.start()
        self.assertEqual(recovered.status_code, 200, recovered.data)
        self.assertEqual(recovered.data["id"], attempt.pk)
        attempt.refresh_from_db()
        self.assertEqual(attempt.expires_at, original_deadline)
        self.client = second
        self.assertEqual(self.start().status_code, 200)

    def test_rotation_expiry_and_failed_guesses_survive_redeem(self):
        exam = self.create_exam()
        self.enter()
        code = self.hall("open").data["hall_code"]
        invalid = "00000" if code != "00000" else "00001"
        for _ in range(5):
            self.assertEqual(self.start(invalid).data["reason"], "hall_invalid")
        self.enter()
        self.assertEqual(self.start(code).status_code, 429)
        rotated = self.hall("rotate").data["hall_code"]
        self.assertNotEqual(code, rotated)
        self.assertEqual(self.start(code).data["reason"], "hall_invalid")
        QuickExamConfiguration.objects.filter(assessment=exam).update(hall_expires_at=timezone.now()-timedelta(seconds=1))
        self.assertFalse(self.hall().data["hall_open"])
        self.assertEqual(self.start(rotated).data["reason"], "hall_closed")
        self.assertFalse(Attempt.objects.filter(assessment=exam).exists())
        new = self.hall("open").data["hall_code"]
        self.assertEqual(self.start(new).status_code, 201)

    def test_old_ticket_keeps_individual_approval(self):
        self.create_exam()
        ticket = self.send("enter")
        self.assertEqual(self.redeem(ticket.data).status_code, 200)
        self.assertEqual(len(self.client.get(self.base+"session/").data["hall"]["code"]), 8)
        self.admit_device()
        self.assertEqual(self.start().status_code, 201)
