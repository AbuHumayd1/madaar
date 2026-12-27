"""Integrity monitoring and incident records.

Signals are indicators for a person to review. Nothing here penalises a
candidate or changes a mark.
"""
from django.db import transaction
from django.db.models import Count
from rest_framework.exceptions import NotFound, ValidationError

from attempts.integrity import INTERRUPTION_SIGNALS, SUPPORTED_SIGNALS, interruption_limit
from attempts.models import Attempt
from audit.models import AuditEvent
from audit.services import record_event
from .models import IncidentEntry, IntegrityIncident

COPY_SIGNALS = frozenset({"copy_attempt", "cut_attempt", "select_all_attempt", "screenshot_key_attempt"})
TRANSITIONS = {
    "open": {"under_review", "resolved", "dismissed"},
    "under_review": {"resolved", "dismissed"},
    "resolved": {"under_review"},
    "dismissed": {"under_review"},
}


def monitor(assessment):
    """One row per attempt that produced a signal, most concerning first."""
    attempts = {str(a.pk): a for a in Attempt.objects.filter(
        assessment=assessment, institution=assessment.institution).select_related("candidate")}
    events = AuditEvent.objects.filter(
        institution=assessment.institution, resource_type=Attempt._meta.label_lower,
        resource_id__in=list(attempts),
        event_type__in=(*SUPPORTED_SIGNALS, "integrity_auto_submitted"),
    ).values("resource_id", "event_type").annotate(n=Count("pk")).order_by()
    counts = {}
    for event in events:
        counts.setdefault(event["resource_id"], {})[event["event_type"]] = event["n"]
    limit = interruption_limit()
    rows = []
    for key, signals in counts.items():
        attempt = attempts[key]
        interruptions = sum(signals.get(name, 0) for name in INTERRUPTION_SIGNALS)
        copying = sum(signals.get(name, 0) for name in COPY_SIGNALS)
        automatic = bool(signals.get("integrity_auto_submitted"))
        if not (interruptions or copying or automatic):
            continue
        rows.append({
            "attempt": attempt.pk, "candidate_id": attempt.candidate.candidate_id,
            "name": f"{attempt.candidate.first_name} {attempt.candidate.last_name}".strip(),
            "status": attempt.status, "interruptions": interruptions, "copy_attempts": copying,
            "auto_submitted": automatic,
            "level": "high" if automatic or interruptions >= limit else
                     "medium" if interruptions >= max(1, limit - 1) or copying >= 3 else "low",
        })
    order = {"high": 0, "medium": 1, "low": 2}
    rows.sort(key=lambda r: (order[r["level"]], -r["interruptions"], -r["copy_attempts"], r["attempt"]))
    return {"interruption_limit": limit, "rows": rows}


@transaction.atomic
def open_incident(viewer, assessment, data):
    attempt = None
    if data.get("attempt"):
        attempt = Attempt.objects.filter(pk=data["attempt"], assessment=assessment,
                                         institution=assessment.institution).first()
        if attempt is None:
            raise ValidationError({"attempt": "Choose an attempt from this assessment."})
    incident = IntegrityIncident.objects.create(
        institution=assessment.institution, assessment=assessment, attempt=attempt,
        category=data["category"], severity=data["severity"], summary=data["summary"], opened_by=viewer.user,
    )
    IncidentEntry.objects.create(incident=incident, author=viewer.user, note=data["summary"], to_status=incident.status)
    record_event(institution=assessment.institution, actor=viewer.user, event_type="integrity_incident_opened",
                 resource=incident, metadata={"assessment_id": assessment.pk, "severity": incident.severity})
    return incident


@transaction.atomic
def update_incident(viewer, assessment, pk, data):
    incident = IntegrityIncident.objects.select_for_update().filter(pk=pk, assessment=assessment).first()
    if incident is None:
        raise NotFound()
    before, after = incident.status, data.get("status") or incident.status
    if after != before:
        if after not in TRANSITIONS[before]:
            raise ValidationError({"status": "That status change is not allowed."})
        incident.status = after
    if data.get("severity"):
        incident.severity = data["severity"]
    incident.save()
    IncidentEntry.objects.create(
        incident=incident, author=viewer.user, note=data["note"],
        from_status=before if after != before else "", to_status=after if after != before else "",
    )
    record_event(institution=incident.institution, actor=viewer.user, event_type="integrity_incident_updated",
                 resource=incident, metadata={"status": incident.status, "severity": incident.severity})
    return incident
