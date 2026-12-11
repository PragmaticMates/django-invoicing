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
print('ok')
"""


def test_migrations_run_on_sqlite():
    """The concurrent index migrations (PostgreSQL) build plain indexes on other databases."""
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
