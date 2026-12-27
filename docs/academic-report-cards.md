# Academic records and report cards — first bounded Sprint 5 release

Report cards are a separate academic record, not a new exam grade or a replacement for the existing result centre.

- An entitled full-workspace institution administrator chooses a period, class and historical enrolment, then selects one already released, candidate-visible result per assessment. Records must belong to the learner, institution, selected class and enrolment/period dates (institution time zone).
- A draft snapshots learner, class, period, source marks, recorded attendance counts and an optional administrator remark. No term grade, average, position, percentage attendance or missing-day estimate is invented.
- Publication requires the existing result-release authority and rejects changes to source evidence since draft creation. Withdrawal preserves the immutable revision and permits a new draft.
- The learner portal exposes only the learner's own published cards; a withheld or changed source result hides the card. All endpoints are private/no-store.
- The existing reserved report_cards entitlement is enforced; no commercial plan allocation is changed. Platform administrators may explicitly grant it to an active full workspace using the existing access configuration. Managed examination workspaces cannot use it.
- The first slice intentionally does not add teacher mark entry, institution-defined grading scales/weightings, bulk class publication, promotion decisions, transcripts or a server-generated PDF. These require separately agreed grading policy and publication rules; the current document supports browser print/save PDF.

No examination delivery, grading service, assessment or result schema changes are included.
