# Institutional exam access

Apply assessments migration 0007 before enabling the integration. Keep MADAAR_PORTALS unset to disable partner endpoints. Set it on the server only to JSON shaped like the following example, with actual IDs and a unique random key of at least 32 bytes per partner.

    {"dic":{"institution":12,"admin":31,"exams":[42],"key":"<shared random key>"}}

Use an active institution administrator membership. Existing managed-exam platform restrictions still apply. Use a dedicated Quick Exam with access code delivery, Quick access enabled and a published exam window. Enable registration before participants start. A draft may accept registrations before scheduling. Registration closes at the first attempt. Pick the desired result visibility before approval. Only published scores appear in the portal. Leave exams on the allowlist for results. Revoking the partner prevents new launches and result queries. Revoke active sessions with normal Quick controls if required.

The server posts JSON to /api/v1/quick-exam/portal/ with X-Portal, X-Time (Unix seconds) and X-Signature (hex HMAC-SHA256 of portal-v1.PARTNER.TIME. followed by exact JSON bytes). Require HTTPS. Do not log request bodies, signatures or launch links. Commands use exam, action and an opaque 64-character hexadecimal subject. Register also takes name. Status reads the latest attempt. Roster omits subject and returns only partner-linked candidates for that exam. Launch returns a 60-second single-use ticket. Open /take-exam/portal#TICKET on the player origin. The player strips the fragment, redeems it under CSRF protection and uses existing exam cookies. The dic return destination is fixed to the Dawana Camper Portal.

Rehearse with a synthetic cohort first. Verify two distinct campers, a repeated registration, expired launch, interrupted attempt, submission, publication, withholding and return on the intended devices. Keep a separate Quick Exam per cohort. No additional hosting service is required.
