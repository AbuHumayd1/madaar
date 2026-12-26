from django.core.management.base import BaseCommand, CommandError
from rest_framework.exceptions import APIException

from assessments.models import Assessment
from attempts.services import prepare_papers


class Command(BaseCommand):
    help = "Prepare candidates' question order before an access-code exam opens."

    def add_arguments(self, parser):
        parser.add_argument("assessment_id", type=int)

    def handle(self, *args, **options):
        try:
            count = prepare_papers(options["assessment_id"])
        except Assessment.DoesNotExist:
            raise CommandError("Exam not found.")
        except APIException as error:
            raise CommandError(str(error.detail))
        self.stdout.write(f"Prepared {count} paper(s).")
