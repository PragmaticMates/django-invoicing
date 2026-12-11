"""invoicing works without django-outputs (the "exporters" extra): only the exports are off."""
import subprocess
import sys
from pathlib import Path

SCRIPT = """
import django
django.setup()
from django.core.management import call_command
call_command('check')
import invoicing.admin
from invoicing import settings as invoicing_settings
from invoicing.models import Invoice
assert not invoicing_settings.OUTPUTS_INSTALLED
assert invoicing_settings.INVOICING_MANAGERS == {}
assert 'export_items' not in [f.name for f in Invoice._meta.get_fields()]
print('ok')
"""


def test_invoicing_starts_without_django_outputs():
    root = Path(__file__).resolve().parents[2]
    result = subprocess.run(
        [sys.executable, '-c', SCRIPT],
        cwd=root,
        env={'DJANGO_SETTINGS_MODULE': 'invoicing.tests.settings_without_outputs', 'PYTHONPATH': str(root),
             'PATH': '/usr/bin:/bin'},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip().endswith('ok')


MIGRATE = """
import django
django.setup()
from django.core.management import call_command
from django.db import connection
call_command('migrate', verbosity=0)
indexes = connection.introspection.get_constraints(connection.cursor(), 'invoicing_invoices')
assert {'invoicing_number_idx', 'invoicing_origin_created_idx'} <= set(indexes), sorted(indexes)
from datetime import date
from decimal import Decimal
from invoicing.models import Invoice, Item
invoice = Invoice(date_issue=date(2026, 1, 5), date_tax_point=date(2026, 1, 5), date_due=date(2026, 1, 5),
                  currency='EUR', language='en', payment_method='PAYMENT_CARD', customer_name='C', customer_country='SK')
invoice.set_supplier_data({'name': 'S', 'country_code': 'SK', 'vat_id': 'SK2023537813',
                           'bank': {'name': '', 'street': '', 'zip': '', 'city': '', 'country_code': '', 'iban': '', 'swift_bic': ''}})
invoice.save()
Item.objects.create(invoice=invoice, title='x', unit_price=Decimal('4.88'), tax_rate=Decimal('23'))
Item.objects.create(invoice=invoice, title='y', unit_price=Decimal('10.00'), tax_rate=Decimal('23'), discount=Decimal('10'))
invoice.refresh_from_db()
assert (invoice.vat, invoice.total) == (Decimal('3.19'), Decimal('17.07')), (invoice.vat, invoice.total)  # no integer division
from django.contrib.auth import get_user_model
from django.test import Client
from django.test.utils import setup_test_environment
setup_test_environment()
client = Client()
client.force_login(get_user_model().objects.create_superuser('admin', 'admin@example.com', 'x'))
for url in ('/admin/invoicing/invoice/', f'/admin/invoicing/invoice/{invoice.pk}/change/'):
    response = client.get(url)
    assert response.status_code == 200, (url, response.status_code)
print('ok')
"""


def test_migrations_run_on_sqlite():
    """The concurrent index migrations (PostgreSQL) build plain indexes on other databases, the VAT
    summary computes VAT there too, and the admin lists and shows invoices without django-outputs."""
    root = Path(__file__).resolve().parents[2]
    result = subprocess.run(
        [sys.executable, '-c', MIGRATE],
        cwd=root,
        env={'DJANGO_SETTINGS_MODULE': 'invoicing.tests.settings_without_outputs', 'PYTHONPATH': str(root),
             'PATH': '/usr/bin:/bin'},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip().endswith('ok')
