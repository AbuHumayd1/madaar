# Workspace checkout and subscriptions

This continuation supersedes ordinary manual approval for paid self-service workspaces. Choose a plan, register, create the institution, review checkout, pay through Paystack, verify payment on the backend, then enter the workspace. Requested plans alone never grant access. Managed Examination and Quick Exam remain separate. No production prices, periods, quotas, trial, SLA or future feature allocation are introduced here.

## Domain and boundaries

`institutions.subscription_models` contains one durable `InstitutionSubscription` per institution, unique-reference `PaymentTransaction` records, `SubscriptionInvoice` links, and a sanitized `SubscriptionEvent` reconciliation inbox. Migration `0008_paystack_reconciliation` follows `0007_workspace_subscriptions`. No migration was applied in this reconciliation pass. Validate migration consistency and the isolated test database before a separately authorized application to an existing database.

Subscriptions distinguish selected and active plans, provider/mode, customer/subscription codes, configuration snapshots, observed period dates, activation/cancellation timestamps and simulation status. Transactions hold expected and verified minor-unit amount/currency, unique internal/provider references and minimal reconciliation identifiers. Raw provider responses, card/authorization details, webhook bodies, email tokens and secret keys are not stored. Only a validated hosted-checkout URL is retained for resuming an initialized payment.

Lifecycle: `pending_checkout` → `payment_pending` → `active`; renewals may become `past_due`, `cancelled` or `expired`. The centralized access policy currently requires active status and, when known, an unexpired period. No grace duration is assumed. Institution operational suspension remains independent and is never lifted by payment. No institution data is deleted on billing failure. Existing legacy access and existing candidate examination access retain their established paths.

`institutions.subscriptions.activate` is the shared payment/simulation transition; it mirrors the trusted active plan into the existing institution plan/access fields. `institutions.entitlements` remains the sole capability resolver. A subscription can restrict workspace operations without changing role permissions, Starter restrictions, or the existing treatment of unreleased capabilities. Purchase authority requires an active institution-admin membership, or existing platform authority, in explicitly resolved institution context. Cross-tenant selectors and references return 404 before payment processing.

## Configuration (names only; never put secret values in this repository)

- `MADAAR_ENVIRONMENT`: default `production`; explicitly `local` or `test` for local testing.
- `MADAAR_PAYSTACK_MODE`: `test` (default) or `live`.
- `MADAAR_PAYSTACK_TEST_SECRET_KEY`: server-side test secret, correct test prefix required.
- `MADAAR_PAYSTACK_LIVE_SECRET_KEY`: separate server-side live secret, correct live prefix required.
- `MADAAR_PAYMENT_RETURN_URL`: configured frontend `/checkout/return` URL, HTTPS except localhost/127.0.0.1 in explicit local/test environments. No credentials/query/fragment.
- `MADAAR_WORKSPACE_PRICES`: JSON object keyed first by `test`/`live`, then `starter`/`growth`/`professional`/`enterprise`. Each enabled entry requires `self_service: true`, positive integer `amount` in provider minor units, ISO-style uppercase three-letter `currency`, supported Paystack `interval`, and unique `plan_code`. These must match the configured Paystack plan; initialization fetches and checks it because a provider plan can override the submitted amount. Do not copy fixture amounts from tests into commercial configuration.
- `MADAAR_ALLOW_TEST_SUBSCRIPTION_BYPASS`: defaults false. Requires true, explicit local/test environment, `DEBUG=True`, test provider mode, and the known development or isolated institutional-test settings module. Production settings cannot use the bypass, even if the flag/environment is mis-set. Other settings modules are deliberately denied unless explicitly reviewed and added to the allowlist.

Missing or invalid commercial/provider configuration disables checkout with a non-sensitive message. Enterprise can remain unconfigured for assisted/custom arrangements. Do not place secrets in Vite environment variables. No live provider calls or real payments are required for automated tests; tests mock the server-only adapter.

## API and verification

All customer endpoints require session authentication and CSRF protection on mutations, plus subscription-management authority. Resolve institution by validated `X-Institution-ID` or `?institution=`; multiple manageable institutions require an explicit selector.

