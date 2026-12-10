# Sprint 4A.3 — planning, delivery and coverage

## Implementation and evidence boundary

This slice extends `teaching_learning`; it does not replace academic models,
attendance, timetables, assessment delivery or existing curriculum publication.
No real accounts or production data were changed. The migration was not applied.
Backend execution in Codex is blocked by the virtual environment's base interpreter
(`Python313/python.exe: Access is denied`). Backend tests and migration consistency
must be verified locally before treating this implementation as accepted.

## Data and ownership

- `SchemeOfWork`: fixed allocation, responsible teacher membership, creator,
  timestamps, title, draft/ready status and optimistic version.
- `SchemeItem`: stable ID, unique positive position within a scheme, target date,
  title and text notes. Array order in a scheme PUT determines sequence.
- `SchemeItemObjective`: unique item/objective link to the exact allocated version.
- `LessonPlan`: standalone or scheme-linked; fixed teacher/allocation/creator,
  intended date, planning text, revision family/number, previous revision,
  revision actor/reason, server timestamps and optimistic version.
- `LessonPlanObjective`: the exact objective set of that plan revision.
- `LessonDelivery`: one actual teacher, separate recording actor, actual date,
  optional paired times, optional ready plan, text notes, reason, previous record
  and void marker. Created timestamps are server generated and never backdated.
- `LessonDeliveryObjective`: historically fixed actual teaching evidence.

All records carry institution ownership. Model validation and transactional services
check related ownership; ordinary database foreign keys alone cannot enforce all
cross-table tenant/version relationships. Database constraints additionally protect
duplicate links, item sequence, plan revision identity, status shapes, time ordering
and one successor per previous delivery/revision. Public writes use services.
Bulk updates/deletes are prohibited through the inherited curriculum manager.

Migration `0002_lesson_workflows` is additive and depends on curriculum `0001`,
tenant staff metadata `0003` and the swappable user model. It creates eight tables;
it does not modify curriculum tables, invent delivery history or grant capabilities.

## Authority and academic context

Every endpoint resolves an explicit authorised institution (a sole eligible
institution can still be resolved by the existing helper). Every endpoint requires
the existing `curriculum` capability independently of role authority.

Teachers need an active account, membership and matching assignment for the
allocation's session/class/subject/period. They can manage and read their own
schemes/plans/deliveries; another assigned teacher cannot edit or correct them.
Allocation-wide coverage is shared academic evidence, not access to another
teacher's private planning/delivery notes. Administrators retain institution-wide
oversight under existing platform/membership rules. Examiner/student roles alone
grant nothing. Frontend workspace choice is not a substitute for backend authority.

Period-specific work requires a period-specific allocation. A period-only
assignment does not unlock a whole-session allocation. Intended/actual dates must
fall inside the allocation's period or session. Teachers cannot read/write closed
session allocations. Administrators can read history, but only the explicit
delivery recording/correction/void services authorise closed-session writes.
Closed-session scheme/plan editing remains prohibited.

Administrator delivery creation requires an explicit actual teacher and a reason.
Historical attribution requires a retained matching teaching assignment; inactive
teacher memberships/assignments are accepted for this administrator historical
path, not for teacher operations. A membership whose current role is no longer
teacher is not reconstructed as a historical teacher automatically.

## Lifecycle and history

Schemes: `draft -> ready`. Draft content is edited atomically with a loaded version.
Ready schemes are immutable; create a new scheme when a different plan is needed.
Referenced scheme items cannot be removed. Item IDs survive reordering.

Plans: `draft -> ready`; a used plan is a ready plan referenced by delivery.
Readiness requires intentions, activities, assessment approach and objectives.
Ready/used rows and their objective links cannot be overwritten. Revision creates
a new draft in the same family, with an incremented revision, mandatory reason,
original creator, revision actor and server creation timestamp. Deliveries keep
their exact historical plan foreign key. The next revision must be based on the
latest revision; branching from a previous revision returns 409.

Deliveries are append-only. A correction references the previous effective row;
voiding appends a terminal void record. Original rows, notes and objective sets
remain. Effective evidence is a non-voided row with no successor. There is no
automatic delivery from timetable slots. Repeated genuine deliveries are allowed.
Teacher/allocation cannot change through correction; an attribution mistake can
be voided and recorded correctly by an authorised actor.

Only the original teacher with current assignment scope, or an administrator, can
correct/void. Corrections/voids require a reason. Backdated recording and all
administrator recording require a reason. Future actual dates are rejected using
the institution timezone. Optional times must both be provided, with end after
start. Overnight times are explicitly rejected, matching existing timetable time
ordering; no overnight duration is inferred.

Writes acquire the existing institution-row transaction lock before reading the
base record. Unique predecessor links prevent competing successor rows. Stale
draft versions and superseded correction bases return 409 `stale_version`.
This design has not yet been executed against MySQL in Codex.

Lifecycle audit events contain actor/institution/resource/timestamp and action
metadata. Reasons remain on revision/delivery rows; audit events reference the
record without copying free-text reasons, lesson notes or credentials.

## API contract

Root: `/api/v1/teaching-learning/`. Use `X-Institution-ID` or `?institution=ID`.
GET responses use `Cache-Control: no-store, private`. Unknown writable fields are
rejected. Cross-tenant/unowned object requests return 404; role/entitlement denial
returns 403. Validation returns 400. Conflicts return 409. Creation returns 201.

