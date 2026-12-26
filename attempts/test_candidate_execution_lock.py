"""PostgreSQL regression for the candidate/attempt grading lock inversion."""
from concurrent.futures import ThreadPoolExecutor

from django.db import OperationalError, connection, connections, transaction
from django.test import TransactionTestCase, skipUnlessDBFeature

from candidates.models import Candidate
from institutions.models import Institution
from .locking import candidate_execution_lock


class CandidateExecutionLockTests(TransactionTestCase):
    @skipUnlessDBFeature("has_select_for_no_key_update")
    def test_execution_mutex_allows_fk_key_share_but_blocks_other_writers(self):
        institution = Institution.objects.create(name="Lock regression")
        candidate = Candidate.objects.create(
            institution=institution, candidate_id="LOCK-1",
            first_name="Synthetic", last_name="Candidate",
        )

        def competing_transaction(mode):
            try:
                with transaction.atomic():
                    with connections["default"].cursor() as cursor:
                        # KEY SHARE is the lock PostgreSQL takes for FK validation.
                        # NOWAIT makes the regression deterministic and bounded.
                        table = connection.ops.quote_name(Candidate._meta.db_table)
                        cursor.execute(
                            f"SELECT id FROM {table} WHERE id = %s FOR {mode} NOWAIT",
                            [candidate.pk],
                        )
                return True
            except OperationalError as exc:
                cause = exc.__cause__
                if getattr(cause, "sqlstate", getattr(cause, "pgcode", None)) != "55P03":
                    raise
                return False
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=1) as executor:
            with transaction.atomic():
                candidate_execution_lock(Candidate.objects.all()).get(pk=candidate.pk)
                self.assertTrue(executor.submit(competing_transaction, "KEY SHARE").result(timeout=10))
                self.assertFalse(executor.submit(competing_transaction, "NO KEY UPDATE").result(timeout=10))
                self.assertFalse(executor.submit(competing_transaction, "UPDATE").result(timeout=10))
