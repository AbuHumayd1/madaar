"""Real Chromium smoke test, only on an empty, disposable GitHub CI database."""
import os

URL = "http://localhost:5173"


def guard():
    if (os.environ.get("GITHUB_ACTIONS") != "true"
        or os.environ.get("DJANGO_SETTINGS_MODULE") != "config.settings.postgres_ci"
        or os.environ.get("DATABASE_URL") != "postgresql://madaar_ci:github-ci-only@127.0.0.1:5432/madaar_ci"):
        raise RuntimeError("Only the disposable GitHub PostgreSQL environment is allowed.")


def seed():
    guard()
    from accounts.models import User
    from rest_framework.test import APIClient
    from questions.models import Topic
    from results.services import publish_result
    from .test_advanced import AdvancedReadinessTests
    if User.objects.exists():
        raise RuntimeError("Browser fixture database is not empty.")
    AdvancedReadinessTests.setUpTestData()
    fixture = AdvancedReadinessTests()
    fixture.client = APIClient()
    fixture.setUp()
    topic = Topic.objects.create(institution=fixture.school, subject=fixture.subject, name="Algebra")
    _, a, ao = fixture.mock("Browser Paper A", topic)
    _, b, bo = fixture.mock("Browser Paper B", topic)
    version = fixture.syllabus(topic).data["id"]
    assert fixture.post(f"syllabus/{version}/activation/", {"active": True}).status_code == 200
    for exam, options, correct in [(a, ao, True), (b, bo, False)]:
        publish_result(fixture.grade(exam, options, correct).pk, actor=fixture.admin)
    for kind,name,prompt in (("written","Browser remote essay","Write a paragraph."),("oral","Browser remote recording","Record a short response.")):
        result=fixture.post("supervised/",{"board":"nbais","kind":kind,"name":name,"subject":fixture.subject.pk,"group":fixture.group.pk,
                            "duration_minutes":10,"max_marks":"20.00","rubric":"Local marking rubric.","remote":True,"prompt":prompt})
        assert result.status_code==201,result.data


def signed_in(browser, email, viewport):
    ctx = browser.new_context(viewport=viewport, locale="en-US")
    response = ctx.request.get(URL + "/api/v1/auth/csrf/")
    assert response.ok, response.status
    response = ctx.request.post(URL + "/api/v1/auth/login/", data={"email": email, "password": "Safe-pass-8392"},
                                headers={"X-CSRFToken": response.json()["csrfToken"], "Origin": URL})
    assert response.ok, (response.status, response.text())
    return ctx