| Endpoint | Methods / purpose |
|---|---|
| `contexts/` | GET eligible allocation context, objective choices, periods, teacher choices and administrator flag |
| `schemes/` | GET paginated own/administrator-visible records; POST draft |
| `schemes/{id}/` | GET detail; PUT complete draft content with version |
| `schemes/{id}/ready/` | POST `{version}` |
| `plans/` | GET paginated records; POST draft |
| `plans/{id}/` | GET detail; PUT complete draft content with version |
| `plans/{id}/ready/` | POST `{version}` |
| `plans/{id}/revise/` | POST `{version, reason}`; creates new draft revision |
| `deliveries/` | GET paginated history; POST actual delivery |
| `deliveries/{id}/` | GET historical detail; no ordinary update/delete |
| `deliveries/{id}/correct/` | POST replacement delivery content plus reason; base must still be effective |
| `deliveries/{id}/void/` | POST `{reason}`; appends a void marker |
| `coverage/{allocation}/` | GET allocation-specific coverage, optional `period` and `scheme` |

Lists accept `?allocation=ID`; results include institution/allocation/teacher IDs
and `can_manage`. Plans include readiness/revision metadata and `used`.
Deliveries include `previous`, `voided`, `effective` and recording actor.
Contexts are a finite selection response; record collections are paginated.

Scheme POST: `{allocation, teacher?, title, items:[{title, target_date?, notes?,
objectives:[ID]}]}`. PUT omits allocation/teacher, includes `version`, and includes
stable `id` for retained items. Missing items are removed only when unreferenced.

Plan POST: `{allocation, teacher?, scheme_item?, intended_date, title,
learning_intentions?, activities?, resource_notes?, assessment_approach?,
objectives:[ID]}`. PUT omits allocation/teacher and includes `version`.

Delivery POST: `{allocation, teacher?, plan?, delivery_date, start_time?, end_time?,
notes?, reason?, objectives:[ID]}`. Administrator POST requires teacher/reason.
Correction takes the same content except allocation/teacher are forbidden and
reason is mandatory. There is no ownership-transfer or cross-allocation edit API.

## Coverage mathematics

`coverage = distinct objectives on effective non-voided deliveries / all objectives
in this allocation's published curriculum * 100`.

Parallel allocations are always separate, including allocations of the same
curriculum. Draft/ready plans, schemes and scheduled slots never count as taught.
Repeated teaching counts once. Period filters must belong to the selected session
and match any allocation-specific period; they filter actual delivery dates.
An empty denominator returns `percentage: null`.

Planned flags are shown separately. Scheme progress uses the distinct scheme
objective set and its intersection with the same effective taught set. It is not
the full-curriculum denominator. No mastery or assessment result is inferred.

## Teacher and administrator workflow

Entitled teacher navigation provides Schemes of Work, Plan Lessons, Record Lesson
and Curriculum Coverage. Administrators get the same functional oversight routes.
Select session/period/class/subject and an explicit allocated curriculum. Multiple
classes/allocations are never silently defaulted. Supplied allocation URL context
is accepted only when present in the authorised context response.

Create ordered scheme items and select objectives; save a draft or mark ready.
Create a standalone/scheme-linked plan, save a draft, mark ready, or revise an
existing ready plan with a reason. Record actual teaching with or without a plan.
History shows effective/superseded/voided states; corrections require a reason and
voiding has a separate confirmation. Coverage separates planned from taught and
provides optional period and scheme-progress filters.

Forms expose server errors and stale-update reload guidance. Layout uses shrinking
grid tracks, wrapping actions, labelled fields, visible focus, theme variables,
logical margins and 44px touch controls. Arabic labels use the existing locale
helper. Visual/mobile/keyboard acceptance still requires owner testing.

## Verification and local commands

Codex: expanded frontend regression run: 77 passed, 0 failed, 0 skipped,
including 14 new learning tests. The production build passed; Vite emitted an
HMR port-in-use warning during tests and a bundle-size warning during build.
`git diff --check` passed. There are 36 new backend test methods, including a
production-database concurrency case; none were executed here. Django check
failed before startup because Python could not launch. Migration consistency
and backend regressions remain unverified. No migration was applied.

From repository root in PowerShell:

```powershell
& .\.venv\Scripts\python.exe manage.py check --settings=institutions.test_settings
& .\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run --settings=institutions.test_settings
& .\.venv\Scripts\python.exe manage.py test teaching_learning --settings=institutions.test_settings -v 2
& .\.venv\Scripts\python.exe manage.py test institutions.test_learning_context institutions.test_teacher_assignment_access institutions.test_academic_core academic_operations institutions.test_entitlements --settings=institutions.test_settings -v 2
& .\.venv\Scripts\python.exe manage.py test accounts.test_auth_api institutions.test_teacher_authentication institutions.test_password_reset_authority subjects.test_authorization assessments.tests questions.tests attempts results --settings=institutions.test_settings -v 2
# Use the existing isolated MySQL test configuration, not a production database:
& .\.venv\Scripts\python.exe manage.py test teaching_learning.test_lessons.LessonConcurrencyTests -v 2
& .\.venv\Scripts\python.exe manage.py test teaching_learning -v 2
git diff --check
Push-Location frontend
node --test tests/teaching-learning.test.js tests/teacher-classes.test.js tests/teacher-day.test.js tests/academic-operations.test.js tests/workspace-shell.test.js tests/session-access.test.js tests/exams.test.js
npm run build
Pop-Location
```

The row-lock concurrency test skips SQLite (`has_select_for_update` is required).
Inspect the new migration and run consistency/tests before deciding to apply it
locally. No command above applies migrations to an existing account database.

Manual acceptance: test assigned/unassigned teachers and an administrator, multiple
allocations, period context, draft conflicts, ready revisions, standalone delivery,
backdating/future rejection, repeated objectives, corrections, void confirmation,
closed-session administrator attribution and period-filtered coverage. Verify
mobile 320/375/390/430px, tablet/desktop, RTL, dark mode, keyboard and 200% zoom.
No browser authentication was automated by Codex.
