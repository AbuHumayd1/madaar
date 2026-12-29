from datetime import timedelta

from django.utils import timezone
from rest_framework.test import APITestCase, APIClient

from accounts.models import User
from candidates.models import Candidate
from institutions.models import Institution
from tenants.models import InstitutionMembership
from academic_records import tests as report_fixtures
from .models import GuardianLink


class GuardianTests(APITestCase):
    base = "/api/v1/guardians/"
    def setUp(self):
        # Reuse the report-card fixture without inheriting its tests.
        self.make_result = report_fixtures.ReportCardTests.make_result.__get__(self)
        report_fixtures.ReportCardTests.setUp(self)
        self.institution.capability_grants = {"parent_portal": True, "report_cards": True}
        self.institution.save()
        self.guardian = User.objects.create_user("parent@example.test", "Unique-guardian-8392")
        self.foreign_candidate = Candidate.objects.create(institution=self.foreign, candidate_id="X", first_name="Foreign", last_name="Learner")
        self.headers = {"HTTP_X_INSTITUTION_ID": str(self.institution.pk)}

    def post(self, path, payload=None):
        return self.client.post(self.base+path, payload or {}, format="json", **self.headers)

    def get(self, path):
        return self.client.get(self.base+path, **self.headers)

    def issue(self, candidate=None, email=None):
        self.client.force_authenticate(self.admin)
        r = self.post("staff/links/", {"candidate": (candidate or self.candidate).pk, "email": email or self.guardian.email})
        self.assertEqual(r.status_code, 201, r.data)
        return r.data

    def claim(self, row, guardian=None):
        self.client.force_authenticate(guardian or self.guardian)
        return self.post("invite/accept/", {"code": row["code"], "email": (guardian or self.guardian).email})

    def test_invitation_scope_duplicate_wrong_account_and_replay(self):
        self.assertEqual(self.post("staff/links/", {"candidate": self.foreign_candidate.pk, "email":self.guardian.email}).status_code,404)
        row = self.issue()
        self.assertNotEqual(GuardianLink.objects.get(pk=row["id"]).token_hash,row["code"])
        self.assertEqual(self.post("staff/links/", {"candidate":self.candidate.pk,"email":self.guardian.email}).status_code,400)
        self.assertEqual(self.claim(row,self.other_user).status_code,400)
        self.assertEqual(self.claim(row).status_code,201)
        self.assertEqual(self.claim(row).status_code,400)
        self.assertEqual(len(self.get("my/").data),1)

    def test_guardian_persona_preserves_safe_user_contract(self):
        row = self.issue()
        client = APIClient()
        credentials = {"email": self.guardian.email, "password": "Unique-guardian-8392"}
        expected = {"id", "email", "first_name", "last_name", "is_candidate"}
        login = client.post("/api/v1/auth/login/", credentials, format="json")
        self.assertEqual(login.status_code, 200, login.data)
        self.assertEqual(set(login.data["user"]), expected)
        self.assertEqual(set(client.get("/api/v1/auth/me/").data), expected)
        self.assertEqual(self.claim(row).status_code, 201)
        login = client.post("/api/v1/auth/login/", credentials, format="json")
        self.assertEqual(login.status_code, 200, login.data)
        self.assertEqual(set(login.data["user"]), expected | {"is_guardian"})
        self.assertIs(login.data["user"]["is_guardian"], True)
        self.assertIs(client.get("/api/v1/auth/me/").data["is_guardian"], True)
        self.client.force_authenticate(self.admin)
        self.assertEqual(self.post(f"staff/links/{row['id']}/revoke/").status_code, 200)
        # Navigation remains available, but revoked relationships expose no data.
        self.assertIs(client.get("/api/v1/auth/me/").data["is_guardian"], True)
        self.assertEqual(client.get(self.base + "my/").data, [])

    def test_guardian_visibility_revocation_and_no_staff_permissions(self):
        row = self.issue()
        self.assertEqual(self.claim(row).status_code,201)
        overview = self.get(f"my/{row['id']}/")
        self.assertEqual(overview.status_code,200)
        self.assertEqual(overview.data["results"][0]["result_id"],self.result.pk)
        self.assertEqual(overview.data["attendance"][0]["status"],"present")
        self.assertIn("no-store",overview["Cache-Control"])
        self.assertIn(self.get("staff/links/").status_code,(403,404))
        self.result.status="withheld"; self.result.save()
        self.assertEqual(self.get(f"my/{row['id']}/").data["results"],[])
        self.client.force_authenticate(self.other_user)
        self.assertEqual(self.get(f"my/{row['id']}/").status_code,404)
        self.client.force_authenticate(self.admin)
        self.assertEqual(self.post(f"staff/links/{row['id']}/revoke/").status_code,200)
        self.client.force_authenticate(self.guardian)
        self.assertEqual(self.get("my/").data,[])
        self.assertEqual(self.get(f"my/{row['id']}/").status_code,404)
        self.assertEqual(self.post(f"my/{row['id']}/messages/",{"body":"Denied"}).status_code,404)

    def test_messages_are_private_and_teachers_need_assignment(self):
        row=self.issue()
        self.assertEqual(self.claim(row).status_code,201)
        pk=row["id"]
        self.assertEqual(self.post(f"my/{pk}/messages/",{"body":"Could we discuss progress?","side":"staff"}).data["side"],"guardian")
        self.client.force_authenticate(self.teacher)
        self.assertEqual(self.get(f"staff/links/{pk}/messages/").status_code,404)
        from institutions.academic_models import TeachingAssignment
        assignment=TeachingAssignment.objects.create(institution=self.institution, teacher=InstitutionMembership.objects.get(user=self.teacher,institution=self.institution),
            subject=self.subject, group=self.group, session=self.session, period=self.period)
        self.assertEqual(self.get(f"staff/links/{pk}/messages/").status_code,200)
        self.assertEqual(self.post(f"staff/links/{pk}/messages/",{"body":"Yes."}).data["side"],"staff")
        assignment.is_active=False; assignment.save()
        self.assertEqual(self.get(f"staff/links/{pk}/messages/").status_code,404)
        self.client.force_authenticate(self.guardian)
        self.assertEqual(len(self.get(f"my/{pk}/messages/").data["items"]),2)

    def test_expired_and_unentitled_links_fail_closed(self):
        row=self.issue()
        GuardianLink.objects.filter(pk=row["id"]).update(expires_at=timezone.now()-timedelta(seconds=1))
        self.assertEqual(self.claim(row).status_code,400)
        second=self.issue(self.other_candidate)
        self.assertEqual(self.claim(second).status_code,201)
        self.institution.capability_grants={}; self.institution.save()
        self.assertEqual(self.get("my/").data,[])
        self.assertEqual(self.get(f"my/{second['id']}/").status_code,404)

    def test_invite_can_provision_new_account_without_public_registration(self):
        row=self.issue(email="fresh-parent@example.test")
        self.client.force_authenticate(None)
        response=self.post("invite/accept/",{"code":row["code"],"email":"fresh-parent@example.test","first_name":"Fresh","last_name":"Parent",
            "password":"Unique-guardian-8392","password_confirmation":"Unique-guardian-8392"})
        self.assertEqual(response.status_code,201,response.data)
        user=User.objects.get(email="fresh-parent@example.test")
        self.assertFalse(user.institution_memberships.exists())
        self.assertFalse(user.candidate_profiles.exists())
        self.client.force_authenticate(user)
        self.assertEqual(len(self.get("my/").data),1)

    def test_csrf_required_for_anonymous_claim(self):
        row=self.issue(email="fresh-parent@example.test")
        client=APIClient(enforce_csrf_checks=True)
        response=client.post(self.base+"invite/accept/",{"code":row["code"],"email":"fresh-parent@example.test"},format="json")
        self.assertEqual(response.status_code,403)

    def test_report_card_is_hidden_when_source_is_withdrawn(self):
        self.client.force_authenticate(self.admin)
        card=self.client.post("/api/v1/academic-records/cards/",{"period":self.period.pk,"enrolment":self.enrolment.pk,
             "result_ids":[self.result.pk],"remark":"Progress."},format="json",**self.headers)
        self.assertEqual(card.status_code,201,card.data)
        response=self.client.post(f"/api/v1/academic-records/cards/{card.data['id']}/publish/",{},format="json",**self.headers)
        self.assertEqual(response.status_code,200,response.data)
        row=self.issue()
        self.assertEqual(self.claim(row).status_code,201)
        self.assertEqual(len(self.get(f"my/{row['id']}/").data["cards"]),1)
        self.result.status="withheld"; self.result.save()
        self.assertEqual(self.get(f"my/{row['id']}/").data["cards"],[])
