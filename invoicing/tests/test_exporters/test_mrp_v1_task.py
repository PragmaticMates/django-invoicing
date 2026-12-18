import io
import zipfile
from decimal import Decimal
from unittest.mock import Mock, patch

import pytest
import invoicing.exporters.mrp.v1.tasks as mrp_v1_tasks
from invoicing.exporters.mrp.v1.list import InvoiceXmlMrpListExporter
from invoicing.exporters.mrp.v1.managers import MrpV1Manager
from invoicing.models import Invoice


def _zip(export_files):
    """Real zip instead of the conftest stub of pragmatic's compress."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as archive:
        for export_file in export_files:
            archive.writestr(export_file['name'], export_file['content'])
    buffer.seek(0)
    return buffer


@pytest.mark.django_db
@pytest.mark.exporters
class TestMrpV1ExportMail:
    @pytest.fixture
    def user(self, django_user_model):
        return django_user_model.objects.create_user(username='mrp', email='mrp@example.com', password='x')

    @pytest.fixture
    def invoice(self, invoice_factory, item_factory):
        invoice = invoice_factory(origin=Invoice.ORIGIN.ISSUED)
        item_factory(invoice=invoice, quantity=Decimal('1'), unit_price=Decimal('100'))
        return invoice

    @staticmethod
    def mailed(mail_successful_export):
        """(filename, zip bytes) the task handed to the e-mail with the export."""
        mail_successful_export.assert_called_once()
        _, filename, content = mail_successful_export.call_args[0]
        return filename, content

    def test_zip_is_attached_under_the_exporter_filename(self, user, invoice):
        request = Mock(user=user, GET={})
        with patch.object(mrp_v1_tasks, 'compress', _zip), \
                patch.object(mrp_v1_tasks, 'mail_successful_export') as mail_successful_export:
            # the task runs synchronously (conftest)
            MrpV1Manager().export_list_mrp(request, queryset=Invoice.objects.filter(pk=invoice.pk))

        filename, content = self.mailed(mail_successful_export)
        assert filename == InvoiceXmlMrpListExporter.filename
        assert len(zipfile.ZipFile(io.BytesIO(content)).namelist()) == 3

    def test_task_queued_without_a_filename_falls_back_to_the_exporter_filename(self, user, invoice):
        """Jobs queued before the manager passed the filename still name the attachment."""
        exporter = InvoiceXmlMrpListExporter(user=user, recipients=[user], queryset=Invoice.objects.filter(pk=invoice.pk))
        export = exporter.save_export()

        with patch.object(mrp_v1_tasks, 'compress', _zip), \
                patch.object(mrp_v1_tasks, 'mail_successful_export') as mail_successful_export:
            mrp_v1_tasks.mail_exported_invoices_mrp_v1(
                export.id, exporter_subclass_paths=[f'{cls.__module__}.{cls.__qualname__}' for cls in MrpV1Manager.exporter_subclasses],
            )

        filename, _ = self.mailed(mail_successful_export)
        assert filename == InvoiceXmlMrpListExporter.filename
