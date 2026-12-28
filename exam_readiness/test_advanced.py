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

    def test_reference_templates_and_known_format_checks(self):
        topic=Topic.objects.create(institution=self.school,subject=self.subject,name="Algebra")
        pa,_,_=self.mock("Paper A",topic)
        pb,_,_=self.mock("Paper B",topic)
        options=self.get("syllabus/options/").data
        self.assertEqual(len(options["templates"]),25)
        self.assertTrue(all(t["scope"]=="source_topic_index" and t["entries"] for t in options["templates"]))
        formats=self.get("formats/").data
        self.assertEqual((formats["utme"]["questions"],formats["utme"]["minutes"]),(180,120))
        self.assertIsNone(next(f for f in formats["formats"] if f["id"]=="waec-maths")["questions"])
        response=self.get(f"formats/check/?profile={pa}&reference=jamb-other")
        self.assertEqual(response.status_code,200,response.data)
        self.assertEqual(response.data["actual_questions"],1)
        self.assertEqual(response.data["actual_minutes"],20)
        self.assertFalse(response.data["checks"]["questions_match"])
        self.assertFalse(response.data["checks"]["options_match"])
        self.assertIsNone(response.data["checks"]["duration_matches"])
        self.assertFalse(response.data["official_equivalence"])
        self.assertEqual(self.get(f"formats/check/?profile={pa}&reference=waec-maths").status_code,404)
        programme=self.post("programmes/",{"board":"jamb","title":"Local series","profile_ids":[pa,pb]}).data["id"]
        report=self.get(f"programmes/{programme}/format/").data
        self.assertFalse(report["checks"]["four_distinct_subjects"])
        self.assertFalse(report["single_timer"])
        self.assertFalse(report["official_equivalence"])
        self.client.force_authenticate(self.student)
        self.assertIn(self.get("formats/").status_code,(403,404))

    def test_coverage_denominators_and_personalised_revision(self):
        topic=Topic.objects.create(institution=self.school,subject=self.subject,name="Algebra")
        _,a,ao=self.mock("Paper A",topic)
        _,b,bo=self.mock("Paper B",topic)
        version=self.syllabus(topic).data["id"]
        self.assertEqual(self.post(f"syllabus/{version}/activation/",{"active":True}).status_code,200)
        path=f"syllabus/{version}/coverage/"
        report=self.get(path)
        self.assertEqual(report.status_code,200,report.data)
        self.assertEqual(report["Cache-Control"],"private, no-store")
        self.assertEqual(report.data["summary"],{"entries":2,"mapped":1,"with_approved_bank":1,
            "with_attached_questions":1,"with_released_evidence":0})
        mapped,unmapped=report.data["results"]
        self.assertEqual((mapped["approved_questions"],mapped["attached_questions"],mapped["observations"]),(2,2,0))
        self.assertEqual(unmapped["state"],"unmapped")
        first=self.grade(a,ao)
        second=self.grade(b,bo,False)
        publish_result(first.pk,actor=self.admin)
        self.assertEqual(self.get(path).data["results"][0]["observations"],1)
        self.client.force_authenticate(self.student)
        evidence=f"my/syllabuses/{version}/evidence/"
        self.assertEqual(self.get(evidence).data["results"][0]["next_action"],"collect_practice_evidence")
        self.assertEqual(self.get(evidence).data["results"][1]["next_action"],"ask_for_mapping")
        self.assertIn(self.get(path).status_code,(403,404))
        publish_result(second.pk,actor=self.admin)
        self.assertEqual(self.get(evidence).data["results"][0]["next_action"],"maintain_with_spaced_practice")
        self.client.force_authenticate(self.admin)
        report=self.get(path).data
        self.assertEqual(report["summary"]["with_released_evidence"],1)
        self.assertEqual((report["results"][0]["observations"],report["results"][0]["learners"]),(2,1))
        withhold_result(second.pk,actor=self.admin)
        self.assertEqual(self.get(path).data["results"][0]["observations"],1)

    def test_reviewed_outline_requires_independently_confirmed_exact_count(self):
        topic=Topic.objects.create(institution=self.school,subject=self.subject,name="Algebra")
        self.assertEqual(self.syllabus(topic,outline_scope="reviewed_complete",expected_entries=3).status_code,400)
        self.assertEqual(self.syllabus(topic,outline_scope="reviewed_complete").status_code,400)
        self.assertEqual(self.syllabus(topic,outline_scope="local",expected_entries=2).status_code,400)
        response=self.syllabus(topic,outline_scope="reviewed_complete",expected_entries=2)
        self.assertEqual(response.status_code,201,response.data)
        self.assertEqual(response.data["outline_scope"],"reviewed_complete")
        self.assertEqual(response.data["expected_entries"],2)
        rows=self.get("syllabus/").data["results"]
        self.assertEqual(rows[0]["entry_count"],2)
        response=self.syllabus(topic,edition="Large edition",outline_scope="reviewed_complete",
            expected_entries=251,entries=[{"code":f"T{i:03}","label":f"Local topic {i}"} for i in range(251)])
        self.assertEqual(response.status_code,201,response.data)
        report=self.get(f"syllabus/{response.data['id']}/coverage/").data
        self.assertEqual(report["summary"]["entries"],251)
        self.assertEqual(report["count"],251)
        self.assertEqual(len(report["results"]),25)

    def test_edition_specific_timetable_references_and_shared_timer_gate(self):
        topic=Topic.objects.create(institution=self.school,subject=self.subject,name="Algebra")
        profile,_,_=self.mock("Local paper",topic)
        data=self.get("formats/").data
        formats={row["id"]:row for row in data["formats"]}
        self.assertEqual(formats["waec-physics"]["minutes"],75)
        self.assertEqual(formats["waec-physics"]["other_components"][1]["minutes"],165)
        self.assertEqual(formats["neco-further-maths"]["minutes"],120)
        self.assertIsNone(formats["waec-biology"]["questions"])
        self.assertNotIn("neco-physics",formats)
        sessions={row["id"]:row for row in data["sessions"]}
        self.assertEqual(sessions["neco-session-physics"]["minutes"],180)
        self.assertIsNone(sessions["neco-session-physics"]["objective_minutes"])
        response=self.get(f"formats/check/?profile={profile}&reference=jamb-sitting")
        self.assertEqual(response.status_code,200,response.data)
        self.assertFalse(response.data["checks"]["combined_exam"])
        self.assertFalse(response.data["single_timer"])
        self.assertFalse(response.data["known_fields_match"])
        self.assertEqual(response.data["actual_questions"],1)
        self.assertFalse(response.data["official_equivalence"])

    def test_staff_reviewed_paper_specification_is_scoped_immutable_and_checks_exact_values(self):
        topic=Topic.objects.create(institution=self.school,subject=self.subject,name="Algebra")
        profile,_,_=self.mock("Paper",topic,board="waec")
        path="formats/local/"
        data={"board":"waec","subject":self.subject.pk,"edition":"Test authorized edition","paper_name":"Objective",
            "source_url":"https://waecnigeria.org/node/30","source_reference":"Test paper page 1","questions":1,
            "minutes":20,"options":3,"confirmed_source":True}
        self.assertEqual(self.post(path,{**data,"confirmed_source":False}).status_code,400)
        self.assertEqual(self.post(path,{**data,"subject":self.other_subject.pk}).status_code,404)
        self.assertEqual(self.post(path,{**data,"source_url":"https://example.test/"}).status_code,400)
        response=self.post(path,data)
        self.assertEqual(response.status_code,201,response.data)
        self.assertTrue(response.data["staff_reviewed"])
        self.assertEqual(self.post(path,data).status_code,400)
        spec=response.data["id"]
        check=self.get(f"formats/check/?profile={profile}&reference={spec}")
        self.assertEqual(check.status_code,200,check.data)
        self.assertTrue(check.data["known_fields_match"])
        self.assertFalse(check.data["official_equivalence"])
        self.client.force_authenticate(self.student)
        self.assertIn(self.get(path).status_code,(403,404))


    def test_official_source_directory_covers_all_ibass_subjects_without_claiming_unverified_editions(self):
        response=self.get("sources/")
        self.assertEqual(response.status_code,200,response.data)
        self.assertEqual(response["Cache-Control"],"private, no-store")
        data=response.data
        self.assertEqual(len(data["jamb"]),25)
        self.assertEqual(len({row["subject"] for row in data["jamb"]}),25)
        self.assertEqual(sum(row["access"]=="direct_pdf" for row in data["jamb"]),15)
        self.assertEqual(sum(row["topic_count"] for row in data["jamb"]),761)
        self.assertEqual(len({row["pdf_sha256"] for row in data["jamb"]}),25)
        for row in data["jamb"]:
            self.assertEqual(row["topic_scope"],"source_topic_index")
            self.assertEqual(len(row["pdf_sha256"]),64)
            self.assertEqual(row["topic_count"],len(row["topics"]))
            self.assertEqual(len({item["code"] for item in row["topics"]}),row["topic_count"])
            self.assertTrue(all(1 <= item["page"] <= row["pdf_page_count"] and item["label"] and len(item["label"])<=160
                                for item in row["topics"]))
        self.assertTrue(all("topics" not in row for row in data["waec"]+data["neco"]+data["nbais"]))
        templates=self.get("syllabus/options/").data["templates"]
        self.assertEqual({row["subject"]:row["entries"] for row in templates},
                         {row["subject"]:row["topics"] for row in data["jamb"]})
        self.assertTrue(all(row["url"].startswith("https://ibass.jamb.gov.ng/") for row in data["jamb"]))
        self.assertTrue(all(row["edition_status"]=="confirm_applicable_edition" for row in data["jamb"]))
        arabic=next(row for row in data["jamb"] if row["subject"]=="Arabic")
        self.assertEqual(arabic["access"],"subject_picker")
        self.assertEqual(arabic["url"],"https://ibass.jamb.gov.ng/e-syllabus")
        self.assertFalse(any(row["access"]=="direct_pdf" for row in data["waec"]+data["neco"]+data["nbais"]))
        self.assertEqual({row["subject"] for row in data["nbais"] if row["access"]=="programme_guidance"},
                         {"SAISSCE","Tahfeez","Science stream"})
        self.assertTrue(all(row["edition_status"]=="authorized_copy_required" for row in data["nbais"]))
        historic=data["nbais_historical"]
        self.assertEqual(historic["scope"],"historical_timetable_only")
        self.assertEqual(historic["edition"],"June/July 2024")
        self.assertEqual(len(historic["groups"]),19)
        self.assertEqual(len({row["subject"] for row in historic["groups"]}),19)
        self.assertEqual(historic["source_url"],"https://www.nbais.com.ng/june-july-2024-examination-table")
        self.assertEqual(next(row for row in historic["groups"] if row["subject"]=="Arabic Language")["papers"],["I","II","III"])
        self.assertTrue(all(set(row)=={"subject","subject_ar","papers"} and row["subject_ar"] for row in historic["groups"]))
        self.client.force_authenticate(self.student)
        self.assertEqual(self.get("my/sources/").data,data)
        self.assertIn(self.get("sources/").status_code,(403,404))


    def test_nbais_provisional_outline_can_be_replaced_without_losing_history(self):
        topic=Topic.objects.create(institution=self.school,subject=self.subject,name="Local practice")
        historic=self.get("syllabus/options/").data["nbais_historical"]
        url=historic["source_url"]
        self.assertEqual(len(historic["groups"]),19)
        self.assertEqual(self.syllabus(topic,board="nbais",source_url=url,
            outline_scope="reviewed_complete",expected_entries=2).status_code,400)
        provisional=self.syllabus(topic,board="nbais",source_url=url,edition="NBAIS 2024 provisional")
        self.assertEqual(provisional.status_code,201,provisional.data)
        self.assertTrue(provisional.data["historical_reference"])
        old_id=provisional.data["id"]
        self.assertEqual(self.post(f"syllabus/{old_id}/activation/",{"active":True}).status_code,200)
        self.mock("NBAIS mock",topic,board="nbais")
        self.client.force_authenticate(self.student)
        self.assertEqual(self.get("my/syllabuses/").data["results"][0]["id"],old_id)
        self.client.force_authenticate(self.admin)
        newer=self.syllabus(topic,board="nbais",edition="Replacement local fixture",
            source_url="https://nbais.gov.ng/about")
        self.assertEqual(newer.status_code,201,newer.data)
        self.assertFalse(newer.data["historical_reference"])
        new_id=newer.data["id"]
        self.assertEqual(self.post(f"syllabus/{new_id}/activation/",{"active":True}).status_code,200)
        self.assertFalse(SyllabusVersion.objects.get(pk=old_id).is_active)
        self.assertEqual(SyllabusVersion.objects.get(pk=old_id).entries.count(),2)
        self.client.force_authenticate(self.student)
        rows=self.get("my/syllabuses/").data["results"]
        self.assertEqual([row["id"] for row in rows],[new_id])

    def test_nbais_objective_preparation_and_reference_security(self):
        topic=Topic.objects.create(institution=self.school,subject=self.subject,name="NBAIS practice")
        source="https://nbais.gov.ng/about"
        for invalid in ("https://nbais.gov.ng.evil.test/", "https://nbais.gov.ng@evil.test/",
                        "http://nbais.gov.ng/", "https://nbais.gov.ng:8443/", "https://ibass.jamb.gov.ng/"):
            self.assertEqual(self.syllabus(topic,board="nbais",source_url=invalid).status_code,400)
        version=self.syllabus(topic,board="nbais",source_url=source)
        self.assertEqual(version.status_code,201,version.data)
        self.assertEqual(self.post(f"syllabus/{version.data['id']}/activation/",{"active":True}).status_code,200)
        p1,exam,options=self.mock("NBAIS local first paper",topic,board="nbais")
        p2,_,_=self.mock("NBAIS local second paper",topic,board="nbais")
        other,_,_=self.mock("JAMB paper",topic)
        self.assertEqual(self.get("profiles/?board=nbais").data["count"],2)
        self.assertEqual(self.post("programmes/",{"board":"nbais","title":"Local practice","profile_ids":[p1,other]}).status_code,400)
        programme=self.post("programmes/",{"board":"nbais","title":"Local practice","profile_ids":[p1,p2]})
        self.assertEqual(programme.status_code,201,programme.data)
        self.assertFalse(any(row["board"]=="nbais" for row in self.get("formats/").data["formats"]))
        data={"board":"nbais","subject":self.subject.pk,"edition":"Fixture only","paper_name":"Objective",
              "source_url":source,"source_reference":"Fixture reference, not an official paper",
              "questions":1,"minutes":20,"options":3,"confirmed_source":True}
        self.assertEqual(self.post("formats/local/",{**data,"source_url":"https://evil.test/"}).status_code,400)
        spec=self.post("formats/local/",data)
        self.assertEqual(spec.status_code,201,spec.data)
        self.assertTrue(spec.data["staff_reviewed"])
        check=self.get(f"formats/check/?profile={p1}&reference={spec.data['id']}")
        self.assertEqual(check.status_code,200,check.data)
        self.assertTrue(check.data["known_fields_match"])
        self.assertFalse(check.data["official_equivalence"])
        publish_result(self.grade(exam,options).pk,actor=self.admin)
        self.client.force_authenticate(self.student)
        self.assertEqual(self.get("my/syllabuses/").data["count"],1)
        self.assertEqual(self.get("my/?board=nbais").data["count"],2)
        self.assertIn(self.get("formats/local/").status_code,(403,404))
        self.other_school.plan="growth"
        self.other_school.access_state="active"
        self.other_school.capability_grants={"external_exam_readiness":True}
        self.other_school.save()
        self.client.force_authenticate(self.foreign)
        self.assertEqual(self.get(f"syllabus/{version.data['id']}/entries/",self.other_school.pk).status_code,404)
        self.assertEqual(self.get("profiles/?board=nbais",self.other_school.pk).data["count"],0)
        self.assertEqual(self.get("formats/local/",self.other_school.pk).data["count"],0)

    def test_real_combined_utme_starts_one_180_question_attempt_and_preserves_subject_mapping(self):
        from datetime import timedelta
        from attempts.services import start_attempt
        from attempts.models import AttemptQuestion
        from subjects.models import Subject

        intake = Subject.objects.create(institution=self.school, name="UTME upload intake", code="UTME-IN")
        english = Subject.objects.create(institution=self.school, name="Use of English", code="UTME-ENG")
        physics = Subject.objects.create(institution=self.school, name="Physics", code="UTME-PHY")
        chemistry = Subject.objects.create(institution=self.school, name="Chemistry", code="UTME-CHEM")
        topic = Topic.objects.create(institution=self.school, subject=self.subject, name="UTME algebra")
        exam = Assessment.objects.create(institution=self.school, subject=intake, is_combined=True,
            group=self.group, title="UTME full sitting", assessment_type=Assessment.Type.MOCK_EXAM,
            duration_minutes=120, pass_mark=Decimal("1.00"), created_by=self.admin,
            result_visibility=Assessment.ResultVisibility.AFTER_SUBMISSION)
        position = 0
        for subject, count in ((english, 60), (self.subject, 40), (physics, 40), (chemistry, 40)):
            for index in range(count):
                position += 1
                question = Question.objects.create(institution=self.school, subject=subject,
                    topic=topic if subject == self.subject else None, question_type=Question.Type.MULTIPLE_CHOICE,
                    text=f"Fixture {subject.name} {index+1}", created_by=self.admin)
                for option in range(1, 5):
                    QuestionOption.objects.create(question=question, text=f"Option {option}", order=option, is_correct=option==1)
                question.status=Question.Status.APPROVED
                question.save(update_fields=["status"])
                AssessmentQuestion.objects.create(assessment=exam, question=question, order=position, marks=Decimal("1.00"))
        exam.status=Assessment.Status.APPROVED
        exam.save()
        profile=self.register(assessment=exam.pk, board="jamb", purpose="mock")
        self.assertEqual(profile.status_code,201,profile.data)
        check=self.get(f"formats/check/?profile={profile.data['id']}&reference=jamb-sitting")
        self.assertEqual(check.status_code,200,check.data)
        self.assertTrue(check.data["known_fields_match"],check.data)
        self.assertTrue(check.data["single_timer"])
        self.assertFalse(check.data["official_equivalence"])
        version=self.syllabus(topic).data["id"]
        self.assertEqual(self.post(f"syllabus/{version}/activation/",{"active":True}).status_code,200)
        self.client.force_authenticate(self.student)
        self.assertEqual(self.get("my/syllabuses/").data["count"],1)
        attempt,created=start_attempt(self.student,exam.pk,institution_id=self.school.pk)
        self.assertTrue(created)
        self.assertEqual(attempt.expires_at-attempt.started_at,timedelta(minutes=120))
        rows=AttemptQuestion.objects.filter(attempt=attempt)
        self.assertEqual(rows.count(),180)
        self.assertEqual(rows.filter(question__subject=english).count(),60)
        self.assertEqual(rows.filter(question__subject=self.subject).count(),40)
        resumed,created=start_attempt(self.student,exam.pk,institution_id=self.school.pk)
        self.assertFalse(created)
        self.assertEqual(resumed.pk,attempt.pk)
        self.assertEqual(resumed.expires_at,attempt.expires_at)
