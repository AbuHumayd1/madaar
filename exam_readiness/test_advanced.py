from decimal import Decimal

from rest_framework.test import APITestCase

from assessments.models import Assessment, AssessmentQuestion
from questions.models import Question, QuestionOption, Topic
from results.services import mark_attempt, publish_result, withhold_result
from results.tests import ResultFixtureMixin
from . import tests as initial
from .models import SyllabusVersion, MockProgramme


class AdvancedReadinessTests(ResultFixtureMixin, APITestCase):
    base = initial.ReadinessTests.base
    setUp = initial.ReadinessTests.setUp
    get = initial.ReadinessTests.get
    post = initial.ReadinessTests.post
    register = initial.ReadinessTests.register

    def mock(self, title, topic, board="jamb", group=None):
        question = Question.objects.create(institution=self.school, subject=self.subject, topic=topic,
            question_type=Question.Type.MULTIPLE_CHOICE, text=title, created_by=self.admin)
        options = [QuestionOption.objects.create(question=question, text=f"Choice {i}", order=i, is_correct=i==1)
                   for i in range(1,4)]
        question.status = Question.Status.APPROVED
        question.save(update_fields=["status"])
        exam = Assessment.objects.create(institution=self.school, subject=self.subject, group=group or self.group,
            title=title, assessment_type=Assessment.Type.MOCK_EXAM, duration_minutes=20, pass_mark=Decimal("1.00"),
            created_by=self.admin, result_visibility=Assessment.ResultVisibility.AFTER_SUBMISSION)
        AssessmentQuestion.objects.create(assessment=exam, question=question, order=1, marks=Decimal("1.00"))
        exam.status = Assessment.Status.APPROVED
        exam.save()
        response = self.register(assessment=exam.pk, board=board, purpose="mock")
        self.assertEqual(response.status_code,201,response.data)
        return response.data["id"], exam, options

    def syllabus(self, topic, **overrides):
        data = {"board":"jamb","subject":self.subject.pk,"edition":"Local 2027 v1",
                "source_url":"https://ibass.jamb.gov.ng/","source_reference":"Test reference 2027",
                "target_percentage":"50","minimum_questions":2,"confirmed_source":True,
                "entries":[{"code":"A","label":"Local algebra","local_topic":topic.pk},
                           {"code":"B","label":"Unmapped topic"}]}
        data.update(overrides)
        return self.post("syllabus/",data)

    def grade(self, exam, options, correct=True):
        attempt = self.make_attempt(assessment=exam,candidate=self.candidate,pass_mark=Decimal("1"))
        self.add_question(attempt,options[0].question,options,selection=[options[0 if correct else 1]])
        return mark_attempt(attempt.pk)

    def test_source_validation_and_immutable_version_activation(self):
        topic=Topic.objects.create(institution=self.school,subject=self.subject,name="Algebra")
        foreign=Topic.objects.create(institution=self.other_school,subject=self.other_subject,name="Other")
        self.assertEqual(self.syllabus(topic,source_url="https://ibass.jamb.gov.ng.evil.test/").status_code,400)
        self.assertEqual(self.syllabus(topic,source_url="https://waecnigeria.org/").status_code,400)
        self.assertEqual(self.syllabus(topic,confirmed_source=False).status_code,400)
        self.assertEqual(self.syllabus(foreign).status_code,400)
        self.assertEqual(self.syllabus(topic,entries=[{"code":"a","label":"One","local_topic":topic.pk},{"code":"b","label":"Two","local_topic":topic.pk}]).status_code,400)
        self.assertEqual(self.syllabus(topic,entries=[{"code":"a","label":"One"},{"code":"A","label":"Two"}]).status_code,400)
        first=self.syllabus(topic)
        self.assertEqual(first.status_code,201,first.data)
        self.assertFalse(first.data["active"])
        pk=first.data["id"]
        self.assertEqual(self.syllabus(topic).status_code,400)
        self.assertEqual(self.post(f"syllabus/{pk}/activation/",{"active":True}).status_code,200)
        second=self.syllabus(topic,edition="Local 2027 v2").data["id"]
        self.assertEqual(self.post(f"syllabus/{second}/activation/",{"active":True}).status_code,200)
        self.assertFalse(SyllabusVersion.objects.get(pk=pk).is_active)
        self.assertTrue(SyllabusVersion.objects.get(pk=second).is_active)
        self.assertEqual(self.get(f"syllabus/{pk}/entries/").data["count"],2)
        self.assertEqual(self.get("syllabus/options/?subject="+str(self.other_subject.pk)).status_code,404)
        self.client.force_authenticate(self.student)
        self.assertEqual(self.get("my/syllabuses/").data["count"],0)
        self.assertIn(self.get("syllabus/").status_code,(403,404))

    def test_exact_mapped_released_evidence_and_revocation(self):
        topic=Topic.objects.create(institution=self.school,subject=self.subject,name="Algebra")
        _,a,ao=self.mock("Paper A",topic)
        _,b,bo=self.mock("Paper B",topic)
        version=self.syllabus(topic).data["id"]
        self.assertEqual(self.post(f"syllabus/{version}/activation/",{"active":True}).status_code,200)
        first=self.grade(a,ao)
        second=self.grade(b,bo,False)
        publish_result(first.pk,actor=self.admin)
        self.client.force_authenticate(self.student)
        path=f"my/syllabuses/{version}/evidence/"
        response=self.get(path)
        self.assertEqual(response.status_code,200,response.data)
        self.assertEqual(response["Cache-Control"],"private, no-store")
        one,missing=response.data["results"]
        self.assertEqual((one["valid_questions"],one["assessments"],one["state"]),(1,1,"insufficient_evidence"))
        self.assertEqual(missing["state"],"unmapped")
        self.assertIsNone(missing["percentage"])
        publish_result(second.pk,actor=self.admin)
        one=self.get(path).data["results"][0]
        self.assertEqual((one["valid_questions"],one["assessments"],one["correct"],one["percentage"],one["state"]),
                         (2,2,1,Decimal("50.00"),"on_local_target"))
        withhold_result(second.pk,actor=self.admin)
        self.assertEqual(self.get(path).data["results"][0]["state"],"insufficient_evidence")
        self.membership.is_active=False
        self.membership.save()
        self.assertEqual(self.get(path).status_code,404)

    def test_ordered_programme_only_full_release_and_full_assignment(self):
        topic=Topic.objects.create(institution=self.school,subject=self.subject,name="Algebra")
        pa,a,ao=self.mock("Paper A",topic)
        pb,b,bo=self.mock("Paper B",topic)
        pc,_,_=self.mock("Other board",topic,board="waec")
        self.assertEqual(self.post("programmes/",{"board":"jamb","title":"Mock series","profile_ids":[pa,pa]}).status_code,400)
        self.assertEqual(self.post("programmes/",{"board":"jamb","title":"Mock series","profile_ids":[pa,pc]}).status_code,400)
        response=self.post("programmes/",{"board":"jamb","title":"Mock series","profile_ids":[pb,pa]})
        self.assertEqual(response.status_code,201,response.data)
        programme=response.data["id"]
        self.assertEqual(self.get("mock-options/?board=jamb").data["count"],2)
        self.assertEqual(list(MockProgramme.objects.get(pk=programme).papers.values_list("profile_id",flat=True)),[pb,pa])
        first=self.grade(a,ao)
        second=self.grade(b,bo,False)
        publish_result(first.pk,actor=self.admin)
        self.client.force_authenticate(self.student)
        series=self.get("my/programmes/").data["results"][0]
        self.assertEqual([p["profile"] for p in series["papers"]],[pb,pa])
        self.assertEqual(series["released_papers"],1)
        self.assertFalse(series["complete"])
        self.assertIsNone(series["mean_complete_percentage"])
        publish_result(second.pk,actor=self.admin)
        series=self.get("my/programmes/").data["results"][0]
        self.assertTrue(series["complete"])
        self.assertEqual(series["mean_complete_percentage"],Decimal("50.00"))
        self.client.force_authenticate(self.admin)
        self.assertEqual(self.post(f"profiles/{pb}/activation/",{"active":False}).status_code,200)
        self.client.force_authenticate(self.student)
        self.assertEqual(self.get("my/programmes/").data["count"],0)

    def test_foreign_staff_cannot_activate_or_view_versions(self):
        topic=Topic.objects.create(institution=self.school,subject=self.subject,name="Algebra")
        version=self.syllabus(topic).data["id"]
        self.other_school.plan="growth"
        self.other_school.access_state="active"
        self.other_school.capability_grants={"external_exam_readiness":True}
        self.other_school.save()
        self.client.force_authenticate(self.foreign)
        response=self.client.post(self.base+f"syllabus/{version}/activation/",{"active":True},format="json",
                                  HTTP_X_INSTITUTION_ID=str(self.other_school.pk))
        self.assertEqual(response.status_code,404)
        self.assertEqual(self.get(f"syllabus/{version}/entries/",self.other_school.pk).status_code,404)
        self.assertEqual(self.get("syllabus/",self.other_school.pk).data["count"],0)
