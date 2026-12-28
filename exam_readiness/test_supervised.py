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

    def test_remote_essay_timing_draft_privacy_and_final_review(self):
        from .models import SupervisedSubmission
        paper=self.create(kind="written",remote=True,prompt="Write an original paragraph.").data["id"]
        mark=self.get(f"supervised/{paper}/marks/").data["results"][0]["id"]
        staff_path=f"supervised/marks/{mark}/"
        self.assertEqual(self.post(staff_path,{"score":"4"}).status_code,400)
        self.client.force_authenticate(self.student)
        self.assertNotIn("prompt",self.get(f"my/remote/{mark}/").data)
        path=f"my/remote/{mark}/"
        first=self.post(path+"start/",{}).data
        self.assertEqual(first["prompt"],"Write an original paragraph.")
        self.assertEqual(self.post(path+"start/",{}).data["expires_at"],first["expires_at"])
        self.assertEqual(self.post(path+"save/",{"essay":"draft","finalize":False}).status_code,200)
        self.assertEqual(self.get(path).data["essay"],"draft")
        self.client.force_authenticate(self.examiner)
        self.assertTrue(self.get(staff_path+"evidence/").data["pending"])
        self.client.force_authenticate(self.student)
        self.assertEqual(self.post(path+"save/",{"essay":"final response","finalize":True}).data["status"],"submitted")
        self.assertEqual(self.post(path+"save/",{"essay":"overwrite","finalize":True}).data["essay"],"final response")
        self.client.force_authenticate(self.examiner)
        self.assertEqual(self.get(staff_path+"evidence/").data["essay"],"final response")
        self.assertEqual(self.post(staff_path,{"score":"12.50"}).status_code,200)
        self.client.force_authenticate(self.admin)
        self.assertEqual(self.post(staff_path+"publication/",{"release":True}).status_code,200)
        self.client.force_authenticate(self.student)
        self.assertEqual(self.get("my/supervised/").data["results"][0]["score"],"12.50")
        self.assertEqual(SupervisedSubmission.objects.filter(mark_id=mark).count(),1)

    def test_expired_draft_is_frozen_and_recording_is_private_and_bounded(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        from .models import SupervisedSubmission
        paper=self.create(kind="oral",remote=True,prompt="Recite one passage.").data["id"]
        mark=self.get(f"supervised/{paper}/marks/").data["results"][0]["id"]
        self.client.force_authenticate(self.student)
        path=f"my/remote/{mark}/"
        self.post(path+"start/",{})
        def upload(payload,mime):
            return self.client.post(self.base+path+"save/",{"finalize":"true","recording":SimpleUploadedFile("recording.webm",payload,content_type=mime)},
                                    format="multipart",HTTP_X_INSTITUTION_ID=str(self.school.pk))
        self.assertEqual(upload(b"<html>","audio/webm").status_code,400)
        self.assertEqual(upload(b"\x1a\x45\xdf\xa3"+b"x"*(5*1024*1024),"audio/webm").status_code,400)
        evidence=b"\x1a\x45\xdf\xa3"+b"fixture container"
        self.assertEqual(upload(evidence,"audio/webm").status_code,200)
        self.assertEqual(SupervisedSubmission.objects.get(mark_id=mark).recording_size,len(evidence))
        staff_path=f"supervised/marks/{mark}/"
        self.assertIn(self.get(staff_path+"recording/").status_code,(403,404))
        self.client.force_authenticate(self.examiner)
        response=self.get(staff_path+"recording/")
        self.assertEqual(response.status_code,200)
        self.assertEqual(response["Cache-Control"],"private, no-store")
        self.assertEqual(b"".join(response.streaming_content),evidence)

        self.client.force_authenticate(self.admin)
        essay=self.create(kind="written",remote=True,prompt="Answer.").data["id"]
        mark=self.get(f"supervised/{essay}/marks/").data["results"][0]["id"]
        path=f"my/remote/{mark}/"
        self.client.force_authenticate(self.student)
        self.post(path+"start/",{})
        self.post(path+"save/",{"essay":"saved draft","finalize":False})
        now=timezone.now()
        SupervisedSubmission.objects.filter(mark_id=mark).update(started_at=now-timedelta(minutes=20),expires_at=now-timedelta(minutes=10))
        self.assertEqual(self.post(path+"save/",{"essay":"late alteration","finalize":True}).data["essay"],"saved draft")
        self.client.force_authenticate(self.examiner)
        self.assertEqual(self.post(f"supervised/marks/{mark}/",{"score":"7"}).status_code,200)
