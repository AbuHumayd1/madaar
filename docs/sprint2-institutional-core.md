# Sprint 2 institutional core

This slice reuses Institution, InstitutionMembership, Candidate, Group and Subject.
It does not change exam eligibility, attempt processing, grading or result calculations.

## Targeted audit and decisions

- Existing staff, classes and settings routes were placeholders. Institution profile
  updates and existing-account membership management already had tenant/role checks.
- Group.academic_session is a legacy free-text label, not an academic-session entity.
  It remains unchanged for compatibility. Structured academic history now references
  AcademicSession and optional AcademicPeriod, using existing Group IDs.
- AcademicSession and AcademicPeriod accept institution-defined names. A nullable
  unique current pointer avoids relying on conditional unique indexes on MySQL.
  Current selection serializes on the institution row and appends an audit event.
- Enrolment retains candidate, session, optional period, class and date/status history.
  Placements cannot overlap; close an existing placement before a transfer. Closed
  placements and their relationship identities cannot be rewritten through this API.
  Session/period dates are fixed once enrolment history references them.
- TeachingAssignment links an existing active teacher membership, institution-owned
  subject, class and session, optionally a period. Its identity is fixed; deactivate
  and create a new assignment when relationships change. The period key gives
  duplicate protection even when the optional period is null on MySQL.
- Staff job titles and departments are descriptive membership metadata. A Head of
  Department title does not grant institution-admin authority. No new role or identity
  system, HR workflow, account invitation or password handling was introduced.
- New academic APIs use explicit authorized institution context, scope related-field
  querysets, reject tenant injection and allow writes only to institution/platform
  administrators. Existing managed-exam workspace restrictions remain applicable.
- The legacy `/api/v1/groups/` endpoint uses the same selected context and admin-only
  writes, so it cannot bypass the new class-management permissions. Deletion of a
  class with academic history returns a controlled validation error; deactivate it.
- Configuration and history use PROTECT relationships and no DELETE API. The seven
  setup checks are available inside Settings and in a compact dashboard summary.
- Academic enrolment does not automatically change legacy examination group
  eligibility. Examination access remains governed by the existing assessment engine.

## Endpoints

`/api/v1/institution-core/{sessions,periods,classes,staff,assignments,enrolments}/`
support GET, POST and detail PATCH. Sessions and periods also expose detail
`set-current/` POST actions. `setup/` and `setup/options_data/` are admin-only GETs.
Enrolment GET supports candidate, session and group filters. Settings uses the
existing `/api/v1/institutions/{id}/` GET/PATCH profile endpoint.

## Local verification (repository root)

The institutional core and related membership/workspace regression tests pass:
**91 tests**, including **17 new institutional-core tests**. All migrations apply
successfully to the isolated in-memory SQLite test database, and the migration
consistency check reports **No changes detected**. The development database has not
been migrated. The frontend's 10 new core tests and full frontend suite also pass.

Run these checks locally before applying migrations or accepting the backend:

```powershell
.\.venv\Scripts\python.exe manage.py check --settings=institutions.test_settings
.\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run --settings=institutions.test_settings
.\.venv\Scripts\python.exe manage.py test institutions.test_academic_core tenants.test_phase6 groups.tests accounts.test_workspace_context --settings=institutions.test_settings
```

Migration files:

- institutions/migrations/0003_institutional_core.py
- tenants/migrations/0003_staff_metadata.py
- audit/migrations/0005_institution_core_event.py

After the checks pass, the project owner applies them against the intended local DB:

```powershell
.\.venv\Scripts\python.exe manage.py migrate --settings=config.settings.development
```

Also verify on the project's MySQL environment before production acceptance; this
session did not execute MySQL concurrency/integrity tests. Do not deploy from this slice.

The broader `tenants.test_security` suite includes an existing expectation in
`test_second_submission_returns_existing_terminal_state` that a Result already exists
after resubmitting a terminal attempt. The current asynchronous grading implementation
defers marking until after commit, so this test fails in the isolated APITestCase
transaction. That test and the attempt/grading/result implementations are unchanged.

## Manual acceptance

Sign in as an institution administrator and select a full workspace. Check light/dark,
English/Arabic and widths 375px, 768px and desktop.

1. `/app/settings`: profile/contact editing and seven linked setup steps.
2. `/app/academic`: create sessions, reject invalid dates/duplicates, select current.
3. `/app/academic-periods`: add periods within a session, verify ordering, reject
   overlaps, then select a current period after selecting its session.
4. `/app/classes`: create and edit flexible group names/codes; deactivate a group.
5. `/app/subjects`: existing subject management; confirm institution-owned subjects.
6. `/app/staff`: attach an existing active account by email, edit title/department,
   change teacher/examiner access or deactivate. Admin grants are not offered.
