"""Real browser check in the existing disposable CI server only."""
from exam_readiness.ci_browser import guard, signed_in, URL


def seed():
    guard()
    from accounts.models import User
    from institutions.models import Institution
    from candidates.models import Candidate
    actor=User.objects.get(email="admin-mark@example.test")
    membership=actor.institution_memberships.filter(role="institution_admin").first()
    assert membership
    school=membership.institution
    school.capability_grants={**school.capability_grants, "parent_portal":True}
    school.save(update_fields=["capability_grants"])
    Candidate.objects.create(institution=school, candidate_id="GUARDIAN-CI", first_name="GuardianCI", last_name="Learner")


def run():
    guard()
    from playwright.sync_api import sync_playwright, expect
    with sync_playwright() as playwright:
        browser=playwright.chromium.launch()
        staff=signed_in(browser,"admin-mark@example.test",{"width":1366,"height":900})
        admin=staff.new_page()
        admin.goto(URL+"/app/guardians")
        expect(admin.get_by_role("heading",name="Guardians",exact=True)).to_be_visible(timeout=20000)
        admin.get_by_label("Find learner").fill("GUARDIAN-CI")
        admin.get_by_label("Learner",exact=True).select_option(label="GuardianCI Learner · GUARDIAN-CI",timeout=20000)
        admin.get_by_label("Guardian email").fill("guardian-ci@example.test")
        admin.get_by_role("button",name="Create invitation").click()
        expect(admin.get_by_role("heading",name="Invitation created")).to_be_visible()
        code=admin.get_by_label("Invitation code").input_value()
        assert len(code)>32
        parent=browser.new_context(viewport={"width":390,"height":844},locale="en-US")
        page=parent.new_page()
        page.goto(URL+"/guardian/join")
        page.get_by_role("button",name="Create guardian account").click()
        page.get_by_label("Email",exact=True).fill("guardian-ci@example.test")
        page.get_by_label("First name").fill("Browser")
        page.get_by_label("Last name").fill("Guardian")
        page.get_by_label("Password",exact=True).fill("Safe-pass-8392")
        page.get_by_label("Confirm password").fill("Safe-pass-8392")
        page.get_by_label("Invitation code").fill(code)
        page.get_by_role("button",name="Accept invitation").click()
        expect(page.get_by_text("Invitation accepted.",exact=False)).to_be_visible(timeout=20000)
        page.get_by_role("link",name="Sign in",exact=True).last.click()
        page.get_by_label("Email address").fill("guardian-ci@example.test")
        page.get_by_label("Password",exact=True).fill("Safe-pass-8392")
        page.get_by_role("button",name="Sign In",exact=True).click()
        expect(page.get_by_role("heading",name="My learners")).to_be_visible(timeout=20000)
        expect(page.get_by_text("GuardianCI Learner",exact=True)).to_be_visible()
        page.get_by_label("Message",exact=True).fill("Hello from a guardian.")
        page.get_by_role("button",name="Send",exact=True).click()
        expect(page.get_by_text("Hello from a guardian.",exact=True)).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"),"Mobile guardian overflow"
        admin.reload()
        expect(admin.get_by_text("guardian-ci@example.test · active",exact=True)).to_be_visible(timeout=20000)
        admin.get_by_role("button",name="Messages",exact=True).click()
        expect(admin.get_by_text("Hello from a guardian.",exact=True)).to_be_visible()
        admin.get_by_label("Message",exact=True).fill("Reply from school.")
        admin.get_by_role("button",name="Send",exact=True).click()
        expect(admin.get_by_text("Reply from school.",exact=True)).to_be_visible()
        page.reload()
        expect(page.get_by_text("Reply from school.",exact=True)).to_be_visible(timeout=20000)
        admin.on("dialog",lambda dialog:dialog.accept())
        admin.get_by_role("button",name="Revoke",exact=True).click()
        expect(admin.get_by_text("guardian-ci@example.test · revoked",exact=True)).to_be_visible()
        page.reload()
        expect(page.get_by_text("No linked learners.",exact=False)).to_be_visible(timeout=20000)
        assert len(parent.request.get(URL+"/api/v1/guardians/my/").json())==0
        parent.close();staff.close();browser.close()
    print("Guardian Chromium invitation, sign-in, messaging, mobile layout and revocation passed.")


if __name__ == "__main__":
    run()
