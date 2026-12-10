# Sprint 2.5 authoritative completion audit

This continues the earlier unstaged implementation. Working registration, onboarding,
plan resolution and role/tenant enforcement were retained. No competitor assets or
screens were used. The candidate CBT runner is a protected boundary.

## Requirement-by-requirement audit

| Brief section | Final disposition |
| --- | --- |
| 1 Product north star | Preserved; auth proposition uses Madaar's learner-centred direction. |
| 2 Competitive principle | Direction only; no future institutional modules implemented. |
| 3 Reference boundary | Original typography, connected text motifs and scoped surfaces; no copied composition/assets. |
| 4 Differentiation | Assessment depth preserved; no speculative intelligence. |
| 5 External exam direction | JAMB/WAEC/NECO readiness reserved as future direction, no module or readiness claims. |
| 6 Independent access | Existing role AND institution entitlement checks retained. |
| 7 Commercial model | Four plans only; no Free/Trial/Managed tier, billing or invented quantities. |
| 8 Starter | Core tools; no new portal provisioning, automation or Agent. Existing candidate accounts remain usable. |
| 9 Capability architecture | Central service retained; future reserved identifiers expanded without adding modules. |
| 10 Durable state | Existing fields retained; database check constraints added for valid plans/states and assigned active plans. |
| 11 Signup/signin | Real `/signup` → registration → authenticated `/setup`; existing signin preserved. |
| 12 Acquisition | Existing CTA corrections preserved across public header/mobile/home/features/pricing/workflow/signin. |
| 13 Product truth | Existing Available/Developing/Planned story preserved; no camera/microphone availability claim added. |
| 14 Registration | Existing Django validation, CSRF, throttle, duplicate handling and session flow retained. |
| 15 Premium auth | Shared original AuthBrand plus scoped auth CSS; no stock photography or illustration dependencies. |
| 16 Personas | Staff/student guidance and authorized destination preference added; same credentials/auth backend. |
| 17 Signup discovery | Explicit New to Madaar / Create your institution; signup retains existing-account signin link. |
| 18 Mobile auth | Form-first layout at tablet/mobile, decorative story collapsed, 46px controls. |
| 19 Plan UX | Shell indicator retained; settings/access panel gains restrained state/capability hierarchy. |
| 20 Denied UX | Existing role and plan codes remain independent; portal limitation and approval guidance retained. |
| 21 Visual foundation | Only new auth/access UI scoped; accepted shell/dashboard architecture preserved. |
| 22 Semantic colour | Indigo identity, teal connection, violet assessment, emerald availability, amber pending, rose suspended. |
| 23 Future dashboard | Direction preserved, no fake dashboard widgets. |
| 24 Role dashboards | Future direction only; persona selection never grants roles. |
| 25 Learner record | Future direction only; no competitor tabs/layout copied. |
| 26 Intelligence | No fabricated mastery or intelligence implemented. |
| 27 Attendance | Not implemented. |
| 28 Timetable | Not implemented. |
| 29 CBT boundary | No runner, runner CSS, navigation, timer or interaction changes. |
| 30 Assessment advantage | Quick, Managed, autosave/grading/result implementations retained. |
| 31 Managed separation | Separate mode; subscription mutation rejected, access summary does not present a subscription tier. |
| 32 Proctoring truth | No camera/mic implementation or availability claim added. |
| 33 Non-regression | Final focused/backend regression/frontend suites run; exact limitations below. |
| 34 Signup tests | Existing security tests retained; persona/discovery/Arabic/structure assertions added. |
| 35 Entitlement tests | Existing role/plan/tenant tests retained; direct database invalid-state tests added. |
| 36 Manual acceptance | Browser tool blocked by approval policy; steps below remain required, not claimed complete. |
| 37 Responsive/accessibility | CSS/SSR checks for tablet/mobile, RTL, theme variables, focus, labels and reduced motion. Browser/keyboard acceptance pending. |
| 38 Repository safety | 851 protected hashes re-established before edits; all work remains unstaged. |
| 39 Validation | Final source tested, earlier results are not substituted for current checks. |
| 40 Scope | No billing or later modules; accepted implementation continued without wholesale rewrite. |
| 41 Next sprint | Sprint 3 not started. |
| 42 Future questions | Parity, Madaar originality, connected data and evidence-based advantage remain design criteria. |
| 43 Handoff | This audit, complete source list and validation report support the final handoff. |
| 44 Final principle | Institutional breadth does not change the protected flagship CBT experience. |

## Final validation and regression investigation

- System check: no issues. Migration consistency: no changes detected.
- Final focused backend: 200 tests, OK, one skip. Includes accounts, access database
  constraints, onboarding, institutional core, Managed platform, memberships,
  subjects/groups and candidate portal API.
