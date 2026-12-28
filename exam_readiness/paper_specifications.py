"""Record staff-confirmed specifications from authorized paper editions."""
from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework.exceptions import ValidationError

from subjects.models import Subject
from .models import ObjectivePaperSpecification
from .advanced_services import lock_institution, audit
from .source_directory import validate_official_reference


def specifications(institution):
    return ObjectivePaperSpecification.objects.filter(institution=institution,subject__institution=institution).select_related("subject")


def spec_data(row):
    return {"id":f"local-{row.pk}","board":row.board,"edition":row.edition,"label":row.subject.name+" · "+row.paper_name,
            "subject_id":row.subject_id,"subject_kind":"local","questions":row.questions,"minutes":row.minutes,
            "options":row.options,"source":row.source_url,"source_reference":row.source_reference,
            "other_components":[],"staff_reviewed":True}


@transaction.atomic
def create_specification(institution, actor, data):
    institution=lock_institution(institution,actor)
    data=dict(data)
    subject=get_object_or_404(Subject,institution=institution,pk=data.pop("subject"))
    validate_official_reference(data["board"],data["source_url"])
    if specifications(institution).filter(subject=subject,board=data["board"],edition=data["edition"],paper_name=data["paper_name"]).exists():
        raise ValidationError("This paper edition is already registered; use a distinct source revision.")
    row=ObjectivePaperSpecification.objects.create(institution=institution,subject=subject,created_by=actor,**data)
    audit(institution,actor,row,"paper_specification_created")
    return row