7. `/app/teacher-assignments`: assign teacher + subject + class + session/period;
   reject duplicate/foreign relations; deactivate rather than rewrite relationships.
8. `/app/enrolments`: create a placement, search by learner/session/class, close it
   with a dated status, create its successor and confirm both history cards remain.
9. Switch institution during loading/saving; previous records must not reappear.
   As teacher/examiner, Classes is read-only and admin routes remain guarded.
10. Check validation errors preserve form values, keyboard focus, touch controls,
    long names and single-column forms/cards on narrow screens.

No later-day attendance, timetable, curriculum, report-card, finance, messaging,
guardian, intelligence or exam-alignment functionality is included.

## Institutional workspace UX acceptance pass

The frontend shell groups implemented routes into Home, People, Academics,
Assessment, Insights and Administration. Native collapsible groups keep the rail
compact; below 1024px, navigation uses the existing accessible modal drawer. No
future-module destinations, global search or notification state are fabricated.

The dashboard reads existing session, period and setup endpoints to show configured
calendar context and real progress. Existing dashboard counts/results remain the
source of its operational summary. Academic Pulse is explicitly planned, with no
invented scores or intelligence calculations. Settings recommends the first incomplete
setup step. Academic pages use breadcrumbs instead of repeating the whole navigation.

Students retains candidate identifiers and existing add/import/access workflows.
Selected student records show tenant-checked enrolment history. Admin class/staff
directories derive current-session context from existing enrolment and assignment
APIs; failures leave the primary directory usable and indicate unavailable context.
Managed-exam navigation retains Candidates and Exams terminology.

The Question Bank wrapper and shared styles normalise presentation while leaving
the parked QuestionsPage and CSV/Word/PDF import implementation untouched. Subjects,
Assessments and the three outcome centres share the shell surfaces and controls;
Submissions, Results and Reports have distinct purpose copy and empty states.

For visual acceptance, inspect the dashboard plus every route above at 390px, 430px,
768px and desktop in English/Arabic and light/dark. Expand/collapse sidebar groups,
open/close the mobile drawer with Escape, switch workspace, inspect keyboard focus,
and confirm that account/language/theme controls remain reachable. These are visual
acceptance checks; automated rendering tests do not replace browser inspection.

## Future access dimensions — documentation only

User authorization and institution subscription entitlements are independent:

- **Role/permission:** what this user may do in the selected institution, based on
  active membership and institution-level permissions. These checks already exist.
- **Entitlement:** what the institution's future Starter, Growth, Professional or
  Enterprise plan includes. This is a future capability, not a user role.

Future server decisions must require both authorization and the applicable entitlement.
A plan must never grant a user administrator authority, bypass tenancy or turn a
read-only role into a writer. Navigation and actions may mirror those decisions by
being hidden, disabled/upgrade-gated or read-only, but UI presentation is not the
security boundary. Collection endpoints and object actions must enforce the same
rules server-side. No entitlement model, enforcement, billing or plan matrix is
implemented in this sprint; no numerical limits or prices are finalized here.

Commercial direction to preserve: Managed/Fast Exam is a separate transactional
service; institution subscriptions use Starter, Growth, Professional and Enterprise;
there is no free trial. Future AI access uses plan-based allowances/credits, with
exact allowances and prices still unfinalized. These are future design constraints,
not claims that billing, subscriptions or AI capabilities are available today.

## Acquisition and institution entry

- A person/institution without an account should enter through Sign up / Get started.
- An existing account uses Sign in.
- An approved/pilot institution continues through onboarding/setup into its workspace.
- Future general self-service follows registration → institution onboarding/setup →
  workspace, once public registration and workspace creation are intentionally enabled.
- Managed Examination clients may use their focused managed-client flow.

Preserve the existing pilot controls today. This visual pass does not enable public
registration, bypass institution approval or change the public-site acquisition UI.
Existing accounts entering from `/setup` retain its safe sign-in return; users with
workspace access continue to the product without creating a duplicate institution.

## Final visual consistency pass validation

Question Bank and the three outcome centres now share operational heading, search,
surface and action styles. Academic empty states explain their purpose and related
setup without sample records; the sidebar uses Staff. Dashboard content and the
parked import implementations were not changed in this pass.

Focused workspace/public tests passed. The exact full frontend command
`node --test --test-reporter=dot tests/*.test.js` passed on retry; the entire suite
also passed with `--test-concurrency=1`. An earlier default run reported three
file-level failures; all three passed their detailed rerun (24 tests). Production
build passed with the existing large-chunk warning. Responsive desktop/tablet/mobile,
dark-theme and Arabic/RTL checks are structural/CSS and SSR checks, not browser
screenshots; manual visual acceptance remains required. All 851 parked/unrelated
fingerprints matched and the Git index remained empty.
