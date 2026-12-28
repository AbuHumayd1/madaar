from datetime import timedelta

from django.utils import timezone
from rest_framework.test import APITestCase

from candidates.models import Candidate
from groups.models import Group, GroupMembership
from results.tests import ResultFixtureMixin
from .models import SupervisedMark
from .tests import ReadinessTests


class SupervisedPaperTests(ResultFixtureMixin, APITestCase):
    setUp = ReadinessTests.setUp
    get = ReadinessTests.get
    post = ReadinessTests.post
    base = ReadinessTests.base

    def create(self, **overrides):
        data={"board":"nbais","kind":"oral","name":"Local Qur'an recitation",
              "subject":self.subject.pk,"group":self.group.pk,"duration_minutes":10,
              "max_marks":"20.00","rubric":"Accuracy and tajweed, each 10 marks."}
        data.update(overrides)
        return self.post("supervised/",data)

    def test_each_paper_type_and_snapshot_roster(self):
        other=Candidate.objects.create(institution=self.school,first_name="Late",last_name="Learner",candidate_id="L-02")
        GroupMembership.objects.create(group=self.group,candidate=other,start_date=timezone.localdate()+timedelta(days=1))
        active_group=Group.objects.create(institution=self.school,name="Different group",code="OTHER")
        GroupMembership.objects.create(group=active_group,candidate=other)
        for kind in ("written","oral","practical"):
            response=self.create(kind=kind)
            self.assertEqual(response.status_code,201,response.data)
            self.assertEqual(response.data["candidate_count"],1)
            paper=response.data["id"]
            rows=self.get(f"supervised/{paper}/marks/").data["results"]
            self.assertEqual(len(rows),1)
            self.assertEqual(rows[0]["candidate_code"],self.candidate.candidate_id)
            self.assertEqual(SupervisedMark.objects.filter(paper_id=paper).count(),1)
        self.assertEqual(self.create(subject=self.other_subject.pk).status_code,404)
        self.assertEqual(self.create(max_marks="0").status_code,400)
        self.assertEqual(self.create(kind="unknown").status_code,400)

    def test_manual_mark_release_is_two_person_and_private(self):
        paper=self.create().data["id"]
        row=self.get(f"supervised/{paper}/marks/").data["results"][0]["id"]
        path=f"supervised/marks/{row}/"
        self.assertEqual(self.post(path+"publication/",{"release":True}).status_code,400)
        self.assertEqual(self.post(path,{"score":"21"}).status_code,400)
        self.assertEqual(self.post(path,{"score":"10.50"}).status_code,200)
        self.assertEqual(self.post(path+"publication/",{"release":True}).status_code,400)
        self.client.force_authenticate(self.student)
        self.assertEqual(self.get("my/supervised/").data["count"],0)
        self.assertIn(self.get(f"supervised/{paper}/marks/").status_code,(403,404))
        self.client.force_authenticate(self.examiner)
        self.assertEqual(self.post(path,{"score":"15.25","feedback":"Review pauses."}).status_code,200)
        self.assertEqual(self.post(path+"publication/",{"release":True}).status_code,403)
        self.client.force_authenticate(self.admin)
        self.assertEqual(self.post(path+"publication/",{"release":True}).status_code,200)
        self.assertEqual(self.post(path,{"score":"16"}).status_code,400)
        self.client.force_authenticate(self.student)
        response=self.get("my/supervised/")
        self.assertEqual(response["Cache-Control"],"private, no-store")
        self.assertEqual(response.data["results"][0]["score"],"15.25")
        self.assertNotIn("rubric",response.data["results"][0])
        self.assertNotIn("candidate_code",response.data["results"][0])
        self.client.force_authenticate(self.admin)
        self.assertEqual(self.post(path+"publication/",{"release":False}).status_code,200)
        self.client.force_authenticate(self.student)
        self.assertEqual(self.get("my/supervised/").data["count"],0)

    def test_cross_tenant_release_and_mark_denied(self):
        paper=self.create().data["id"]
        row=self.get(f"supervised/{paper}/marks/").data["results"][0]["id"]
        self.other_school.plan="growth"
        self.other_school.access_state="active"
        self.other_school.capability_grants={"external_exam_readiness":True}
        self.other_school.save()
        self.client.force_authenticate(self.foreign)
        self.assertEqual(self.get("supervised/",self.other_school.pk).data["count"],0)
        self.assertEqual(self.get(f"supervised/{paper}/marks/",self.other_school.pk).status_code,404)
        for suffix,body in (("",{"score":"4"}),("publication/",{"release":True})):
            response=self.client.post(self.base+f"supervised/marks/{row}/"+suffix,body,format="json",
                                      HTTP_X_INSTITUTION_ID=str(self.other_school.pk))
            self.assertEqual(response.status_code,404)
