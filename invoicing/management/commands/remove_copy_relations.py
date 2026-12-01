from django.core.management.base import BaseCommand
from django.db import transaction
from django.db.models import Q

from invoicing.models import Invoice


class Command(BaseCommand):
    help = (
        "Removes the invoice relations that create_copy() made up to 14.2.0, when it related every "
        "copy to its original. Keeps those it still makes (Invoice.RELATED_COPY_TYPES: an advance or "
        "proforma invoice and the invoice settling it, an invoice and its credit note) and any of a "
        "credit note. Lists what it would remove unless --apply is given."
    )

    def add_arguments(self, parser):
        parser.add_argument('--apply', action='store_true', help='Remove them (default: only list them).')

    def handle(self, *args, **options):
        Relation = Invoice.related_invoices.through

        # the relations create_copy() still makes, in both directions, and any of a credit note
        kept = Q(from_invoice__type=Invoice.TYPE.CREDIT_NOTE) | Q(to_invoice__type=Invoice.TYPE.CREDIT_NOTE)
        for original_type, copy_type in Invoice.RELATED_COPY_TYPES:
            kept |= Q(from_invoice__type=original_type, to_invoice__type=copy_type)
            kept |= Q(from_invoice__type=copy_type, to_invoice__type=original_type)

        # symmetrical: each relation is stored twice, once in each direction
        relations = Relation.objects \
            .exclude(kept) \
            .select_related('from_invoice', 'to_invoice') \
            .order_by('from_invoice__date_issue', 'from_invoice__number', 'to_invoice__number')

        pairs = {}
        for relation in relations:
            pair = tuple(sorted([relation.from_invoice, relation.to_invoice], key=lambda invoice: invoice.pk))
            pairs[tuple(invoice.pk for invoice in pair)] = pair

        for first, second in pairs.values():
            self.stdout.write(f'{first.number} (#{first.pk}) <-> {second.number} (#{second.pk})')

        kept_count = (Relation.objects.count() - relations.count()) // 2

        if not options['apply']:
            self.stdout.write(self.style.WARNING(
                f'{len(pairs)} relations would be removed, {kept_count} kept. Run with --apply to remove them.'
            ))
            return

        with transaction.atomic():
            removed, _ = relations.delete()

        self.stdout.write(self.style.SUCCESS(f'Removed {len(pairs)} relations ({removed} rows), kept {kept_count}.'))
