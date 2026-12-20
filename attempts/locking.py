"""Row-scoped execution locks; shared state remains stable against lifecycle writers."""
from django.db import connections, NotSupportedError
from django.db.models import prefetch_related_objects
from django.db.transaction import TransactionManagementError


def shared_row(model, pk, *, using="default"):
    connection = connections[using]
    if not connection.in_atomic_block:
        raise TransactionManagementError("Shared authorization reads require an atomic block.")
    if connection.vendor == "sqlite":
        # SQLite has no row-lock protocol; concurrency tests must use the real backend.
        return model.objects.using(using).get(pk=pk)
    suffix = {"mysql": "LOCK IN SHARE MODE", "postgresql": "FOR SHARE"}.get(connection.vendor)
    if suffix is None:
        raise NotSupportedError("Shared authorization locking is unsupported on this backend.")
    quote = connection.ops.quote_name
    sql = f"SELECT * FROM {quote(model._meta.db_table)} WHERE {quote(model._meta.pk.column)} = %s {suffix}"
    rows = list(model.objects.raw(sql, [pk], using=using))
    if not rows:
        raise model.DoesNotExist()
    return rows[0]


def locked_get(queryset, **filters):
    """Lock only the requested model, including on backends without FOR UPDATE OF."""
    connection = connections[queryset.db]
    if connection.features.has_select_for_update_of:
        return queryset.select_for_update(of=("self",)).get(**filters)
    # Resolve ownership first; the locking query itself has no joins.
    pk = queryset.filter(**filters).values_list("pk", flat=True).get()
    locked = queryset.model.objects.using(queryset.db).select_for_update().get(pk=pk)
    # Recheck ownership after waiting, retaining the current row from the locking read.
    if not queryset.filter(**filters).filter(pk=pk).exists():
        raise queryset.model.DoesNotExist()
    if queryset.query.select_related:
        prefetch_related_objects([locked], *queryset.query.select_related)
    return locked


def candidate_execution_lock(queryset):
    """Serialize candidate writers without blocking grading foreign-key checks.

    PostgreSQL FOR NO KEY UPDATE conflicts with candidate mutations and other
    execution locks, but permits KEY SHARE acquired by foreign-key validation.
    Full FOR UPDATE here can deadlock with a grading worker holding Attempt
    while its deferred candidate FK is checked at commit.
    """
    connection = connections[queryset.db]
    if connection.features.has_select_for_no_key_update:
        return queryset.select_for_update(no_key=True)
    return queryset.select_for_update()