- `GET /api/v1/workspace-billing/subscription/`: safe subscription/review state, configured display price if available, and backend-authoritative checkout/bypass availability.
- `PATCH` the same path with `plan` only: change request before provider payment initiation. Once payment starts, contact Madaar to change the plan safely.
- `POST .../subscription/initialize/` with an empty object: no browser amounts or provider codes accepted. Persist pending reference, initialize hosted Paystack checkout server-side, return only a validated checkout URL and reference. Repeated initialized requests resume the same URL/reference.
- `POST .../subscription/verify/` with `reference` only: tenant-bound lookup and server-to-server provider verification. Check reference, success status, provider environment, amount, currency, plan-code snapshot, customer and initial institution/subscription metadata, paid timestamp and provider ID. A callback query or claimed browser success cannot activate anything.
- `POST .../subscription/test-activate/` with an empty object: strictly guarded local simulation through the same activation service, auditable and clearly marked simulated, without claiming money was collected.
- `POST /api/v1/workspace-billing/paystack/webhook/`: deliberately has no session authentication; authenticate raw-body HMAC-SHA512 against `x-paystack-signature` using the selected mode's secret and constant-time comparison. Configure this exact public HTTPS URL in the appropriate Paystack test/live dashboard. Never expose an unsigned activation endpoint.

Webhook ingestion persists a SHA-256 digest, event name, provider/mode and a strict allowlist of reference/transaction/subscription/invoice identifiers before attempting processing. It excludes raw bodies, email, authorization payloads and tokens. Unique provider references/transaction IDs and locked transitions prevent duplicate value. Invalid signature is 403 and malformed payload is 400. Authenticated unresolved events return 200 after durable storage, with `pending` status; transient provider failure also leaves a durable pending receipt. Validation mismatches are `rejected`; contradictory durable identifiers are `conflict`, with safe audit records when affected institutions are known. Processing rolls back before persisting conflict/rejection diagnostics. No pending event is silently marked processed merely because the association was unavailable.

`charge.success` uses server-side verification, including recurring charges. `invoice.create` stores a unique billing occurrence once its subscription is known. `subscription.create`, `invoice.payment_failed`, `invoice.update`, `subscription.not_renew` and `subscription.disable` use the provider's current subscription snapshot instead of applying historical event status blindly. Failed invoices receive deduplicated failure records in the `paystack_invoice` namespace, separate from real charge references. Known periods update from provider data only. An unlinked subscription event is pending, never sufficient to grant access.

Subscription binding never queries customer + plan to select a tenant, even if only one candidate currently exists. Initial reference → known payment → subscription → institution remains authoritative. A bound provider subscription code resolves directly. An unbound code can bind through a signed invoice's reference/transaction ID linked to a known provider-verified payment, or through a provider-fetched `most_recent_invoice.transaction` bridge when that shape actually exists. A numeric transaction ID can be fetched using Paystack's transaction endpoint to obtain its reference; the fetched ID/environment and subsequent payment verification must agree. Missing bridges remain pending. Customer, provider plan, amount, currency, environment and metadata validate identity after it is resolved; they never establish it alone.

Recurring references missing a subscription identifier wait for an invoice event that joins the reference to a bound subscription/invoice code. A later invoice/reference link or successful callback verification triggers bounded replay (up to 50 pending events per pass, two passes). Operators can replay larger batches using the `reconcile_paystack_events --mode test --limit 1000` management command with reviewed, persistent local acceptance settings, or explicitly intended deployment settings for that environment. Do not run this standalone command with the in-memory test settings; those database tables exist only inside the test runner. Replay does not create links by inference. Persisted pending events beyond a bounded batch require subsequent replay; they are not discarded.

Provider identifiers are unique within `(provider, mode)`; the internal UUID remains globally unique. Absent subscription/transaction IDs use SQL NULL, with empty strings prohibited. Invoice payment links cannot silently move, and contradictory payment/reference/invoice/subscription identifiers fail closed. Historical hash-only receipts are retained as processed under `legacy` mode because their original environment cannot be reconstructed safely.

