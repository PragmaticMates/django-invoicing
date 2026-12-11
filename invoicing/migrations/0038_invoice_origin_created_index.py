from invoicing.operations import AddIndexConcurrentlyOnPostgres
from django.db import migrations, models
from django.db.models import F


class Migration(migrations.Migration):
    """Built concurrently on PostgreSQL so that a large invoices table stays writable meanwhile."""

    atomic = False

    dependencies = [
        ('invoicing', '0037_invoice_number_indexes'),
    ]

    operations = [
        AddIndexConcurrentlyOnPostgres(
            model_name='invoice',
            index=models.Index('origin', F('created').desc(nulls_last=True), name='invoicing_origin_created_idx'),
        ),
    ]
