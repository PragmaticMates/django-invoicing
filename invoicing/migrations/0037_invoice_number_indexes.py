from invoicing.operations import AddIndexConcurrentlyOnPostgres
from django.db import migrations, models


class Migration(migrations.Migration):
    """Built concurrently on PostgreSQL so that a large invoices table stays writable meanwhile."""

    atomic = False

    dependencies = [
        ('invoicing', '0036_einvoicing_fields'),
    ]

    operations = [
        AddIndexConcurrentlyOnPostgres(
            model_name='invoice',
            index=models.Index(fields=['number'], name='invoicing_number_idx'),
        ),
        AddIndexConcurrentlyOnPostgres(
            model_name='invoice',
            index=models.Index(fields=['number'], name='invoicing_number_like_idx', opclasses=['varchar_pattern_ops']),
        ),
    ]