- Final broader backend: 454 tests, two failures, one error, one skip. The exact failures:
  - `tenants.test_security.PhaseFiveSecurityTests.test_second_submission_returns_existing_terminal_state`:
    expects an immediate Result; deferred marking has not produced one.
  - `tenants.tests.TenantIsolationTests.test_foreign_records_cannot_be_changed_or_deleted_by_url_id`:
    expects 404; teacher group writes are denied with 403 by existing admin-only authority.
  - `assessments.test_setup_workflow.ExamSetupTests.test_specific_portal_submission_manual_release_journey`:
    immediate `Result.objects.get` raises DoesNotExist under deferred marking.
- These test files, `groups/views.py`, `attempts/views.py`, and
  `attempts/grading_jobs.py` match the accepted Git checkpoint byte-for-byte after
  newline normalization. An isolated checkpoint archive was prepared in TEMP, but
  its Python rerun was denied by this session. Baseline runtime reproduction is
  therefore not claimed. No grading behavior, group authorization or unrelated
  test was weakened to make regression green.
- The earlier broad run also had protected capacity preflight-policy failures and
  an SQLite question-revision concurrency lock. Capacity/revision implementations
  and tests remain unchanged. The final affected-module run deliberately does not
  include parked capacity work; this is not a claim of a green repository-wide suite.
- Frontend focused: 41 tests passed after the continuation changes.
- Final complete frontend suite passed with
  `node --test --test-concurrency=1 --test-reporter=dot tests/*.test.js`.
  The exact default-concurrency command was also run, but stopped producing output
  and was terminated; it is not reported as a pass. No test assertions were weakened
  or parked test sources modified to obtain the serial result.
- Final `npm run build` passed (173 modules); the existing large-chunk warning remains.
- Final safety check: 46 Sprint-only files, all unstaged, Git index empty. All 851
  protected fingerprints match; zero mismatches. The continuation snapshot found no
  changes in captured candidate/Quick runner files or their accepted interaction code.
- Real browser automation could not initialize: tool returned “requires approval,
  but approval policy is never.” SSR/CSS checks do not replace manual acceptance.

## Exact manual acceptance steps

Use a disposable local/test database with migrations 0004 and 0005 applied; do not
use live/private institution data. Retain environment disable switches if required
by the operator. This slice did not migrate the development database.

1. At `/`, follow **Get Started** to `/signup`. Submit missing/invalid fields,
   mismatched/weak passwords and an existing email; verify useful errors and no
   account/session privilege change. Submit a new valid account; verify authenticated
   `/setup`, complete institution details, and arrive at `/app` showing saved setup
   and **Awaiting approval**, without operational access or an automatic paid plan.
2. Sign out. At `/signin`, verify **New to Madaar? Create your institution** and
   select Institution Staff. Sign in with an existing staff account; verify the
   authorized workspace (or explicit multi-institution selector). Wrong credentials
   must fail without disclosing account details.
3. Select Student and use an existing linked student account. Verify `/student`.
   Selecting Staff must not create membership; selecting Student must not create
   candidate access. A dual-access account may select only its authorized portal.
4. As platform authority, PATCH `/api/v1/institutions/{id}/access/` with
   `{"plan":"starter","state":"active","capability_grants":{}}`. Refresh workspace
   access and inspect `/app/settings`: Starter, core available, new student portal
   accounts unavailable. In `/app/students`, new portal provisioning must remain
   unavailable; a direct POST to its provisioning endpoint must return 403.
5. For an approved test institution, configure Growth with
   `{"student_portal_provisioning":true}`. Its administrator can provision a new
   saved candidate. A teacher remains denied for the same action. Try a different
   institution selector: no foreign profile, plan or candidate may be exposed.
6. As an institution administrator, try PATCHing the access action and ordinary
   profile with plan/grant fields: no access escalation. Inspect the audit entry
   from the authorized platform change; no password/answers should be present.
7. Open an existing Managed workspace: its focused preparation controls and
   result-release permissions remain intact, with no subscription tier assigned.
8. At `/take-exam`, use the existing exam-code/PIN path; it is separate from
   account email/password. Inspect the accepted candidate runner, resume, answer
   navigation and timer; compare against the accepted experience, with no new styles.
9. Repeat `/signin`, `/signup`, `/setup` and `/app/settings` at desktop, 768px,
   430px and 390px, light/dark, English/Arabic. Check form-first mobile order, no
   horizontal overflow, visible labels/errors, touch targets and RTL text flow.
   Use Tab/Shift+Tab/Enter/Space for personas, inputs, password visibility, actions
   and links; verify visible focus and reduced-motion behavior.

## Unresolved commercial decisions

Higher-plan portal inclusion and future module allocations remain explicitly
configurable/unresolved. No prices, numerical limits, storage or AI quantities,
billing periods or discounts are assigned. Pending approval and Starter portal
provisioning policy retain the user's explicit earlier decisions.
