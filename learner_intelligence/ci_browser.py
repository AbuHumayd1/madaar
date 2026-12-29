"""Browser validation using the existing disposable CI readiness fixture."""
from exam_readiness.ci_browser import guard, signed_in, URL


def seed():
    guard()
    from accounts.models import User
    school = User.objects.get(email="admin-mark@example.test").institution_memberships.get(role="institution_admin").institution
    school.capability_grants = {**school.capability_grants, "learner_intelligence": True, "intervention": True}
    school.save(update_fields=["capability_grants"])


def run():
    guard()
    from playwright.sync_api import sync_playwright, expect
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        staff = signed_in(browser, "admin-mark@example.test", {"width":1366,"height":900})
        admin = staff.new_page()
        admin.goto(URL+"/app/learner-intelligence")
        expect(admin.get_by_role("heading",name="Learner intelligence",exact=True)).to_be_visible(timeout=20000)
        admin.get_by_label("Find learner").fill("M-001")
        admin.get_by_role("button",name="Ada Learner M-001").click(timeout=20000)
        expect(admin.get_by_role("heading",name="Learning focus")).to_be_visible(timeout=20000)
        expect(admin.get_by_text("Algebra",exact=True)).to_be_visible()
        expect(admin.get_by_text("More evidence needed",exact=True)).to_be_visible()
        admin.get_by_label("Learning action").fill("Revise algebra equations")
        admin.get_by_label("Instructions (optional)").fill("Try five practice questions.")
        admin.get_by_role("button",name="Assign action").click()
        expect(admin.get_by_text("Revise algebra equations",exact=True)).to_be_visible(timeout=20000)
        student=signed_in(browser,"student-mark@example.test",{"width":390,"height":844})
        page=student.new_page()
        page.goto(URL+"/student/learning")
        expect(page.get_by_role("heading",name="My learning",exact=True)).to_be_visible(timeout=20000)
        expect(page.get_by_text("Revise algebra equations",exact=True)).to_be_visible(timeout=20000)
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"),"Mobile learning overflow"
        page.get_by_role("button",name="Ready for review",exact=True).click()
        expect(page.get_by_text("Ready for review",exact=True)).to_be_visible()
        admin.get_by_role("button",name="Refresh",exact=True).click()
        admin.get_by_role("button",name="Confirm complete",exact=True).click(timeout=20000)
        expect(admin.get_by_text("Completed",exact=True)).to_be_visible()
        page.get_by_role("button",name="Refresh",exact=True).click()
        expect(page.get_by_text("Completed",exact=True)).to_be_visible(timeout=20000)
        browser.close()
    print("Learner intelligence Chromium evidence, mobile pathway, review and completion passed.")


if __name__ == "__main__":
    run()
