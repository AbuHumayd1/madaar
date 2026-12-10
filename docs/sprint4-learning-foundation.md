# Sprint 4A.0 / 4A.1 foundation

This stage adds no learning models, endpoints, pages, migrations or capability grants.

## Subject access

`subjects.access.visible_subjects` is a role/ownership query, not an entitlement
check. Its callers must enforce their existing module entitlements. Teachers see
subjects through active teaching assignments in planned/active sessions with active
teachers, classes and subjects. The subject API, assessment form/question pickers
and subject relation fields share it. Institution subject writes require selected
institution administrator authority; platform authority retains its existing scope.

Existing subject CRUD tests now use an administrator fixture. Teacher denial and
assignment visibility have a separate focused regression module.

## Credential recovery

A tenant administrator cannot reset their own account, a Django staff/superuser
account, or a teacher with any other institution membership (including inactive
memberships). This leaves shared accounts and memberships intact. Existing platform
authority remains available for reviewed global recovery. Ordinary local resets
retain password generation, hashing, cache protection and audit events.

## Learning context

`institutions.learning_context.validate_learning_context` takes an authenticated
actor and explicit academic IDs/objects, re-fetches them, validates tenant and
relationship ownership, and returns an immutable context container. It does not
grant an entitlement or persist anything. Future mutation services must call it
inside their transaction and enforce the relevant capability separately.

Operational context accepts planned/active sessions and active classes/subjects.
Teachers need a matching active assignment; a period-specific assignment cannot
authorise a whole-session operation. Learner context needs a matching active
enrolment and active candidate. A whole-session enrolment can cover a selected
period; a period-specific enrolment requires that period. This is academic
scope/status validation, not a claim that today's date is inside the enrolment.

Closed/inactive historical context requires `historical=True` and administrator
authority. Historical context is for reading history, never authorisation for a
future write. No teacher historical-access policy is enabled. Student self-service
will need a separate ownership service when that scope is approved.

## Manual verification (PowerShell from repository root)

Use a development/test database configuration. Django test creates isolated test
records; do not run migrations or provisioning commands against real accounts.

```powershell
& .\.venv\Scripts\python.exe manage.py test subjects.test_authorization
& .\.venv\Scripts\python.exe manage.py test institutions.test_password_reset_authority
& .\.venv\Scripts\python.exe manage.py test institutions.test_learning_context
& .\.venv\Scripts\python.exe manage.py test institutions.test_teacher_assignment_access institutions.test_teacher_provisioning accounts.test_password_change
& .\.venv\Scripts\python.exe manage.py test subjects.tests institutions.test_academic_core assessments.tests questions.tests
& .\.venv\Scripts\python.exe manage.py check
& .\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run
git diff --check
Push-Location frontend
node --test tests/subjects.test.js tests/institution-core.test.js tests/session-access.test.js
Pop-Location
```

Backend execution in Codex remains blocked by access to the virtual environment's
base interpreter. No backend pass or migration consistency is claimed. Existing
question/assessment teacher fixtures may need legitimate teaching assignments
under the stricter subject relation policy; do not bypass permissions to pass tests.
