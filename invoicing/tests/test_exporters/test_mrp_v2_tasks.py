"""
Tests for the MRP v2 API task (invoicing/exporters/mrp/v2/tasks.py).
"""
from unittest.mock import Mock, patch

import django_filters
import pytest
import requests
from django.contrib.contenttypes.models import ContentType
from django.http import QueryDict
from outputs.mixins import FilterExporterMixin
from outputs.models import Export, ExportItem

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


class NotExportedFilter(django_filters.FilterSet):
    """A filter on the export state of the invoices, like "not sent to MRP yet" of a project."""
    not_exported = django_filters.BooleanFilter(method='filter_not_exported')

    class Meta:
        model = Invoice
        fields = []

    def filter_not_exported(self, queryset, name, value):
        if not value:
            return queryset

        exported = ExportItem.objects.filter(content_type=ContentType.objects.get_for_model(Invoice)).values('object_id')
        return queryset.exclude(pk__in=exported)


class FilteredMrpExporter(FilterExporterMixin, IssuedInvoiceMrpListExporter):
    filter_class = NotExportedFilter
    queryset = Invoice.objects.issued()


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

    def test_sends_the_invoices_of_the_export_although_its_filter_no_longer_selects_them(
        self, invoice_factory, item_factory, export_user
    ):
        """
        The export was started on the "not exported" invoices. Its own items, created when it was saved, make them
        exported, so the stored filter selects none of them any more: the job must send the export's items.
        """
        invoices = [invoice_factory(origin=Invoice.ORIGIN.ISSUED) for _ in range(2)]
        for invoice in invoices:
            item_factory(invoice=invoice)
        other = invoice_factory(origin=Invoice.ORIGIN.ISSUED)
        item_factory(invoice=other)

        exporter = FilteredMrpExporter(
            params=QueryDict('not_exported=true'), user=export_user, recipients=[export_user],
            output_type=Export.OUTPUT_TYPE_STREAM,
        )
        export = exporter.save_export()
        assert set(export.items.values_list('object_id', flat=True)) == {invoice.id for invoice in invoices + [other]}
        assert not FilteredMrpExporter(params=QueryDict('not_exported=true'), user=export_user, recipients=[]).get_queryset().exists()

        ExportItem.objects.filter(export=export, object_id=other.id).delete()

        with patch.object(requests, 'post', return_value=mrp_response()) as post, patch(
            'invoicing.exporters.mrp.v2.tasks._send_mail_with_summary'
        ), patch('invoicing.exporters.mrp.v2.tasks.export_item_changed') as item_changed:
            send_invoices_to_mrp(export.id, MrpIssuedManager())

        assert post.call_count == 2
        recorded = {call.kwargs['object_id']: call.kwargs['result'] for call in item_changed.send.call_args_list}
        assert recorded == {invoice.id: ExportItem.RESULT_SUCCESS for invoice in invoices}

    def test_unpinned_exporter_still_takes_its_queryset(self, invoice_factory, item_factory, export_user):
        invoice = invoice_factory(origin=Invoice.ORIGIN.ISSUED)
        item_factory(invoice=invoice)
        exporter = FilteredMrpExporter(params=QueryDict('not_exported=true'), user=export_user, recipients=[])

        assert list(exporter.get_export_queryset()) == [invoice]
