from unittest.mock import patch

from django.core.cache import cache
from django.test import TestCase, override_settings
from rest_framework.throttling import SimpleRateThrottle

from assessments import test_quick_sessions as quick
from assessments.quick_throttles import QuickVerifyIPThrottle


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class SharedAddressSignInTests(TestCase):
    PIN, base = quick.QuickSessionTests.PIN, quick.QuickSessionTests.base
    make_question = quick.QuickSessionTests.__dict__["make_question"]
    make_assessment = quick.QuickSessionTests.__dict__["make_assessment"]
    setUpTestData = quick.QuickSessionTests.__dict__["setUpTestData"]
    setUp = quick.QuickSessionTests.setUp
    verify = quick.QuickSessionTests.verify

    def wrong(self, number):
        return self.client.post(self.base + "verify/", {"exam_code": self.configuration.exam_code,
            "candidate_id": f"NOBODY-{number}", "pin": "WRONGPIN22"}, format="json")

    def unlimited_identifier(self):
        rates = {**SimpleRateThrottle.THROTTLE_RATES, "quick_verify_identifier": "1000/minute"}
        return patch.object(SimpleRateThrottle, "THROTTLE_RATES", rates)

    def test_successful_sign_ins_do_not_use_up_the_failure_limit(self):
        with self.unlimited_identifier():
            self.assertEqual({self.verify().status_code for _ in range(40)}, {200})

    def test_failed_guesses_are_still_limited_to_ten_per_address(self):
        self.assertEqual([self.wrong(number).status_code for number in range(10)], [401] * 10)
        with patch("assessments.quick_sessions.check_password") as check:
            response = self.wrong(11)
        self.assertEqual(response.status_code, 429)
        self.assertIn("Retry-After", response)
        check.assert_not_called()
        # The block also covers a correct PIN from that address, as before.
        self.assertEqual(self.verify().status_code, 429)

    def test_a_valid_sign_in_does_not_reset_earlier_failures(self):
        for number in range(9):
            self.wrong(number)
        self.assertEqual(self.verify().status_code, 200)
        self.assertEqual(self.wrong(9).status_code, 401)
        self.assertEqual(self.wrong(10).status_code, 429)

    def test_refused_requests_are_not_counted_as_failed_guesses(self):
        for _ in range(8):
            self.wrong("same")  # five checked, three refused for this candidate
        self.assertEqual([self.wrong(number).status_code for number in range(5)], [401] * 5)

    def test_total_sign_ins_from_one_address_have_a_ceiling(self):
        rates = {**SimpleRateThrottle.THROTTLE_RATES, "quick_verify_identifier": "1000/minute",
                 "quick_verify_ip_total": "3/minute"}
        with patch.object(SimpleRateThrottle, "THROTTLE_RATES", rates):
            self.assertEqual([self.verify().status_code for _ in range(4)], [200, 200, 200, 429])
        self.assertEqual(self.wrong(1).status_code, 401)

    def test_a_hall_can_load_the_sign_in_page_from_one_address(self):
        cache.clear()
        for path in ("/api/v1/auth/csrf/", "/api/v1/auth/me/"):
            codes = {self.client.get(path).status_code for _ in range(200)}
            self.assertNotIn(429, codes)

    def test_parallel_requests_cannot_exceed_the_slots(self):
        from django.test import RequestFactory
        from rest_framework.request import Request
        cache.clear()
        # All take a slot before any of them has finished checking a PIN.
        granted = [QuickVerifyIPThrottle().allow_request(Request(RequestFactory().post("/")), None) for _ in range(25)]
        self.assertEqual(granted.count(True), 10)
