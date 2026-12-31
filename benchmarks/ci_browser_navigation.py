"""Real Chromium clicks in disposable CI, not synthetic cache lookup timing."""
import json
import math
import os
from pathlib import Path

from playwright.sync_api import sync_playwright

URL = "http://127.0.0.1:5173"
MANIFEST = Path("benchmarks/.capacity/quick_exam_10.json")


def main():
    if (os.getenv("GITHUB_ACTIONS") != "true"
        or os.getenv("GITHUB_REPOSITORY", "").casefold() != "abuhumayd1/madaar"
        or os.getenv("DJANGO_SETTINGS_MODULE") != "benchmarks.ci_capacity_settings"):
        raise SystemExit("Disposable CI only")
    credential = json.loads(MANIFEST.read_text())[0]
    timings = []
    http_failures = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        context = browser.new_context(viewport={"width": 1280, "height": 900})
        page = context.new_page()
        # Track status only, not credentials, question content or cookies.
        page.on("response", lambda response: http_failures.append(response.status)
                if "/api/v1/quick-exam/" in response.url and response.status >= 400 else None)
        try:
            page.goto(URL + "/take-exam")
            page.locator("#quick-code").fill(credential["exam_code"])
            page.locator("#quick-candidate").fill(credential["candidate_id"])
            page.locator("#quick-pin").fill(credential["pin"])
            page.get_by_role("button", name="Continue", exact=True).click()
            page.get_by_role("button", name="Start examination", exact=True).click()
            page.locator(".question-renderer").wait_for()
            page.locator(".question-renderer input").first.check()
            page.get_by_text("All changes saved", exact=True).first.wait_for()
            # Measure actual DOM change and whether the question renderer ever
            # disappears. Use normal reading dwell; no mocked/fake responses.
            for direction in ["Next"] * 12 + ["Previous"] * 12:
                page.wait_for_timeout(750)
                page.evaluate("""direction => { window.__navigationMeasurement = new Promise((resolve, reject) => {
                    const card = document.querySelector('.exam-question-card')
                    const before = card.querySelector('.question-renderer input').name
                    const button = [...card.querySelectorAll('.exam-question-card__footer button')]
                      .find(button => button.textContent.trim() === direction)
                    if (!button || button.disabled) return reject(new Error('Navigation unavailable'))
                    let started = 0
                    button.addEventListener('click', () => { started = performance.now() }, {once: true, capture: true})
                    let loading = false
                    const observer = new MutationObserver(() => {
                      const input = card.querySelector('.question-renderer input')
                      if (!input) loading = true
                      if (started && input && input.name !== before) {
                        observer.disconnect()
                        clearTimeout(timeout)
                        requestAnimationFrame(() => resolve({ms: performance.now() - started, loading}))
                      }
                    })
                    const timeout = setTimeout(() => { observer.disconnect(); reject(new Error('Navigation timed out')) }, 5000)
                    observer.observe(card, {childList: true, subtree: true, attributes: true})
                }) }""", direction)
                page.locator('.exam-question-card__footer').get_by_role('button', name=direction, exact=True).click()
                timings.append(page.evaluate('window.__navigationMeasurement'))
            assert page.locator(".question-renderer input").first.is_checked(), "answer not restored on Previous"
            assert not http_failures, "unexpected examination HTTP failure"
            ordered = sorted(row["ms"] for row in timings)
            p95 = ordered[math.ceil(len(ordered) * .95)-1]
            print(json.dumps({"browser": "chromium", "scope": "real loopback HTTP and rendered DOM",
                              "navigation_samples": len(ordered), "p50_ms": ordered[len(ordered)//2],
                              "p95_ms": p95, "max_ms": ordered[-1],
                              "loading_transitions": sum(row["loading"] for row in timings),
                              "answer_restored": True, "http_failures": len(http_failures)}), flush=True)
            assert p95 <= 1000, "browser navigation p95 gate"
            assert not any(row["loading"] for row in timings), "unexpected loading during normal adjacent navigation"
        finally:
            context.close()
            browser.close()


if __name__ == "__main__":
    main()
