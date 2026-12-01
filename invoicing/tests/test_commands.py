"""
Tests for the management commands.
"""
import pytest
from django.core.management import call_command

from invoicing.models import Invoice


@pytest.mark.django_db
def test_remove_copy_relations(invoice_factory):
    original, copy, credited = invoice_factory(), invoice_factory(), invoice_factory()
    credit_note = invoice_factory(type=Invoice.TYPE.CREDIT_NOTE)
    advance, next_advance, settlement = (
        invoice_factory(type=Invoice.TYPE.ADVANCE), invoice_factory(type=Invoice.TYPE.ADVANCE), invoice_factory()
    )
    copy.related_invoices.set([original])
    credit_note.related_invoices.set([credited])
    next_advance.related_invoices.set([advance])
    settlement.related_invoices.set([advance])
    proforma, proforma_settlement = invoice_factory(type=Invoice.TYPE.PROFORMA), invoice_factory()
    proforma_settlement.related_invoices.set([proforma])

    call_command('remove_copy_relations')  # only lists
    assert original.related_invoices.exists()

    call_command('remove_copy_relations', '--apply')

    assert not original.related_invoices.exists()
    assert not copy.related_invoices.exists()
    assert list(credit_note.related_invoices.all()) == [credited]
    assert list(advance.related_invoices.all()) == [settlement]
    assert list(proforma.related_invoices.all()) == [proforma_settlement]
