"""Lesson regression tests use isolated test accounts only."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, time
from threading import Barrier
from unittest.mock import patch

from django.core.exceptions import ValidationError as ModelValidationError
from django.db import IntegrityError, close_old_connections, models, transaction
from django.test import TransactionTestCase, skipUnlessDBFeature
from django.urls import resolve, Resolver404
from rest_framework.test import APITestCase, APIClient

from accounts.models import User
from audit.models import AuditEvent
from institutions.academic_models import TeachingAssignment
from tenants.models import InstitutionMembership
from . import lesson_services as service
from .models import (CurriculumAllocation, CurriculumObjective, LessonPlan, LessonDelivery,
    LessonPlanObjective, LessonDeliveryObjective, SchemeItemObjective, SchemeItem)
from . import tests as curriculum_tests


class LessonFixtures:
    root = curriculum_tests.CurriculumAPITests.root
    select = curriculum_tests.CurriculumAPITests.select
    create = curriculum_tests.CurriculumAPITests.create
    publish = curriculum_tests.CurriculumAPITests.publish
    link = curriculum_tests.CurriculumAPITests.link

    def payload(self):
        data = curriculum_tests.CurriculumAPITests.payload(self)
        data['objectives'].append({'code': 'SCI-2', 'title': 'Describe leaves', 'position': 2})
        return data

    def setUp(self):
        self.client = APIClient()
        curriculum_tests.CurriculumAPITests.setUp(self)
        published = self.publish()
        response = self.link(published)
        self.assertEqual(response.status_code, 201, response.data)
        self.allocation = CurriculumAllocation.objects.get(pk=response.data['id'])
        self.objective = self.allocation.curriculum.objectives.first()
        # A second objective is needed to distinguish scheme progress from coverage.
        revised = self.client.post(self.root + f"curriculum/{published['id']}/revise/", {}, format='json')
        self.assertEqual(revised.status_code, 201, revised.data)
        self.draft_objective = CurriculumObjective.objects.get(pk=revised.data['objectives'][0]['id'])
        self.other_teacher = User.objects.create_user('lesson-colleague@example.test')
        self.colleague = InstitutionMembership.objects.create(user=self.other_teacher, institution=self.school, role='teacher')
        TeachingAssignment.objects.create(institution=self.school, teacher=self.colleague, session=self.session, group=self.group, subject=self.subject)
        self.clock = patch('teaching_learning.lesson_services.institution_today', return_value=date(2026, 4, 2))
        self.clock.start()
        self.addCleanup(self.clock.stop)
        self.select(self.teacher)

    def post(self, path, data, expected=201):
        response = self.client.post(self.root + path, data, format='json')
        self.assertEqual(response.status_code, expected, response.data)
        return response.data

    def plan_payload(self, **overrides):
        values = {'allocation': self.allocation.pk, 'title': 'Plant lesson', 'intended_date': '2026-04-02',
            'learning_intentions': 'Identify roots', 'activities': 'Observe a plant',
            'assessment_approach': 'Describe the parts', 'objectives': [self.objective.pk]}
        return {**values, **overrides}

    def delivery_payload(self, **overrides):
        return {'allocation': self.allocation.pk, 'delivery_date': '2026-04-02', 'objectives': [self.objective.pk], **overrides}

    def ready_plan(self):
        row = self.post('plans/', self.plan_payload())
        return self.post(f"plans/{row['id']}/ready/", {'version': row['version']}, 200)

    def coverage(self, suffix=''):
        response = self.client.get(self.root + f'coverage/{self.allocation.pk}/{suffix}')
        self.assertEqual(response.status_code, 200, response.data)
        return response.data


class LessonAPITests(LessonFixtures, APITestCase):
    def teaching_state(self):
        """Denied requests must not change teaching records or append audit events."""
        return (
            list(LessonPlan.objects.order_by('pk').values()),
            list(LessonDelivery.objects.order_by('pk').values()),
            SchemeItem.objects.count(), SchemeItemObjective.objects.count(),
            LessonPlanObjective.objects.count(), LessonDeliveryObjective.objects.count(),
            AuditEvent.objects.count(),
        )

    def assert_denial(self, response, status, code):
        self.assertEqual(response.status_code, status, response.data)
        self.assertEqual(response.data['detail'].code, code)

    def test_learning_routes_exist_independently_of_access_denials(self):
        for path, name in [('contexts/', 'learning-context-list'),
                ('plans/', 'learning-plan-list'), ('deliveries/123/', 'learning-delivery-detail')]:
            with self.subTest(path=path):
                self.assertEqual(resolve(self.root + path).url_name, name)
        with self.assertRaises(Resolver404):
            resolve(self.root + 'not-a-learning-endpoint/')
        self.assertEqual(self.client.get(self.root + 'contexts/').status_code, 200)
        self.assertEqual(self.client.get(self.root + 'plans/').status_code, 200)
        self.assert_denial(self.client.get(self.root + 'deliveries/999999999/'), 404, 'not_found')

    def test_standalone_plan_update_ready_and_revision_preserve_history(self):
        row = self.post('plans/', self.plan_payload())
        payload = self.plan_payload(title='Updated')
        payload.pop('allocation')
        payload['version'] = row['version']
        response = self.client.put(self.root + f"plans/{row['id']}/", payload, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        stale = self.client.put(self.root + f"plans/{row['id']}/", payload, format='json')
        self.assertEqual(stale.status_code, 409)
        self.assertEqual(stale.data['detail'].code, 'stale_version')
        ready = self.post(f"plans/{row['id']}/ready/", {'version': response.data['version']}, 200)
        revised = self.post(f"plans/{row['id']}/revise/", {'version': ready['version'], 'reason': 'Improve activity'})
        self.assertEqual(revised['revision'], 2)
        self.assertEqual(revised['previous'], row['id'])
        self.assertEqual(revised['created_by'], self.teacher.pk)
        self.assertEqual(revised['revision_by'], self.teacher.pk)
        old = LessonPlan.objects.get(pk=row['id'])
        self.assertEqual(old.title, 'Updated')
        self.assertEqual(old.status, 'ready')
        self.assertEqual(old.objective_links.count(), 1)
        with self.assertRaises(ModelValidationError):
            old.save()
        self.post(f"plans/{old.pk}/revise/", {'version': old.version, 'reason': 'Competing revision'}, 409)

    def test_ready_requires_content_and_revision_reason(self):
        row = self.post('plans/', self.plan_payload(activities=''))
        data = self.post(f"plans/{row['id']}/ready/", {'version': row['version']}, 400)
        self.assertIn('status', data)
        row = self.ready_plan()
        data = self.post(f"plans/{row['id']}/revise/", {'version': row['version'], 'reason': ''}, 400)
        self.assertIn('reason', data)

    def test_scheme_order_swap_keeps_item_identity_and_ready_is_immutable(self):
        item = {'title': 'First', 'objectives': [self.objective.pk], 'target_date': '2026-04-02'}
        scheme = self.post('schemes/', {'allocation': self.allocation.pk, 'title': 'Term scheme', 'items': [item, {**item, 'title': 'Second'}]})
        swapped = list(reversed(scheme['items']))
        swapped = [{key: value for key, value in row.items() if key != 'position'} for row in swapped]
        response = self.client.put(self.root + f"schemes/{scheme['id']}/", {'title': 'Term scheme', 'version': scheme['version'], 'items': swapped}, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['items'][0]['id'], scheme['items'][1]['id'])
        ready = self.post(f"schemes/{scheme['id']}/ready/", {'version': response.data['version']}, 200)
        self.assertEqual(ready['status'], 'ready')
        response = self.client.put(self.root + f"schemes/{scheme['id']}/", {'title': 'Changed', 'version': ready['version'], 'items': []}, format='json')
        self.assertEqual(response.status_code, 400)
        self.assertIn('status', response.data)

    def test_scheme_linked_plan_and_referenced_item_removal_rejected(self):
        scheme = self.post('schemes/', {'allocation': self.allocation.pk, 'title': 'Scheme', 'items': [{'title': 'Item', 'objectives': [self.objective.pk]}]})
        row = self.post('plans/', self.plan_payload(scheme_item=scheme['items'][0]['id']))
        self.assertEqual(row['scheme_item'], scheme['items'][0]['id'])
        response = self.client.put(self.root + f"schemes/{scheme['id']}/", {'title': 'Scheme', 'version': 1, 'items': []}, format='json')
        self.assertEqual(response.status_code, 400)
        self.assertTrue(SchemeItem.objects.filter(pk=scheme['items'][0]['id']).exists())

    def test_delivery_without_plan_and_repeated_teaching_count_once(self):
        first = self.post('deliveries/', self.delivery_payload())
        second = self.post('deliveries/', self.delivery_payload())
        self.assertNotEqual(first['id'], second['id'])
        self.assertEqual(first['teacher'], self.membership.pk)
        self.assertEqual(first['recorded_by'], self.teacher.pk)
        self.assertEqual(self.coverage()['taught'], 1)

    def test_delivery_from_ready_plan_preserves_used_revision(self):
        plan = self.ready_plan()
        delivery = self.post('deliveries/', self.delivery_payload(plan=plan['id']))
        self.post(f"plans/{plan['id']}/revise/", {'version': plan['version'], 'reason': 'New planning'})
        self.assertEqual(LessonDelivery.objects.get(pk=delivery['id']).plan_id, plan['id'])
        detail = self.client.get(self.root + f"plans/{plan['id']}/")
        self.assertTrue(detail.data['used'])

    def test_draft_plan_cannot_be_used_for_delivery(self):
        plan = self.post('plans/', self.plan_payload())
        data = self.post('deliveries/', self.delivery_payload(plan=plan['id']), 400)
        self.assertIn('plan', data)

    def test_correction_void_and_stale_successor(self):
        original = self.post('deliveries/', self.delivery_payload(notes='Original private notes'))
        correction = self.delivery_payload(reason='Wrong notes', notes='Corrected')
        correction.pop('allocation')
        updated = self.post(f"deliveries/{original['id']}/correct/", correction)
        self.assertEqual(updated['previous'], original['id'])
        self.assertEqual(LessonDelivery.objects.get(pk=original['id']).notes, 'Original private notes')
        self.post(f"deliveries/{original['id']}/correct/", correction, 409)
        self.post(f"deliveries/{updated['id']}/void/", {'reason': 'Duplicate entry'})
        self.assertEqual(self.coverage()['taught'], 0)
        self.assertEqual(LessonDelivery.objects.count(), 3)
        self.post(f"deliveries/{updated['id']}/void/", {'reason': 'Again'}, 409)

    def test_reasons_and_future_date_are_validated_explicitly(self):
        for override, field in [({'delivery_date': '2026-04-03'}, 'delivery_date'),
                ({'delivery_date': '2026-04-01'}, 'reason'), ({'start_time': '10:00'}, 'end_time'),
                ({'start_time': '23:00', 'end_time': '01:00'}, 'end_time')]:
            with self.subTest(override=override):
                data = self.post('deliveries/', self.delivery_payload(**override), 400)
                self.assertIn(field, data)
        self.post('deliveries/', self.delivery_payload(delivery_date='2026-04-01', reason='Entered next day', start_time='10:00', end_time='10:45'))

    def test_out_of_context_dates_rejected(self):
        data = self.post('plans/', self.plan_payload(intended_date='2027-01-01'), 400)
        self.assertIn('date', data)
        data = self.post('deliveries/', self.delivery_payload(delivery_date='2025-12-31', reason='Late'), 400)
        self.assertIn('date', data)

    def test_closed_session_admin_late_recording_keeps_teacher_and_actor_separate(self):
        self.session.status = 'closed'
        self.session.save()
        self.post('deliveries/', self.delivery_payload(), 404)
        self.select(self.admin)
        data = self.post('deliveries/', self.delivery_payload(teacher=self.membership.pk), 400)
        self.assertIn('reason', data)
        row = self.post('deliveries/', self.delivery_payload(teacher=self.membership.pk, reason='Historical register'))
        self.assertEqual(row['teacher'], self.membership.pk)
        self.assertEqual(row['recorded_by'], self.admin.pk)
        corrected = self.delivery_payload(reason='Historical correction')
        corrected.pop('allocation')
        self.post(f"deliveries/{row['id']}/correct/", corrected)
        self.assertTrue(AuditEvent.objects.filter(metadata__action='administrator_historical_correction').exists())
        self.post('plans/', self.plan_payload(teacher=self.membership.pk), 400)

    def test_admin_must_identify_actual_teacher_and_existing_assignment(self):
        self.select(self.admin)
        data = self.post('deliveries/', self.delivery_payload(reason='On behalf'), 400)
        self.assertIn('teacher', data)
        data = self.post('deliveries/', self.delivery_payload(reason='On behalf', teacher=999999), 400)
        self.assertIn('teacher', data)

    def test_other_teacher_cannot_read_edit_correct_or_void_owned_records(self):
        plan = self.post('plans/', self.plan_payload())
        delivery = self.post('deliveries/', self.delivery_payload())
        self.select(self.other_teacher)
        self.assertEqual(self.client.get(self.root + f"plans/{plan['id']}/").status_code, 404)
        self.assertEqual(self.client.get(self.root + 'plans/').data['results'], [])
        payload = self.plan_payload(version=plan['version'])
        payload.pop('allocation')
        self.assertEqual(self.client.put(self.root + f"plans/{plan['id']}/", payload, format='json').status_code, 404)
        correction = self.delivery_payload(reason='Other teacher')
        correction.pop('allocation')
        self.post(f"deliveries/{delivery['id']}/correct/", correction, 404)
        self.post(f"deliveries/{delivery['id']}/void/", {'reason': 'Other teacher'}, 404)
        self.assertEqual(self.coverage()['taught'], 1)  # class coverage is not plan ownership

    def test_assignment_revocation_removes_lists_details_and_write_access(self):
        row = self.post('plans/', self.plan_payload())
        self.assignment.is_active = False
        self.assignment.save()
        self.assertEqual(self.client.get(self.root + 'plans/').data['results'], [])
        self.assertEqual(self.client.get(self.root + f"plans/{row['id']}/").status_code, 404)
        self.post('plans/', self.plan_payload(), 404)
        self.assertEqual(self.client.get(self.root + f'coverage/{self.allocation.pk}/').status_code, 404)

    def test_inactive_account_membership_and_entitlement_deny(self):
        self.assertEqual(self.client.get(self.root + 'plans/').status_code, 200)
        before = self.teaching_state()
        self.membership.is_active = False
        self.membership.save()
        # Explicit institution selection conceals tenants outside active authority.
        self.assert_denial(self.client.get(self.root + 'plans/'), 404, 'not_found')
        self.assert_denial(self.client.post(self.root + 'plans/', self.plan_payload(), format='json'), 404, 'not_found')
        self.assertEqual(self.teaching_state(), before)
        self.membership.is_active = True
        self.membership.save()
        self.teacher.is_active = False
        self.teacher.save()
        # The active membership resolves; the account-active check denies access.
        self.assert_denial(self.client.get(self.root + 'plans/'), 403, 'permission_denied')
        self.assert_denial(self.client.post(self.root + 'plans/', self.plan_payload(), format='json'), 403, 'permission_denied')
        self.assertEqual(self.teaching_state(), before)
        self.teacher.is_active = True
        self.teacher.save()
        self.school.capability_grants = {}
        self.school.save()
        # Role/context remain valid, so this must be the entitlement-specific denial.
        for response in (self.client.get(self.root + 'plans/'),
                self.client.post(self.root + 'plans/', self.plan_payload(), format='json')):
            self.assertEqual(response.status_code, 403, response.data)
            self.assertEqual(str(response.data['code']), 'institution_access_denied')
            self.assertEqual(str(response.data['reason']), 'not_configured')
        self.assertEqual(self.teaching_state(), before)

    def test_examiner_and_student_have_no_learning_authority(self):
        for user in (self.examiner, self.student):
            with self.subTest(role=user.pk):
                self.select(user)
                before = self.teaching_state()
                # The selected tenant is outside the learning roles, even for a
                # known collection route. Match existing curriculum concealment.
                self.assert_denial(self.client.get(self.root + 'contexts/'), 404, 'not_found')
                self.assert_denial(self.client.post(self.root + 'plans/', self.plan_payload(), format='json'), 404, 'not_found')
                # Without a selector, no eligible institution is a role denial.
                self.client.credentials()
                self.assert_denial(self.client.get(self.root + 'contexts/'), 403, 'permission_denied')
                self.assertEqual(self.teaching_state(), before)

    def test_wrong_version_and_duplicate_objectives_are_field_errors(self):
        for ids in ([self.draft_objective.pk], [self.objective.pk, self.objective.pk]):
            data = self.post('plans/', self.plan_payload(objectives=ids), 400)
            self.assertIn('objectives', data)
            data = self.post('deliveries/', self.delivery_payload(objectives=ids), 400)
            self.assertIn('objectives', data)
        self.assertEqual(LessonPlan.objects.count(), 0)

    def test_unexpected_fields_and_ownership_updates_are_rejected(self):
        data = self.post('plans/', self.plan_payload(institution=self.other.pk, status='ready'), 400)
        self.assertIn('institution', data)
        self.assertIn('status', data)
        row = self.post('plans/', self.plan_payload())
        response = self.client.put(self.root + f"plans/{row['id']}/", self.plan_payload(version=row['version']), format='json')
        self.assertEqual(response.status_code, 400)
        self.assertIn('allocation', response.data)

    def test_correction_and_void_require_explicit_reason(self):
        row = self.post('deliveries/', self.delivery_payload())
        payload = self.delivery_payload()
        payload.pop('allocation')
        data = self.post(f"deliveries/{row['id']}/correct/", payload, 400)
        self.assertIn('reason', data)
        data = self.post(f"deliveries/{row['id']}/void/", {'reason': ''}, 400)
        self.assertIn('reason', data)
        self.assertEqual(LessonDelivery.objects.count(), 1)

    def test_multiple_memberships_require_explicit_institution_for_new_apis(self):
        InstitutionMembership.objects.create(user=self.teacher, institution=self.other, role='teacher')
        self.client.credentials()
        response = self.client.get(self.root + 'contexts/')
        self.assertEqual(response.status_code, 400)
        self.assertIn('institution', response.data)

    def test_service_refreshes_stale_account_and_entitlement_objects(self):
        self.teacher.is_active = False
        self.teacher.save()
        stale_actor = User(pk=self.teacher.pk, is_active=True)
        from rest_framework.exceptions import PermissionDenied
        with self.assertRaises(PermissionDenied):
            service.save_plan(stale_actor, self.school, self.plan_payload())
        self.teacher.is_active = True
        self.teacher.save()
        # A detached stale institution grant must not survive write-time refresh.
        stale_school = type(self.school).objects.get(pk=self.school.pk)
        self.school.capability_grants = {}
        self.school.save()
        with self.assertRaises(PermissionDenied):
            service.save_plan(self.teacher, stale_school, self.plan_payload())

    def test_cross_tenant_record_and_related_ids_are_not_exposed(self):
        row = self.post('plans/', self.plan_payload())
        InstitutionMembership.objects.create(user=self.teacher, institution=self.other, role='teacher')
        self.client.credentials(HTTP_X_INSTITUTION_ID=str(self.other.pk))
        before = self.teaching_state()
        self.assert_denial(self.client.get(self.root + f"plans/{row['id']}/"), 404, 'not_found')
        self.post('plans/', self.plan_payload(), 404)
        self.assertEqual(self.client.get(self.root + 'plans/').data['results'], [])
        self.assertEqual(self.teaching_state(), before)

    def test_global_platform_membership_retains_existing_authority_in_teacher_tenant(self):
        InstitutionMembership.objects.create(user=self.teacher, institution=self.other, role='platform_admin')
        self.select(self.other_teacher)
        row = self.post('plans/', self.plan_payload())
        self.select(self.teacher)
        response = self.client.get(self.root + f"plans/{row['id']}/")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.data['can_manage'])

    def test_period_specific_assignment_does_not_unlock_whole_session_allocation(self):
        self.assignment.is_active = False
        self.assignment.save()
        TeachingAssignment.objects.create(institution=self.school, teacher=self.membership, session=self.session,
            group=self.group, subject=self.subject, period=self.period)
        self.post('plans/', self.plan_payload(), 404)
        self.select(self.admin)
        result = self.link({'id': self.allocation.curriculum_id}, period=self.period.pk)
        self.assertEqual(result.status_code, 201, result.data)
        self.select(self.teacher)
        self.post('plans/', self.plan_payload(allocation=result.data['id']))

    def test_planned_is_not_taught_and_scheme_progress_is_separate(self):
        self.ready_plan()
        scheme = self.post('schemes/', {'allocation': self.allocation.pk, 'title': 'Scheme', 'items': [{'title': 'Item', 'objectives': [self.objective.pk]}]})
        data = self.coverage(f"?scheme={scheme['id']}")
        self.assertEqual(data['taught'], 0)
        self.assertTrue(data['objectives'][0]['planned'])
        self.assertEqual(data['scheme_progress']['taught'], 0)
        self.post('deliveries/', self.delivery_payload())
        data = self.coverage(f"?scheme={scheme['id']}")
        self.assertEqual(data['scheme_progress']['percentage'], 100)
        self.assertEqual(data['total'], 2)
        self.assertEqual(data['percentage'], 50)

    def test_scheduled_slots_are_not_delivery_evidence(self):
        from academic_operations.models import Timetable, TimetableSlot
        timetable = Timetable.objects.create(institution=self.school, session=self.session, group=self.group, name='Weekly')
        TimetableSlot.objects.create(timetable=timetable, day_of_week=3, subject=self.subject, teacher=self.membership,
            start_time=time(10), end_time=time(11))
        self.assertEqual(self.coverage()['taught'], 0)
        self.assertEqual(LessonDelivery.objects.count(), 0)

    def test_multiple_objectives_and_correction_replace_effective_objective_set(self):
        second = self.allocation.curriculum.objectives.exclude(pk=self.objective.pk).get()
        original = self.post('deliveries/', self.delivery_payload())
        self.post('deliveries/', self.delivery_payload(objectives=[second.pk]))
        self.assertEqual(self.coverage()['percentage'], 100)
        data = self.delivery_payload(objectives=[second.pk], reason='Wrong objective originally selected')
        data.pop('allocation')
        self.post(f"deliveries/{original['id']}/correct/", data)
        self.assertEqual(self.coverage()['taught'], 1)
        self.assertEqual(self.coverage()['percentage'], 50)

    def test_empty_denominator_is_explicit_defensive_response(self):
        # Published curricula cannot normally be empty; defend against legacy or
        # externally corrupted data without bypassing publication in a fixture.
        with patch('teaching_learning.lesson_services.CurriculumObjective.objects.filter') as query:
            query.return_value.values_list.return_value = []
            query.return_value.order_by.return_value = []
            data = self.coverage()
        self.assertEqual(data['total'], 0)
        self.assertIsNone(data['percentage'])

    def test_period_filter_uses_actual_date_and_rejects_wrong_context(self):
        self.post('deliveries/', self.delivery_payload())
        self.assertEqual(self.coverage(f'?period={self.period.pk}')['taught'], 1)
        from institutions.academic_models import AcademicPeriod
        later = AcademicPeriod.objects.create(institution=self.school, session=self.session, name='Later', position=2,
            start_date=date(2026, 7, 1), end_date=date(2026, 12, 31))
        self.assertEqual(self.coverage(f'?period={later.pk}')['taught'], 0)
        response = self.client.get(self.root + f'coverage/{self.allocation.pk}/?period=invalid')
        self.assertEqual(response.status_code, 400)
        self.assertIn('period', response.data)

    def test_parallel_allocation_and_new_version_do_not_share_coverage(self):
        self.post('deliveries/', self.delivery_payload())
        parallel = CurriculumAllocation.objects.create(institution=self.school, curriculum=self.allocation.curriculum,
            session=self.session, period=self.period, group=self.group)
        response = self.client.get(self.root + f'coverage/{parallel.pk}/')
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['taught'], 0)
        self.select(self.admin)
        revised_id = self.draft_objective.curriculum_id
        self.post(f'curriculum/{revised_id}/publish/', {}, 200)
        new = self.link({'id': revised_id})
        self.assertEqual(new.status_code, 201, new.data)
        self.select(self.teacher)
        response = self.client.get(self.root + f"coverage/{new.data['id']}/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['taught'], 0)

    def test_audit_events_do_not_store_notes_or_credentials(self):
        row = self.post('deliveries/', self.delivery_payload(notes='PRIVATE_LESSON_NOTES'))
        self.post(f"deliveries/{row['id']}/void/", {'reason': 'PRIVATE_REASON'})
        events = list(AuditEvent.objects.filter(metadata__module='curriculum').values_list('metadata', flat=True))
        self.assertNotIn('PRIVATE_LESSON_NOTES', str(events))
        self.assertNotIn('PRIVATE_REASON', str(events))
        self.assertTrue(any(row['action'] == 'lesson_delivery_voided' for row in events))

    def test_model_and_bulk_writes_preserve_history_and_objective_links(self):
        plan = self.ready_plan()
        row = self.post('deliveries/', self.delivery_payload())
        delivery = LessonDelivery.objects.get(pk=row['id'])
        with self.assertRaises(ModelValidationError):
            delivery.save()
        with self.assertRaises(ModelValidationError):
            delivery.delete()
        with self.assertRaises(ModelValidationError):
            LessonDelivery.objects.filter(pk=delivery.pk).update(notes='Overwrite')
        with self.assertRaises(ModelValidationError):
            LessonDeliveryObjective.objects.create(institution=self.school, delivery=delivery, objective=self.objective)
        with self.assertRaises(ModelValidationError):
            delivery.objective_links.first().delete()
        with self.assertRaises(ModelValidationError):
            LessonPlanObjective.objects.create(institution=self.school, plan_id=plan['id'], objective=self.draft_objective)

    def test_objective_tenant_version_and_duplicate_constraints(self):
        row = self.post('plans/', self.plan_payload())
        plan = LessonPlan.objects.get(pk=row['id'])
        with self.assertRaises(ModelValidationError):
            LessonPlanObjective.objects.create(institution=self.other, plan=plan, objective=self.objective)
        with self.assertRaises(ModelValidationError):
            LessonPlanObjective.objects.create(institution=self.school, plan=plan, objective=self.draft_objective)
        duplicate = LessonPlanObjective(institution=self.school, plan=plan, objective=self.objective)
        with self.assertRaises(IntegrityError), transaction.atomic():
            models.Model.save(duplicate, force_insert=True)

    def test_inactive_historical_teacher_retains_admin_attribution_only(self):
        self.assignment.is_active = False
        self.assignment.save()
        self.membership.is_active = False
        self.membership.save()
        self.session.status = 'closed'
        self.session.save()
        self.select(self.admin)
        row = self.post('deliveries/', self.delivery_payload(teacher=self.membership.pk, reason='Historical teacher register'))
        self.assertEqual(row['teacher'], self.membership.pk)
        before = self.teaching_state()
        self.select(self.teacher)
        # Membership revocation conceals the selected institution before the
        # delivery is queried; historical attribution is not access authority.
        self.assert_denial(self.client.get(self.root + f"deliveries/{row['id']}/"), 404, 'not_found')
        self.assert_denial(self.client.post(self.root + f"deliveries/{row['id']}/void/",
            {'reason': 'Revoked teacher attempt'}, format='json'), 404, 'not_found')
        self.assertEqual(self.teaching_state(), before)
        # Restoring only membership does not restore revoked assignment or
        # closed-session access: the scoped delivery queryset still conceals it.
        self.membership.is_active = True
        self.membership.save()
        self.assertEqual(self.client.get(self.root + 'deliveries/').data['results'], [])
        self.assert_denial(self.client.get(self.root + f"deliveries/{row['id']}/"), 404, 'not_found')
        self.select(self.admin)
        detail = self.client.get(self.root + f"deliveries/{row['id']}/")
        self.assertEqual(detail.status_code, 200, detail.data)
        self.assertEqual(detail.data['teacher'], self.membership.pk)
        self.assertEqual(self.teaching_state(), before)

    def test_database_unique_successor_and_time_constraints(self):
        original = self.post('deliveries/', self.delivery_payload())
        self.post(f"deliveries/{original['id']}/void/", {'reason': 'First successor'})
        copy = LessonDelivery(institution=self.school, allocation=self.allocation, teacher=self.membership,
            recorded_by=self.teacher, delivery_date=date(2026, 4, 2), previous_id=original['id'], reason='Competing', voided=True)
        with self.assertRaises(IntegrityError), transaction.atomic():
            models.Model.save(copy, force_insert=True)
        invalid = LessonDelivery(institution=self.school, allocation=self.allocation, teacher=self.membership,
            recorded_by=self.teacher, delivery_date=date(2026, 4, 2), start_time=time(10), end_time=time(9))
        with self.assertRaises(IntegrityError), transaction.atomic():
            models.Model.save(invalid, force_insert=True)


class LessonConcurrencyTests(LessonFixtures, TransactionTestCase):
    @skipUnlessDBFeature('has_select_for_update')
    def test_competing_corrections_create_exactly_one_successor(self):
        row = self.post('deliveries/', self.delivery_payload())
        barrier = Barrier(2)
        def correct():
            close_old_connections()
            try:
                actor = User.objects.get(pk=self.teacher.pk)
                school = type(self.school).objects.get(pk=self.school.pk)
                barrier.wait(timeout=10)
                try:
                    service.record_delivery(actor, school, {'delivery_date': date(2026, 4, 2),
                        'objectives': [self.objective.pk], 'reason': 'Concurrent correction'}, pk=row['id'])
                    return 'created'
                except service.Conflict:
                    return 'conflict'
            finally:
                close_old_connections()
        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(lambda _: correct(), range(2)))
        self.assertCountEqual(outcomes, ['created', 'conflict'])
        self.assertEqual(LessonDelivery.objects.filter(previous_id=row['id']).count(), 1)
