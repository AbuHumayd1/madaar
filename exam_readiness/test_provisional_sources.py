from rest_framework.test import APITestCase
from results.tests import ResultFixtureMixin
from questions.models import Topic
from .tests import ReadinessTests
from .test_advanced import AdvancedReadinessTests


class ProvisionalSourcesTests(ResultFixtureMixin, APITestCase):
    base=ReadinessTests.base
    setUp=ReadinessTests.setUp
    get=ReadinessTests.get
    post=ReadinessTests.post
    syllabus=AdvancedReadinessTests.syllabus

    def test_public_waec_copies_are_exact_allowlisted_and_not_complete(self):
        rows=self.get("sources/").data["waec_provisional"]
        self.assertEqual(len(rows),7)
        self.assertTrue(all(row["scope"]=="provisional_starter" and row["entries"] for row in rows))
        topic=Topic.objects.create(institution=self.school,subject=self.subject,name="Local Maths")
        url=rows[0]["url"]
        result=self.syllabus(topic,board="waec",source_url=url)
        self.assertEqual(result.status_code,201,result.data)
        self.assertTrue(result.data["provisional_copy"])
        self.assertEqual(self.syllabus(topic,board="waec",source_url=url,edition="Invalid verification",outline_scope="reviewed_complete",expected_entries=2).status_code,400)
        self.assertEqual(self.syllabus(topic,board="waec",source_url=url+"?other=1",edition="Unlisted").status_code,400)
        self.assertEqual(self.syllabus(topic,board="neco",source_url=url).status_code,400)
