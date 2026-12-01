from django.core.management.base import BaseCommand
from django.db import transaction
from django.db.models import Q

from invoicing.models import Invoice


class Command(BaseCommand):
    help = (
        "Removes the invoice relations that create_copy() made up to 14.2.0, when it related every "
        "copy to its original. Keeps those of credit notes, and those of an advance or proforma "
        "invoice and the invoice settling it. Lists what it would remove unless --apply is given."
    )

    def add_arguments(self, parser):
        parser.add_argument('--apply', action='store_true', help='Remove them (default: only list them).')

    def handle(self, *args, **options):
        Relation = Invoice.related_invoices.through
        TYPE = Invoice.TYPE
        SETTLED = [TYPE.ADVANCE, TYPE.PROFORMA]  # settled by an invoice

        # symmetrical: each relation is stored twice, once in each direction
        relations = Relation.objects \
            .exclude(Q(from_invoice__type=TYPE.CREDIT_NOTE) | Q(to_invoice__type=TYPE.CREDIT_NOTE)) \
            .exclude(from_invoice__type__in=SETTLED, to_invoice__type=TYPE.INVOICE) \
            .exclude(from_invoice__type=TYPE.INVOICE, to_invoice__type__in=SETTLED) \
            .select_related('from_invoice', 'to_invoice') \
            .order_by('from_invoice__date_issue', 'from_invoice__number', 'to_invoice__number')

        pairs = {}
        for relation in relations:
            pair = tuple(sorted([relation.from_invoice, relation.to_invoice], key=lambda invoice: invoice.pk))
            pairs[tuple(invoice.pk for invoice in pair)] = pair

        for first, second in pairs.values():
            self.stdout.write(f'{first.number} (#{first.pk}) <-> {second.number} (#{second.pk})')

        kept = Relation.objects.count() - relations.count()

        if not options['apply']:
            self.stdout.write(self.style.WARNING(
                f'{len(pairs)} relations would be removed, {kept // 2} kept (credit notes, advance and proforma '
                f'invoices and their invoices). Run with --apply to remove them.'
            ))
            return

        with transaction.atomic():
            removed, _ = relations.delete()

        self.stdout.write(self.style.SUCCESS(
            f'Removed {len(pairs)} relations ({removed} rows), kept {kept // 2} (credit notes, advance and proforma '
            f'invoices and their invoices).'
        ))
