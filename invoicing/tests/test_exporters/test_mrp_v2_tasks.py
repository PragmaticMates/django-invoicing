"""
Tests for the MRP v2 API task (invoicing/exporters/mrp/v2/tasks.py).
"""
from unittest.mock import Mock, patch

import pytest
import requests

from invoicing import settings as invoicing_settings
from invoicing.exporters.mrp.v2.list import IssuedInvoiceMrpListExporter
from invoicing.exporters.mrp.v2.managers import MrpIssuedManager
from invoicing.exporters.mrp.v2.tasks import send_invoices_to_mrp
from invoicing.models import Invoice

API_URL = 'https://mrp.example.com'
MRP_ERROR_RESPONSE = (
    b'<mrpEnvelope><body><mrpResponse><status><error>'
    b'<errorCode>-1</errorCode><errorMessage>Invoice already exists</errorMessage>'
    b'</error></status></mrpResponse></body></mrpEnvelope>'
)


@pytest.fixture
def mrp_api_url(monkeypatch):
    monkeypatch.setattr(
        invoicing_settings,
        'INVOICING_MANAGERS',
        {'invoicing.exporters.mrp.v2.managers.MrpIssuedManager': {'API_URL': API_URL}},
    )


@pytest.fixture
def export_user(django_user_model):
    return django_user_model.objects.create_user(username='exporter', email='exporter@example.com', password='x')


@pytest.fixture
def mrp_export(invoice_factory, item_factory, export_user):
    from outputs.models import Export

    invoices = [invoice_factory(origin=Invoice.ORIGIN.ISSUED) for _ in range(2)]
    for invoice in invoices:
        item_factory(invoice=invoice)

    exporter = IssuedInvoiceMrpListExporter(
        user=export_user,
        recipients=[export_user],
        params={},
        output_type=Export.OUTPUT_TYPE_STREAM,
        queryset=Invoice.objects.filter(id__in=[invoice.id for invoice in invoices]),
    )
    return exporter.save_export()


def mrp_response(content=b'<mrpEnvelope><body><mrpResponse/></body></mrpEnvelope>'):
    response = Mock(status_code=200, content=content, text=content.decode())
    response.headers = {'Content-Type': 'application/xml'}
    response.raise_for_status = Mock()
    return response


@pytest.mark.exporters
@pytest.mark.django_db
@pytest.mark.usefixtures('mrp_api_url')
class TestSendInvoicesToMrp:
    def test_returns_one_result_per_invoice(self, mrp_export):
        with patch.object(requests, 'post', return_value=mrp_response()) as post:
            results = send_invoices_to_mrp(mrp_export.id, MrpIssuedManager(), send_summary_email=False)

        assert post.call_count == 2
        assert [result['status'] for result in results] == ['success', 'success']
        assert {result['invoice_number'] for result in results} == set(
            Invoice.objects.values_list('number', flat=True)
        )

    def test_mrp_error_is_returned_and_recorded(self, mrp_export):
        from outputs.models import ExportItem

        with patch.object(requests, 'post', return_value=mrp_response(MRP_ERROR_RESPONSE)), patch(
            'invoicing.exporters.mrp.v2.tasks.export_item_changed'
        ) as export_item_changed:
            results = send_invoices_to_mrp(mrp_export.id, MrpIssuedManager(), send_summary_email=False)

        assert [result['status'] for result in results] == ['error', 'error']
        assert all('Invoice already exists' in result['error'] for result in results)
        assert {call.kwargs['result'] for call in export_item_changed.send.call_args_list} == {
            ExportItem.RESULT_FAILURE
        }

    def test_invoice_that_cannot_be_exported_fails_alone(self, mrp_export):
        failing, sent = Invoice.objects.order_by('id')
        get_invoice_element = IssuedInvoiceMrpListExporter.get_invoice_element

        def get_invoice_element_failing(exporter, invoice):
            if invoice == failing:
                raise AttributeError('broken invoice')
            return get_invoice_element(exporter, invoice)

        with patch.object(requests, 'post', return_value=mrp_response()) as post, patch.object(
            IssuedInvoiceMrpListExporter, 'get_invoice_element', get_invoice_element_failing
        ):
            results = send_invoices_to_mrp(mrp_export.id, MrpIssuedManager(), send_summary_email=False)

        assert post.call_count == 1
        assert {(result['invoice_number'], result['status']) for result in results} == {
            (failing.number, 'error'),
            (sent.number, 'success'),
        }
        assert 'broken invoice' in next(result['error'] for result in results if result['status'] == 'error')

    def test_fatal_error_marks_unsent_items_failed(self, mrp_export):
        from outputs.models import Export, ExportItem

        with patch.object(IssuedInvoiceMrpListExporter, 'export', side_effect=RuntimeError('boom')):
            results = send_invoices_to_mrp(mrp_export.id, MrpIssuedManager(), send_summary_email=False)

        mrp_export.refresh_from_db()
        assert results == []
        assert mrp_export.status == Export.STATUS_FAILED
        assert list(mrp_export.items.values_list('result', flat=True)) == [ExportItem.RESULT_FAILURE] * 2

    def test_summary_email_sent_by_default(self, mrp_export, mailoutbox):
        with patch.object(requests, 'post', return_value=mrp_response()):
            send_invoices_to_mrp(mrp_export.id, MrpIssuedManager())

        assert len(mailoutbox) == 1
        assert mailoutbox[0].to == ['exporter@example.com']

    def test_summary_email_skipped_when_disabled(self, mrp_export, mailoutbox):
        with patch.object(requests, 'post', return_value=mrp_response()):
            send_invoices_to_mrp(mrp_export.id, MrpIssuedManager(), send_summary_email=False)

        assert mailoutbox == []
