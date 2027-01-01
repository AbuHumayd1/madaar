"""Real Chromium and signed partner traffic, only on disposable CI PostgreSQL."""
import hashlib
import hmac
import json
import os
import sys
import time
from pathlib import Path
from exam_readiness.ci_browser import guard, URL

FIXTURE = Path("/tmp/madaar-shared-hall-browser.json")
KEY = "isolated-ci-shared-hall-browser-key-not-production"


def seed():
    guard()
    import django
    django.setup()
    from .test_papers import TeacherPaperTests
    TeacherPaperTests.setUpTestData()
    fixture = TeacherPaperTests()
    fixture.setUp()
    response = fixture.send("paper", paper={**fixture.paper, "title": "DIC shared hall browser exam",
                                          "questions": [{"text": "Which number is two?", "options": ["Two", "Three"], "answers": [0]}]})
    assert response.status_code == 200, response.data
    exam = response.data["exam"]
    FIXTURE.write_text(json.dumps({
        "exam": exam,
        "MADAAR_PORTALS": json.dumps({"dic": {"key": KEY, "institution": fixture.school.pk,
                                              "admin": fixture.admin.pk, "exams": []}}),
        "MADAAR_PORTAL_CATALOGUES": json.dumps({"dic": {"institution": fixture.school.pk, "first_exam": exam}}),
    }))
    fixture.doCleanups()


def run():
    guard()
    from playwright.sync_api import sync_playwright, expect
    fixture = json.loads(FIXTURE.read_text())
    exam = fixture["exam"]
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        admin = browser.new_context()
        def send_response(action, **kwargs):
            body = json.dumps({"action": action, "exam": exam, **kwargs}, separators=(",", ":")).encode()
            stamp = str(int(time.time()))
            signature = hmac.new(KEY.encode(), f"portal-v1.dic.{stamp}.".encode()+body, hashlib.sha256).hexdigest()
            response = admin.request.post(URL+"/api/v1/quick-exam/portal/", data=body,
                headers={"Content-Type": "application/json", "X-Time": stamp, "X-Portal": "dic", "X-Signature": signature})
            return response
        def send(action, **kwargs):
            response = send_response(action, **kwargs)
            assert response.ok, (response.status, action)
            return response.json()
        code = send("hall_code", operation="open", officer=42)["hall_code"]
        invalid = "00000" if code != "00000" else "00001"
        for width, theme, subject in ((1366, "light", "a"*64), (390, "dark", "b"*64)):
            context = browser.new_context(viewport={"width": width, "height": 900}, color_scheme="dark" if theme=="light" else "light")
            context.add_init_script(f'localStorage.setItem("madaar.theme", "{ "dark" if theme=="light" else "light" }")')
            ticket = send("enter", subject=subject, name="Synthetic Candidate", shared_hall=True)["ticket"]
            page = context.new_page()
            page.goto(URL+f"/take-exam/portal?theme={theme}#{ticket}")
            field = page.get_by_label("Hall code", exact=True)
            expect(field).to_be_visible(timeout=20000)
            expect(page.get_by_role("heading", name="DIC shared hall browser exam")).to_be_visible()
            expect(page.get_by_text("Synthetic Candidate", exact=True)).to_be_visible()
            expect(page.locator("html")).to_have_attribute("data-theme", theme)
            assert code not in page.locator("body").inner_text()
            assert not page.get_by_text("Show this screen", exact=False).count()
            assert "ticket" not in page.url and "#" not in page.url
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")
            field.fill(invalid)
            page.get_by_role("button", name="Start exam", exact=True).click()
            expect(page.get_by_role("alert", name="")).to_contain_text("Incorrect hall code")
            expect(field).to_be_visible()
            field.fill(code)
            page.get_by_role("button", name="Start exam", exact=True).click()
            expect(page.get_by_role("timer")).to_be_visible(timeout=20000)
            expect(page.get_by_text("Which number is two?", exact=True)).to_be_visible()
            expect(page.locator("html")).to_have_attribute("data-theme", theme)
            print(f"PASS {width}px {theme}: real signed entry, hidden code, same announced code, wrong-code recovery and examination timer")
            context.close()
        # The new public entry page is exercised against real signed Madaar HTTP
        # and PostgreSQL. The Dawana endpoint is a test-only transport stand-in:
        # the actual public controller and eligibility are tested in Dawana CI.
        endpoint = "https://dawana-islamic-foundation-web-app-1.onrender.com/api/v1/dic/exam-only-entry/"
        for width, camper_id, subject in ((1366, "DIC-2026-AAAAAAAAAA", "c"*64),
                                          (390, "DIC-2026-BBBBBBBBBB", "d"*64)):
            context = browser.new_context(viewport={"width": width, "height": 844})
            posts = []
            def bridge(route):
                headers = {"Access-Control-Allow-Origin": URL,
                           "Access-Control-Allow-Methods": "POST, OPTIONS",
                           "Access-Control-Allow-Headers": "content-type",
                           "Cache-Control": "no-store"}
                if route.request.method == "OPTIONS":
                    route.fulfill(status=204, headers=headers)
                    return
                assert route.request.method == "POST"
                assert not route.request.headers.get("cookie")
                data = route.request.post_data_json
                assert set(data) == {"exam", "camper_id", "hall_code"}
                assert data["exam"] == exam and data["camper_id"] == camper_id
                posts.append(data)
                response = send_response("exam_only_enter", subject=subject, name="Exam Only Candidate",
                                         hall_code=data["hall_code"])
                if response.ok:
                    body = response.json()
                else:
                    body = {"detail": "Check your camper ID and hall code."}
                route.fulfill(status=response.status, json=body, headers=headers)
            context.route(endpoint, bridge)
            page = context.new_page()
            page.goto(URL+f"/take-exam/dic?exam={exam}")
            field = page.get_by_label("Camper ID", exact=True)
            expect(field).to_be_visible(timeout=20000)
            assert not page.get_by_text("Access PIN", exact=True).count()
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")
            field.fill(camper_id)
            page.get_by_label("Hall code", exact=True).fill(invalid)
            page.get_by_role("button", name="Start exam", exact=True).click()
            expect(page.get_by_role("alert")).to_contain_text("Check your camper ID and hall code.")
            page.get_by_label("Hall code", exact=True).fill(code)
            page.get_by_role("button", name="Start exam", exact=True).click()
            expect(page.get_by_role("timer")).to_be_visible(timeout=20000)
            expect(page.get_by_text("Which number is two?", exact=True)).to_be_visible()
            assert "/take-exam/attempt/" in page.url and "#" not in page.url
            assert len(posts) == 2 and posts[-1]["hall_code"] == code
            assert not page.evaluate("""([id, code]) => [localStorage, sessionStorage].some(
                storage => Object.values(storage).some(value => value === id || value === code))""",
                [camper_id, code])
            print(f"PASS {width}px: public two-field sign-in, zero cookies, wrong code rejected, one-tap start with real signed API")
            context.close()
        send("hall_code", operation="close", officer=42)
        admin.close()
        browser.close()


if __name__ == "__main__":
    {"seed": seed, "run": run}[sys.argv[1]]()