Paystack documents invoice event linkage and fetched subscription invoice data, but Test Mode acceptance must confirm the actual initial-payment, recurring invoice and transaction-ID payload shapes. No guarantee is made that `charge.success` contains a subscription code or that `subscription.create` contains the initial payment reference. The parser uses the documented structures defensively; missing data remains pending without entitlement activation. Sources: [subscription lifecycle](https://paystack.com/docs/payments/subscriptions/), [transaction API](https://paystack.com/docs/api/transaction/), [subscription API](https://paystack.com/docs/api/subscription/).

## Exceptional access and unresolved commercial policy

Existing audited platform-only `configure_access` remains the exceptional provisioning/recovery route; ordinary institution admins cannot call it. Pending/unbound subscription records can be explicitly provisioned manually. A bound Paystack subscription requires provider reconciliation before a manual override, avoiding conflicting authorities. Pilots, complimentary accounts and Enterprise/custom arrangements remain operator-controlled.

Production prices, intervals, future plan allocations, grace policy, upgrades/downgrades, proration, effective dates and Enterprise arrangements are unresolved. No automatic paid-plan switching is implemented; customers see a contact path. Cancellation is recorded from provider state, with assistance available through Madaar; there is no undocumented local-only cancellation button that leaves Paystack charging.

## Local manual acceptance

1. After owner validation and separate authorization, use an isolated local acceptance database with migrations through `0008`. Set the explicit local environment and test provider mode. Configure a real Paystack test key and matching test plan/configuration outside version control. Configure the local frontend return URL; use a controlled HTTPS tunnel to the webhook endpoint for provider delivery.
2. Visit `/pricing`, select each plan, register at `/signup?plan=...`, and complete `/setup?plan=...`. Confirm the created institution remains unentitled before payment and routes to `/checkout?institution=<id>`.
3. Review institution, selected plan and configured billing; change plan before initialization. Unconfigured plans must have no payment CTA or invented price. Enterprise may remain assisted.
4. Continue to hosted test checkout. Return to `/checkout/return?reference=...`; observe verification, pending/failure/cancellation or active state. Retry/refresh, duplicate webhook delivery and delayed webhook/return order must not duplicate payment/activation. Enter workspace refreshes authorized context.
5. Confirm Settings shows subscription status and real period information only when available, with Manage subscription/Continue checkout for authorized admins. Exercise failed renewal, cancellation, non-renewal and successful renewal with test-mode provider events.
6. For rapid local acceptance only, explicitly enable the bypass under the allowed development settings. Confirm its action appears only when the backend exposes availability, uses the real capability transition, is audited and labelled simulated. Turn the flag off after testing. Production must return 403 regardless of a frontend query/flag.
7. Check cross-tenant references, staff denial, amount/code injection, forged callbacks/signatures, Starter portal/AI/automation restrictions, operator suspension, desktop/mobile, English/Arabic, keyboard and light/dark. Candidate CBT visuals, Quick Exam and Managed Examination remain outside this billing change.

## Automated validation and current limitation

New focused backend command: `python manage.py test institutions.test_subscriptions --settings=institutions.test_settings`.
Existing focus: `python manage.py test institutions.test_requested_plan institutions.test_entitlements institutions.test_onboarding institutions.test_academic_core accounts.test_registration accounts.test_self_service_settings accounts.test_workspace_context --settings=institutions.test_settings`.
Run Django checks, `makemigrations --check --dry-run`, then the established clean non-capacity regression selection (all application tests, excluding parked benchmarks/capacity engineering only). Existing checkpoint-proven non-green tests must remain included and classified; earlier results do not validate this new implementation.

The owner confirmed Python and the existing venv work in normal PowerShell. Access denial is specific to the Codex sandbox identity; it is not a repository defect. This reconciliation pass does not execute Python, repair the environment, change permissions, reinstall Python or recreate the venv. Backend tests, Django checks and migration consistency remain owner-validation requirements. Migrations `0007`/`0008` are hand-authored and require Django consistency verification. No live/test Paystack round trip has been executed here.

All five backend validation commands were attempted and exited 103 before executing any checks/tests. Classify this as `ENVIRONMENT_OR_TEST_INFRASTRUCTURE`; no current backend pass/fail counts are available. Do not carry earlier Sprint 2.5 backend results forward as validation of this payment implementation. Full frontend serial regression completed successfully; an additional focused run encountered an esbuild filesystem-access error and was retried separately. Production build passes with the existing chunk-size warning.

The earlier checkout pass's focused frontend retry completed successfully: 55 tests passed, exit 0. This reconciliation pass changes no frontend files; its existing subscription/pricing selection passed 17 tests. These frontend results do not establish backend correctness. Deterministic reconciliation is now implemented, but backend owner validation and actual Paystack Test Mode payload acceptance remain required.

## Owner validation after deterministic reconciliation

### Deterministic bridge follow-up

The working tree already contained the reconciliation service, migration `0008`,
operator replay command and 27 focused reconciliation tests at the start of this
follow-up. The follow-up changes only `institutions/reconciliation.py`,
`institutions/test_reconciliation.py` and this document; it adds no schema change.

When a fetched subscription supplies `most_recent_invoice.invoice_code`, the
bridge now checks that code together with its transaction identifiers. A known
invoice linked to a verified payment may establish the subscription binding.
An unknown or unpaid invoice alone stays pending. Contradictory invoice and
transaction associations fail closed before payment verification, with a durable
conflict receipt; neither link moves between tenants. Missing provider fields
remain pending. Optional top-level subscription currency must match the stored
configuration, as must currency inside the provider plan when supplied.

Four additional tests cover paid-invoice binding, contradictory provider-snapshot
identifiers, unpaid-invoice deferral and subscription-currency rejection with
activation rollback (31 reconciliation tests total). Existing tests and payment
assertions are retained. Backend validation remains unexecuted in Codex by owner
instruction; no Python/environment repair is attempted. The owner commands below
remain required. Actual Test Mode acceptance must confirm availability of the
optional invoice/transaction bridge fields. The documented example is evidence
for defensive parsing, not a guarantee that every response contains those fields:
[Paystack subscription lifecycle and fetched invoice example](https://paystack.com/docs/payments/subscriptions/).

Follow-up validation: 17 focused frontend subscription/pricing tests passed;
production build passed with the existing large-chunk warning. Source whitespace
checks passed. All 851 protected fingerprints matched before and after the code
patch; only the three files listed above changed during this follow-up. The Git
index remained empty. No backend command, migration, commit, push or deployment
was executed.

Run from the repository root in the owner's normal PowerShell. Every command below uses the isolated in-memory `institutions.test_settings`; none applies a migration to the owner's normal application database. Stop and report any new failure; do not rewrite expectations merely to obtain green.

```powershell
.\.venv\Scripts\python.exe manage.py test institutions.test_reconciliation institutions.test_subscriptions --settings=institutions.test_settings
.\.venv\Scripts\python.exe manage.py test institutions.test_requested_plan institutions.test_entitlements institutions.test_onboarding institutions.test_academic_core accounts.test_registration accounts.test_self_service_settings accounts.test_workspace_context --settings=institutions.test_settings
.\.venv\Scripts\python.exe manage.py check --settings=institutions.test_settings
.\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run --settings=institutions.test_settings
.\.venv\Scripts\python.exe manage.py test accounts institutions tenants groups subjects candidates questions assessments.test_bulk_questions assessments.test_bulk_question_removal assessments.test_candidate_availability assessments.test_owner_control assessments.test_pilot_access assessments.test_question_approval_picker assessments.test_quick_access assessments.test_quick_concurrency assessments.test_quick_sessions assessments.test_seed_demo_assessment assessments.test_seed_quick_exam assessments.test_setup_workflow assessments.tests attempts results audit --settings=institutions.test_settings
```

This pass adds 27 reconciliation tests and updates existing payment fixtures to use explicit provider bindings, preserve pending receipts and reconcile recurring charges through invoices. Existing authorization, tamper rejection and activation assertions remain. The existing plan-switch denial test now mocks its provider plan lookup to prevent an unintended real network call. No backend pass count is claimed.

The deterministic reconciliation pass changes only these 13 files; no frontend, CBT, Quick Exam, Managed Examination, entitlement mapping, pricing or onboarding files change:

```text
docs/sprint2-5-workspace-subscriptions.md
institutions/management/__init__.py
institutions/management/commands/__init__.py
institutions/management/commands/reconcile_paystack_events.py
institutions/migrations/0008_paystack_reconciliation.py
institutions/models.py
institutions/paystack.py
institutions/reconciliation.py
institutions/subscription_models.py
institutions/subscription_views.py
institutions/subscriptions.py
institutions/test_reconciliation.py
institutions/test_subscriptions.py
```

## Files changed/created in this checkout pass (25)

```text
config/settings/base.py
config/urls.py
institutions/models.py
institutions/entitlements.py
institutions/subscription_models.py
institutions/paystack.py
institutions/subscriptions.py
institutions/subscription_views.py
institutions/subscription_urls.py
institutions/migrations/0007_workspace_subscriptions.py
institutions/test_subscriptions.py
frontend/src/App.jsx
frontend/src/context/onboardingTranslations.js
frontend/src/components/staff/InstitutionAccess.jsx
frontend/src/pages/staff/InstitutionCorePage.jsx
frontend/src/pages/public/OnboardingPage.jsx
frontend/src/pages/public/CheckoutPage.jsx
frontend/src/pages/public/checkout.css
frontend/src/services/subscriptions.js
frontend/src/utils/signInDestination.js
frontend/src/utils/institutionAccess.js
frontend/tests/pricing-plans.test.js
frontend/tests/access-entitlements.test.js
frontend/tests/subscriptions.test.js
docs/sprint2-5-workspace-subscriptions.md
```
