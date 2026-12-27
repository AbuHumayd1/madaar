# Sprint 6: Assessment Intelligence and Integrity

## What it adds
- `/app/insights`: examination, question, distractor, class, subject and learner analytics, with learning gaps by topic and objective.
- Regrading and moderation: propose, preview, approve by a second administrator, revert. Every changed score is recorded.
- Integrity: activity signals per attempt and incident records with an append-only timeline.

## Who can do what
| Role | Analytics | Marking and integrity | Approve corrections |
| --- | --- | --- | --- |
| Institution or platform administrator | All | Yes | Yes, not their own |
| Examiner | All | Yes (propose) | No |
| Teacher | Assigned class and subject, and exams they created | No | No |
| Candidate | None | None | None |

In managed-examination workspaces, institution users see aggregates but no answer key or options, and cannot change marks.

## How scores are counted
- Each learner counts once per examination: their latest marked attempt.
- Question warnings need at least 10 responses. Discrimination compares the top and bottom 27%.

## Shared interface for academic records and report cards
- `results.Result` remains the only source of a score. An approved correction updates it in place.
- `intelligence.ResultRevision` holds the before and after values. A report card that was already issued
  should compare its stored values with `Result`, or read revisions newer than its issue time.
- `mark_attempt(..., allow_publish=False)` re-marks without releasing a provisional result.

## Limitations
- Integrity signals come from the browser. They are not proof, and there is no camera or device proctoring.
- A correction re-marks inside the request: at most `INTELLIGENCE_REGRADE_LIMIT` attempts (default 500),
  and only when no attempt on that examination is in progress.
- Objective question types only. There is no manual essay marking.
- Excluding a question from the total is not offered, because pass marks are absolute; use full marks.
- A second administrator is required, so a workspace with one administrator cannot approve corrections
  without platform help.
- Analytics are computed on request and have not been load tested.
