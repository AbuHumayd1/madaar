# Sprint 2.5 — signup and institution access

## Acquisition

`/signup` uses the existing onboarding component in account-registration mode.
Registration posts to the existing CSRF-protected, throttled session-auth endpoint,
validates Django password requirements and duplicate email, and authenticates the
new account. Email is normalized case-insensitively. No staff flags, memberships,
plan or institution assignment are accepted during registration. Password fields
are never persisted in browser storage. Successful registration continues to
`/setup`; existing accounts retain their sign-in and safe-return behavior.

Public institution acquisition CTAs now use Get Started → `/signup`, separately
from Sign In and the unchanged Managed Examination enquiry flow. Registration and
workspace creation default to enabled; explicit environment switches still allow
operators to disable them. No environment files were changed. A deployment with
either switch explicitly set false must intentionally enable it before acquisition
can work there.

## Approval and durable access

New self-service workspaces receive an institution-admin membership and **pending**
access with no assigned plan. Their account and institution details are saved, but
institution operational tools require platform approval and plan assignment.
There is no free plan, trial, automatic Starter grant or payment flow.

Institution stores `plan`, `access_state` and boolean `capability_grants`.
Plans are Starter, Growth, Professional and Enterprise. The migration gives
pre-existing institutions `legacy` access without inventing a purchased plan;
their existing operational/portal provisioning behavior remains intact until
explicitly configured. Operator-created institutions also retain this compatibility
default and must be explicitly configured through the platform access action.
Legacy is an access transition state, never a commercial tier.

An authorized institution administrator can inspect
`GET /api/v1/institutions/{id}/access/`. Only existing platform authority can
`PATCH` that action with exactly `plan`, `state`, and `capability_grants`.
For example, Starter activation uses `{"plan":"starter","state":"active",
"capability_grants":{}}`. No ordinary profile mutation can assign access.
Changes lock the institution and append an existing profile audit event; credentials
and answers are not logged. Django admin fields are read-only.

## Capabilities and roles

`institutions.entitlements` centralizes resolution. Unknown capabilities fail
closed. All four plans include existing core institutional/assessment capability.
Starter denies new student portal-account provisioning, automation and AI/Agent.
This restriction does not revoke existing candidate examination accounts or alter
the student runner. Higher-plan portal provisioning is unresolved by default:
platform administration must explicitly grant it when commercially approved.
No other quotas, prices, numerical limits or final tier matrix are invented.

Future capability names are reserved for later modules, not implemented features
or promises of availability. `require_access` checks existing tenant/role authority
and then institution entitlement, with distinct `role_denied` and
`institution_access_denied` codes. Selected institution resolution guards collection
and object access; the question-bank tenant boundary also checks access. Candidate
body-selector compatibility is guarded too. Portal provisioning checks both dimensions
inside its transaction and locks the institution against concurrent access changes.

Managed Examination remains a transactional workspace mode, never a subscription
tier. It retains its established preparation restrictions and portal behavior;
subscription assignment through the access action is rejected. Quick Exam,
attempt delivery, objective grading and result snapshots are unchanged.

## UX and verification

The existing shell shows a restrained plan/access label. Settings shows core and
portal availability without billing controls. Pending or suspended workspaces show
a saved-setup/access message and refresh/contact actions. Starter administrators
see a specific portal-access message; role-denied messaging stays separate.
English/Arabic copy uses the existing locale providers and theme/responsive CSS.
No shell redesign or new external dependencies were introduced.

Backend verification uses `institutions.test_settings` and an isolated in-memory
SQLite database. Do not treat SQLite checks as MySQL concurrency verification.
Apply the access migration to the intended database only through the normal release
process; the development database was not migrated in this slice. Browser visual
acceptance remains a manual check; frontend verification is SSR/CSS and controller
tests. All Sprint 2.5 changes must remain unstaged. No Sprint 3, attendance,
timetable, billing, notifications, automation or AI implementation is included.

## Final authoritative continuation

The authoritative completion pass preserves this implementation and adds premium
auth presentation, staff/student entry guidance, scoped semantic access styling,
and database constraints. See [requirement audit, final verification and manual
acceptance steps](sprint2-5-completion-audit.md). That report supersedes intermediate
validation results from the earlier implementation. Browser manual acceptance is
not complete; backend regression is not all green.

## Complete final Sprint 2.5 file set

- `accounts/auth_views.py`
- `accounts/registration.py`
- `accounts/test_self_service_settings.py`
- `accounts/test_workspace_context.py`
- `accounts/views.py`
- `candidates/provisioning.py`
- `candidates/views.py`
- `config/settings/base.py`
- `frontend/src/App.jsx`
- `frontend/src/components/common/AuthenticatedAccess.jsx`
- `frontend/src/context/onboardingTranslations.js`
- `frontend/src/layouts/PublicLayout.jsx`
- `frontend/src/layouts/StaffLayout.jsx`
- `frontend/src/pages/public/CommercialPages.jsx`
- `frontend/src/pages/public/LandingPage.jsx`
- `frontend/src/pages/public/OnboardingPage.jsx`
- `frontend/src/pages/public/ProductsPage.jsx`
- `frontend/src/pages/public/PublicPages.jsx`
- `frontend/src/pages/staff/CandidatesPage.jsx`
- `frontend/src/pages/staff/InstitutionCorePage.jsx`
- `frontend/src/utils/signInDestination.js`
- `frontend/tests/madaar.test.js`
- `frontend/tests/products.test.js`
- `frontend/tests/quick-exam.test.js`
- `institutions/admin.py`
- `institutions/models.py`
- `institutions/onboarding.py`
- `institutions/serializers.py`
- `institutions/test_onboarding.py`
- `institutions/test_platform.py`
- `institutions/views.py`
- `questions/tenancy.py`
- `subjects/views.py`
- `tenants/querysets.py`
- `docs/sprint2-5-access-entitlements.md`
- `docs/sprint2-5-completion-audit.md`
- `frontend/src/components/common/AuthBrand.jsx`
- `frontend/src/components/staff/InstitutionAccess.jsx`
- `frontend/src/components/staff/institution-access.css`
- `frontend/src/pages/public/access-foundation.css`
- `frontend/src/utils/institutionAccess.js`
- `frontend/tests/access-entitlements.test.js`
- `institutions/entitlements.py`
- `institutions/migrations/0004_institution_access.py`
- `institutions/migrations/0005_institution_access_constraints.py`
- `institutions/test_entitlements.py`
