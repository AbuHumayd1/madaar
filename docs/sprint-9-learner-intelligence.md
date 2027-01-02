# Sprint 9 — Learner intelligence and personalised pathways

## Scope

- Academic pulse for one active learner at a time. Uses currently released objective results, latest released attempt per assessment (up to 100), last ten results and recorded 30-day attendance counts. No unpublished answers, answer keys, integrity flags, private attendance notes or predictions.
- Topic recommendations are descriptive: mark-weighted observations from valid, tenant-matched question rows. At least five valid scored questions and two distinct assessments are required. Less than 60% = revise first, 60–79.99% = keep practising, 80% or above = strong evidence. Unanswered questions count as zero; invalid records are excluded. Missing topics are not inferred. Combined assessments use individual question subject ownership.
- Staff institution administrators (including existing platform-admin context) can search active learners and create support actions. A learner may signal readiness for review; the administrator can complete, return or cancel. Explicit commands, audited state changes, expected-state conflict checks and bounded open plans. No automated high-impact educational decisions.
- Learner views use authenticated candidate identity; staff uses selected tenant context. Teacher access to cross-subject learner profiles is intentionally not expanded. Separate existing learner_intelligence and intervention capability grants are required. Revocation hides actions without deleting history.
- English/Arabic labels, mobile layout; no added vendor, AI model, infrastructure, or changes to exam navigation, grading, existing reports, or pricing.
- Current first release is objective-evidence only. No automatically generated questions or external content, guardian access to support plans, predictive risk classifications, teacher-specific cross-subject delegation, or automatic email/SMS. No claims of curriculum mastery beyond observed evidence. 
- CI: existing PostgreSQL full suite, targeted API regressions, real Chromium staff/student evidence and support plan lifecycle, frontend tests and build. Production traffic is not used for validation.
