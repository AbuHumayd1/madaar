# Sprint 4: baseline and first curriculum slice

## Scope and baseline

The current dirty checkout was inspected rather than replaced. The user's reported
foundation test passes are historical evidence, not a current automated run here.
Attendance/timetables already exist in academic_operations and the React staff
routes. Candidate, enrolment and group models remain the learner identity/context
foundation; no duplicate attendance or student-registration system was added.

Existing question-bank reads and topic relations are institution-wide while subject
selection is assignment-scoped. The prior characterisation tests preserve evidence
of that distinction. This slice does not change CBT/question-bank policy. New
curriculum collections/details use a narrower rule: only published versions linked
to a class/session/period covered by the teacher's active assignment are visible.
An examiner role alone grants no curriculum access. Admins retain tenant oversight,
including historical versions; teachers cannot see closed-session allocations.

No configured AI note-generation service was found in the inspected source. Private
question storage provides a useful pattern, but QuestionMedia is not a general
learning attachment owner. Requirements include reportlab and python-docx, but no
PPTX authoring dependency. No file conversion or AI generation is claimed.

## Implemented backend slice (not runtime verified)

teaching_learning contains CurriculumVersion, CurriculumObjective and
CurriculumAllocation, with a new additive migration. Academic models remain in
their existing apps. Objectives reuse Subject/Topic rather than duplicating topics.
Framework identity is a version family; revisions are explicit and not destructive.
Publication snapshots topic labels, and published objective text is immutable.
An old class link never silently changes to a newer revision.

All endpoints require authenticated institution selection and both role authority
and the existing curriculum capability. No plan capability defaults or grants were
changed. Legacy and managed-exam access continue to fail closed under existing rules.
Only explicit, existing operator entitlement configuration can make access available.

API under /api/v1/teaching-learning/:

- GET/POST curriculum/: paginated visible versions / admin draft creation.
- GET/PUT curriculum/<id>/: read / replace draft title and objective list. Subject
  stays fixed. PUT uses the complete creation payload.
- POST curriculum/<id>/publish/: publish a nonempty valid draft, empty body.
- POST curriculum/<id>/revise/: copy published content into a new editable draft.
- GET/POST class-curriculum/: visible links / admin link of published content to an
  open session, active group, optional matching period.
- GET class-curriculum/<id>/: authorised detail.

Creation payload example:

```json
{"title":"Science","subject":12,"objectives":[{"code":"SCI-1","title":"Describe plants","description":"Identify plant parts.","topic":21,"position":1}]}
```

Class link payload: curriculum, session, group IDs and optional period ID. Ownership,
publication state, revision number and publication timestamps cannot be supplied.
Draft edits replace objectives atomically. No delete API, attachment upload,
learner endpoint or curriculum import format is exposed. Bulk model writes are
blocked to protect publication history. Writes append metadata-only audit events.

## Deliberate boundaries and next sequence

Stage 1 audit/policy baseline: implemented through static inspection. Existing
question-bank policy remains a separately reviewed boundary.
Stage 2: partially implemented (this structured curriculum slice only).
Stages 3–5: not started in this change. Existing attendance is reused, not new work.
Stage 6: partially implemented (backend tests added; execution pending).

Next: run isolated tests and migration consistency against SQLite and the normal
MySQL test environment; review this slice. Then add scheme/lesson planning and
delivery against curriculum objectives, followed by private assets, coursework,
teacher UI, presentations, and learner UI. AI generation depends on an approved
provider, institution configuration, costs and entitlements. Teacher registration
authority, upload scanning/retention and coursework revision/deadline policies need
explicit boundaries before those workflows are implemented.

This is not a claim that the sprint or a teacher-facing journey is complete. No
frontend controls, nonfunctional buttons or new default entitlements were added.

## Manual verification (PowerShell, repository root)

Python execution is known to be restricted in Codex; it was not retried. Migration
was written explicitly and must pass Django migration-state verification before use.

```powershell
& .\.venv\Scripts\python.exe manage.py check --settings=institutions.test_settings
& .\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run --settings=institutions.test_settings
& .\.venv\Scripts\python.exe manage.py test teaching_learning --settings=institutions.test_settings -v 2
& .\.venv\Scripts\python.exe manage.py test subjects.test_authorization assessments.tests questions.tests --settings=institutions.test_settings -v 2
& .\.venv\Scripts\python.exe manage.py test subjects.tests institutions.test_academic_core institutions.test_learning_context institutions.test_password_reset_authority --settings=institutions.test_settings -v 2
& .\.venv\Scripts\python.exe manage.py test academic_operations attempts results --settings=institutions.test_settings -v 2
& .\.venv\Scripts\python.exe manage.py test teaching_learning -v 2
& .\.venv\Scripts\python.exe manage.py migrate --plan
git diff --check
Push-Location frontend
node --test tests/subjects.test.js tests/institution-core.test.js tests/session-access.test.js tests/academic-operations.test.js tests/workspace-dashboard.test.js
Pop-Location
```

The first test commands use the existing in-memory settings, never the real account
database. The final backend test uses the configured isolated test database for
MySQL semantics. migrate --plan is inspection only; no migration was applied here.