def run():
    guard()
    from playwright.sync_api import sync_playwright, expect
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(args=['--use-fake-device-for-media-stream','--use-fake-ui-for-media-stream'])
        staff = signed_in(browser, "admin-mark@example.test", {"width": 1366, "height": 900})
        page = staff.new_page()
        page.goto(URL + "/app/exam-readiness")
        expect(page.get_by_role("heading", name="External Exam Readiness")).to_be_visible(timeout=20000)
        page.get_by_role("button", name="Official syllabuses", exact=True).click()
        page.get_by_label("Find a subject").fill("Arabic")
        expect(page.get_by_text("Arabic", exact=True)).to_be_visible()
        expect(page.get_by_role("link", name="Open catalogue")).to_have_attribute("href","https://ibass.jamb.gov.ng/e-syllabus")
        page.get_by_role("button", name="View topics").click()
        page.get_by_label("Find a topic").fill("Translation")
        expect(page.get_by_text("Translation between Arabic and English", exact=False)).to_be_visible()
        page.get_by_role("combobox", name="Examination board", exact=True).select_option("nbais")
        expect(page.get_by_text("SAISSCE", exact=True)).to_be_visible()
        expect(page.get_by_text("Tahfeez", exact=True)).to_be_visible()
        expect(page.get_by_text("Science stream", exact=True)).to_be_visible()
        expect(page.get_by_text("Objective practice only", exact=False)).to_be_visible()
        page.get_by_text("2024 timetable · historical subject list", exact=True).click()
        expect(page.get_by_text("Past schedule only.", exact=False)).to_be_visible()
        expect(page.get_by_text("Qur'anic Studies", exact=False)).to_be_visible()
        expect(page.get_by_role("link", name="Open 2024 timetable")).to_have_attribute("href","https://www.nbais.com.ng/june-july-2024-examination-table")
        page.get_by_role("button", name="Syllabus", exact=True).click()
        page.get_by_role("button", name="New edition", exact=True).click()
        page.get_by_role("combobox", name="Examination board", exact=True).select_option("nbais")
        page.get_by_label("Institution subject").select_option(label="Maths")
        page.get_by_label("Use 2024 provisional reference").select_option("Mathematics")
        expect(page.get_by_label("Edition / local revision")).to_have_value("NBAIS 2024 · provisional Mathematics")
        expect(page.get_by_label("I checked every outline item against the complete authorized edition.")).to_be_disabled()
        page.get_by_role("button", name="Use existing local topics").click()
        expect(page.get_by_label("Outline label").first).to_have_value("Algebra")
        expect(page.get_by_role("button", name="Save edition")).to_be_disabled()
        page.get_by_role("button", name="Cancel", exact=True).click()
        page.get_by_role("button", name="New edition", exact=True).click()
        page.get_by_label("Source topic map").select_option(label="Mathematics", timeout=15000)
        page.get_by_role("button", name="Use outline").click()
        expect(page.get_by_label("Outline label").first).to_have_value("Number bases")
        expect(page.get_by_role("button", name="Save edition")).to_be_disabled()
        page.get_by_text("Import a complete outline", exact=True).click()
        page.get_by_label("Paste authorized topic list", exact=False).fill("Algebra\nGeometry")
        page.on("dialog", lambda dialog: dialog.accept())
        page.get_by_role("button", name="Import topics").click()
        expect(page.get_by_label("Outline label").first).to_have_value("Algebra")
        expect(page.get_by_role("button", name="Save edition")).to_be_disabled()
        page.get_by_role("button", name="Cancel", exact=True).click()
        page.get_by_role("button", name="View mapping").click()
        page.get_by_role("button", name="View coverage").click()
        expect(page.get_by_role("heading", name="Institution coverage")).to_be_visible()
        expect(page.get_by_text("2 approved · 2 attached · 1 learners with evidence", exact=True)).to_be_visible()
        page.get_by_role("button", name="Format check", exact=True).click()
        page.get_by_text("NECO combined paper schedules", exact=True).click()
        page.get_by_label("Subject schedule").select_option("neco-session-physics")
        expect(page.get_by_text("Objective and written papers (combined) · 180 minutes total")).to_be_visible()
        page.get_by_label("Reference paper").select_option("jamb-other")
        page.get_by_label("Registered mock").select_option(label="Browser Paper A · Maths")
        page.get_by_role("button", name="Check format", exact=True).click()
        expect(page.get_by_text("Known fields only; not official equivalence.")).to_be_visible()
        expect(page.get_by_text("Review", exact=True).first).to_be_visible()
        page.get_by_role("button", name="Supervised papers", exact=True).click()
        page.get_by_role("button", name="New paper", exact=True).click()
        form=page.locator("form").filter(has=page.get_by_role("heading", name="New supervised paper"))
        form.get_by_label("Examination board").select_option("nbais")
        form.get_by_label("Paper type").select_option("oral")
        form.get_by_label("Paper name").fill("Browser oral paper")
        form.get_by_role("combobox", name="Subject", exact=True).select_option(label="Maths")
        form.get_by_label("Class or group").select_option(label="Preparation class")
        form.get_by_label("Duration (minutes)").fill("10")
        form.get_by_label("Maximum marks").fill("20")
        form.get_by_label("Marking rubric (staff only)").fill("Local rubric for the supervised paper.")
        form.get_by_role("button", name="Create paper").click()
        expect(page.get_by_text("Browser oral paper", exact=True)).to_be_visible()
        examiner=signed_in(browser, "examiner-mark@example.test", {"width":1366,"height":900})
        mark_page=examiner.new_page()
        mark_page.goto(URL+"/app/exam-readiness")
        expect(mark_page.get_by_role("heading", name="External Exam Readiness")).to_be_visible(timeout=20000)
        mark_page.get_by_role("button", name="Supervised papers", exact=True).click()
        mark_page.locator(".readiness-row").filter(has_text="Browser oral paper").get_by_role("button", name="Mark papers", exact=True).click()
        mark_page.get_by_label("Marks /", exact=False).fill("15.25")
        mark_page.get_by_label("Feedback").fill("Keep practising.")
        mark_page.get_by_role("button", name="Save mark").click()
        expect(mark_page.get_by_text("Awaiting release", exact=True)).to_be_visible()
        examiner.close()
        page.locator(".readiness-row").filter(has_text="Browser oral paper").get_by_role("button", name="Mark papers", exact=True).click()
        page.get_by_role("button", name="Release", exact=True).click()
        expect(page.get_by_text("Released", exact=True)).to_be_visible()
        staff.close()
        learner = signed_in(browser, "student-mark@example.test", {"width": 390, "height": 844})
        page = learner.new_page()
        page.goto(URL + "/student/exam-readiness")
        expect(page.get_by_role("heading", name="Exam Readiness", exact=True)).to_be_visible(timeout=20000)
        page.get_by_role("button", name="Official syllabuses", exact=True).click()
        page.get_by_label("Find a subject").fill("Mathematics")
        expect(page.get_by_role("link", name="Open PDF")).to_be_visible()
        page.get_by_role("button", name="View topics").click()
        page.get_by_label("Find a topic").fill("Probability")
        expect(page.get_by_text("Probability", exact=False)).to_be_visible()
        page.get_by_role("combobox", name="Examination board", exact=True).select_option("nbais")
        expect(page.get_by_text("Tahfeez", exact=True)).to_be_visible()
        page.get_by_text("2024 timetable · historical subject list", exact=True).click()
        expect(page.get_by_text("Past schedule only.", exact=False)).to_be_visible()
        page.get_by_role("button", name="Syllabus", exact=True).click()
        page.get_by_role("button", name="Review evidence").click()
        expect(page.get_by_text("Keep this topic fresh with spaced practice.")).to_be_visible()
        expect(page.get_by_text("Ask your teacher to map this topic.")).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"), "Mobile page overflows"
        page.get_by_role("button", name="Supervised papers", exact=True).click()
        expect(page.get_by_text("Browser oral paper", exact=True)).to_be_visible()
        expect(page.get_by_text("15.25 / 20.00", exact=True)).to_be_visible()
        expect(page.get_by_text("Keep practising.", exact=True)).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"), "Mobile supervised results overflow"
        denied = learner.request.get(URL + "/api/v1/exam-readiness/formats/")
        assert denied.status in (403, 404)
        page.get_by_role("button", name="Online papers", exact=True).click()
        page.locator(".readiness-row").filter(has_text="Browser remote essay").get_by_role("button", name="Open", exact=True).click()
        expect(page.get_by_text("Write a paragraph.", exact=True)).not_to_be_visible()
        page.get_by_role("button", name="Start paper", exact=True).click()
        expect(page.get_by_text("Write a paragraph.", exact=True)).to_be_visible()
        page.get_by_label("Your essay").fill("A saved browser essay.")
        expect(page.get_by_text("Draft saved", exact=True)).to_be_visible(timeout=10000)
        page.get_by_role("button", name="Close", exact=True).click()
        page.locator(".readiness-row").filter(has_text="Browser remote essay").get_by_role("button", name="Resume", exact=True).click()
        expect(page.get_by_label("Your essay")).to_have_value("A saved browser essay.")
        page.get_by_role("button", name="Submit final answer", exact=True).click()
        expect(page.get_by_text("Submitted. Your examiner will review your answer.", exact=True)).to_be_visible()
        page.get_by_role("button", name="Close", exact=True).click()
        page.locator(".readiness-row").filter(has_text="Browser remote recording").get_by_role("button", name="Open", exact=True).click()
        page.get_by_role("button", name="Start paper", exact=True).click()
        expect(page.get_by_text("Record a short response.", exact=True)).to_be_visible()
        page.get_by_role("button", name="Record", exact=True).click()
        expect(page.get_by_role("button", name="Stop recording", exact=True)).to_be_visible()
        page.wait_for_timeout(1000)  # Capture actual fake-device audio in Chromium.
        page.get_by_role("button", name="Stop recording", exact=True).click()
        expect(page.locator("audio")).to_be_visible()
        page.get_by_role("button", name="Submit final answer", exact=True).click()
        expect(page.get_by_text("Submitted. Your examiner will review your answer.", exact=True)).to_be_visible()
        learner.close()
        reviewer=signed_in(browser,"examiner-mark@example.test",{"width":1366,"height":900})
        page=reviewer.new_page()
        page.goto(URL+"/app/exam-readiness")
        expect(page.get_by_role("heading", name="External Exam Readiness")).to_be_visible(timeout=20000)
        page.get_by_role("button", name="Supervised papers", exact=True).click()
        page.locator(".readiness-row").filter(has_text="Browser remote recording").get_by_role("button", name="Mark papers", exact=True).click()
        page.get_by_role("button", name="Review evidence", exact=True).click()
        page.get_by_role("button", name="Load recording", exact=True).click()
        expect(page.locator("audio")).to_be_visible()
        reviewer.close()
        browser.close()
    print("PASS: real Chromium staff starter map, coverage and format checks; mobile learner revision and role isolation.")


if __name__ == "__main__":
    run()
