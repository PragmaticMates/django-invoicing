from __future__ import division  # TODO: refactor

from decimal import Decimal

from django.conf import settings
from django.contrib.contenttypes.fields import GenericRelation
from django.core.validators import EMPTY_VALUES, MaxValueValidator, MinValueValidator
from django.db import models, transaction
from django.db.models import F, JSONField, Max, Sum
from django.urls import reverse
from django.utils.timezone import now
from django.utils.functional import cached_property
from django.utils.module_loading import import_string
from django.utils.translation import gettext_lazy as _

from django_countries.fields import CountryField
from djmoney.forms.widgets import CURRENCY_CHOICES
from internationalflavor.vat_number import VATNumberField
from localflavor.generic.models import IBANField, BICField
from model_utils import Choices
from model_utils.fields import MonitorField

from invoicing import settings as invoicing_settings
from invoicing.querysets import InvoiceQuerySet, ItemQuerySet
from invoicing.taxation import TaxationPolicy
from invoicing.taxation.eu import EUTaxationPolicy
from invoicing.utils import deprecated
from invoicing.einvoicing.vat import VatCategory


def default_supplier(attribute_lookup):
    supplier = getattr(settings, 'INVOICING_SUPPLIER', None)

    if not supplier:
        return None

    lookup_object = supplier
    for attribute in attribute_lookup.split('.'):
        lookup_object = lookup_object.get(attribute, None)

    return lookup_object


class Invoice(models.Model):
    """
    Model representing Invoice itself.
    It keeps all necessary information described at https://www.gov.uk/vat-record-keeping/vat-invoices
    """
    COUNTER_PERIOD = Choices(
        ('DAILY', _('daily')),
        ('MONTHLY', _('monthly')),
        ('YEARLY', _('yearly')),
        ('INFINITE', _('infinite'))
    )

    TYPE = Choices(
        ('INVOICE', _(u'Invoice')),
        ('ADVANCE', _(u'Advance invoice')),
        ('PROFORMA', _(u'Proforma invoice')),
        ('CREDIT_NOTE', _(u'Credit note'))
    )

    # (original type, copy type) of the copies create_copy() relates to their original
    RELATED_COPY_TYPES = {
        (TYPE.ADVANCE, TYPE.INVOICE),
        (TYPE.PROFORMA, TYPE.INVOICE),
        (TYPE.INVOICE, TYPE.CREDIT_NOTE),
    }

    STATUS = Choices(
        ('NEW', _(u'new')),
        ('SENT', _(u'sent')),
        ('RETURNED', _(u'returned')),
        ('CANCELED', _(u'canceled')),
        ('PAID', _(u'paid')),
        ('CREDITED', _(u'credited')),
        ('IN_COLLECTION', _(u'in collection')),
        ('UNCOLLECTIBLE', _(u'uncollectible')),
    )

    PAYMENT_METHOD = Choices(
        ('BANK_TRANSFER', _(u'bank transfer')),
        ('CASH', _(u'cash')),
        ('CASH_ON_DELIVERY', _(u'cash on delivery')),
        ('PAYMENT_CARD', _(u'payment card'))
    )

    DELIVERY_METHOD = Choices(
        ('PERSONAL_PICKUP', _(u'personal pickup')),
        ('MAILING', _(u'mailing')),
        ('DIGITAL', _(u'digital')),
    )

    CONSTANT_SYMBOL = Choices(
        ('0001', _(u'0001 - Payments for goods based on legal and executable decision from legal authority')),
        ('0008', _(u'0008 - Cashless payments for goods')),
        ('0038', _(u'0038 - Cashless funds for wages')),
        ('0058', _(u'0058 - Cashless penalty and delinquency charges')),
        ('0068', _(u'0068 - Transfer of funds for wages and other personal costs')),
        ('0138', _(u'0138 - Cashless deductions at source')),
        ('0168', _(u'0168 - Cashless payments in loans')),
        ('0178', _(u'0178 - Sales from provided services')),
        ('0298', _(u'0298 - Other cashless transfers')),
        ('0304', _(u'0304 - Prior payments for services')),
        ('0308', _(u'0308 - Cashless payments for services')),
        ('0358', _(u'0358 - Payments dedicated to payout through post offices')),
        ('0379', _(u'0379 - Other income, income from postal order')),
        ('0498', _(u'0498 - Payments in loans')),
        ('0558', _(u'0558 - Cashless other financial payments')),
        ('0934', _(u'0934 - Benefits - prior payments')),
        ('0968', _(u'0968 - Other cashless transfers')),
        ('1144', _(u'1144 - Prior payment - advance')),
        ('1148', _(u'1148 - Payment - current advance')),
        ('1744', _(u'1744 - Accounting of tax at income tax of physical body and corporate body')),
        ('1748', _(u'1748 - Income tax of physical body and corporate body based on declared tax year')),
        ('3118', _(u'3118 - Insurance and empl. contrib. to insur. co. and the Labor Office')),
        ('3344', _(u'3344 - Penalty from message - prior')),
        ('3348', _(u'3348 - Penalty from message')),
        ('3354', _(u'3354 - Insurance payments by insurance companies')),
        ('3558', _(u'3558 - Cashless insurance payments by insurance companies')),
        ('8147', _(u'8147 - Payment (posted together with the instruction)'))
    )

    ORIGIN = Choices(
        ('RECEIVED', _('received invoice')),
        ('ISSUED', _('issued invoice')),
    )

    # General information
    origin = models.CharField(_(u'origin'), max_length=8, choices=ORIGIN, default=ORIGIN.ISSUED)
    type = models.CharField(_(u'type'), max_length=11, choices=TYPE, default=TYPE.INVOICE)
    sequence = models.IntegerField(_(u'sequence'), db_index=True, blank=True)
    number = models.CharField(_(u'number'), max_length=128, blank=True)
    status = models.CharField(_(u'status'), choices=STATUS, max_length=13, default=STATUS.NEW)
    subtitle = models.CharField(_(u'subtitle'), max_length=255, blank=True)
    related_document = models.CharField(_(u'related document'), max_length=100, blank=True)
    related_invoices = models.ManyToManyField(to='self', verbose_name=_(u'related invoices'), blank=True)
    language = models.CharField(_(u'language'), max_length=2, choices=invoicing_settings.LANGUAGES)
    note = models.CharField(_(u'note'), max_length=255, blank=True, default=_(u'Thank you for using our services.'))
    date_issue = models.DateField(_(u'issue date'))
    date_tax_point = models.DateField(_(u'tax point date'), help_text=_(u'time of supply'))
    date_due = models.DateField(_(u'due date'), help_text=_(u'payment till'))
    date_sent = MonitorField(monitor='status', when=[STATUS.SENT], verbose_name=_(u'date sent'),
                             blank=True, null=True, default=None)
    date_paid = MonitorField(monitor='status', when=[STATUS.PAID], verbose_name=_(u'date paid'),
                             blank=True, null=True, default=None)
    date_reminder_sent = models.DateTimeField(verbose_name=_(u'date reminder sent'),
                                              blank=True, null=True, default=None)

    # Payment details
    currency = models.CharField(_(u'currency'), max_length=3, choices=CURRENCY_CHOICES)
    credit = models.DecimalField(_(u'credit'), max_digits=10, decimal_places=2, default=0)
    already_paid = models.DecimalField(_(u'already paid'), max_digits=10, decimal_places=2, default=0,
        validators=[MinValueValidator(0)])

    payment_method = models.CharField(_(u'payment method'), choices=PAYMENT_METHOD, max_length=16)
    constant_symbol = models.CharField(_(u'constant symbol'), max_length=4, choices=CONSTANT_SYMBOL, blank=True)
    variable_symbol = models.PositiveIntegerField(_(u'variable symbol'),
        validators=[MinValueValidator(0), MaxValueValidator(9999999999)],
        blank=True, null=True, default=None)
    specific_symbol = models.PositiveIntegerField(_(u'specific symbol'),
        validators=[MinValueValidator(0), MaxValueValidator(9999999999)],
        blank=True, null=True, default=None)
    reference = models.CharField(_(u'reference'), max_length=140, blank=True)
    buyer_reference = models.CharField(_(u'buyer reference'), max_length=255, blank=True,
        help_text=_(u'identifier assigned by the customer, e.g. a purchase order or contact (EN 16931 BT-10)'))

    bank_name = models.CharField(_(u'bank name'), max_length=255, blank=True)
    bank_street = models.CharField(_(u'bank street and number'), max_length=255, blank=True)
    bank_zip = models.CharField(_(u'bank ZIP'), max_length=255, blank=True)
    bank_city = models.CharField(_(u'bank city'), max_length=255, blank=True)
    bank_country = CountryField(_(u'bank country'), max_length=2, blank=True)
    bank_iban = IBANField(verbose_name=_(u'Account number (IBAN)'), default=None)
    bank_swift_bic = BICField(verbose_name=_(u'Bank SWIFT / BIC'), blank=True)

    # Supplier details
    supplier_name = models.CharField(_(u'supplier name'), max_length=255, default=None)
    supplier_street = models.CharField(_(u'supplier street and number'), max_length=255, blank=True)
    supplier_zip = models.CharField(_(u'supplier ZIP'), max_length=255, blank=True)
    supplier_city = models.CharField(_(u'supplier city'), max_length=255, blank=True)
    supplier_country = CountryField(_(u'supplier country'), default=None)
    supplier_registration_id = models.CharField(_(u'supplier Reg. No.'), max_length=255, blank=True)
    supplier_tax_id = models.CharField(_(u'supplier Tax No.'), max_length=255, blank=True)
    supplier_vat_id = VATNumberField(verbose_name=_(u'supplier VAT No.'), blank=True)
    supplier_additional_info = JSONField(_(u'supplier additional information'),
        blank=True, null=True, default=None)  # for example www or legal matters
    supplier_endpoint_scheme = models.CharField(_(u'supplier electronic address scheme'), max_length=4, blank=True,
        help_text=_(u'e.g. 0245 for a Slovak DIČ'))
    supplier_endpoint_id = models.CharField(_(u'supplier electronic address'), max_length=64, blank=True)

    # Contact details
    issuer_name = models.CharField(_(u'issuer name'), max_length=255, blank=True)
    issuer_email = models.EmailField(_(u'issuer email'), blank=True)
    issuer_phone = models.CharField(_(u'issuer phone'), max_length=255, blank=True)

    # Customer details
    customer_name = models.CharField(_(u'customer name'), max_length=255)
    customer_street = models.CharField(_(u'customer street and number'), max_length=255, blank=True)
    customer_zip = models.CharField(_(u'customer ZIP'), max_length=255, blank=True)
    customer_city = models.CharField(_(u'customer city'), max_length=255, blank=True)
    customer_country = CountryField(_(u'customer country'))
    customer_registration_id = models.CharField(_(u'customer Reg. No.'), max_length=255, blank=True)
    customer_tax_id = models.CharField(_(u'customer Tax No.'), max_length=255, blank=True)
    customer_vat_id = VATNumberField(verbose_name=_(u'customer VAT No.'), blank=True)
    customer_additional_info = JSONField(_(u'customer additional information'),
        blank=True, null=True, default=None)
    customer_endpoint_scheme = models.CharField(_(u'customer electronic address scheme'), max_length=4, blank=True,
        help_text=_(u'e.g. 0245 for a Slovak DIČ'))
    customer_endpoint_id = models.CharField(_(u'customer electronic address'), max_length=64, blank=True)
    customer_email = models.EmailField(_(u'customer email'), blank=True)
    customer_phone = models.CharField(_(u'customer phone'), max_length=255, blank=True)

    # Shipping details
    shipping_name = models.CharField(_(u'shipping name'), max_length=255, blank=True)
    shipping_street = models.CharField(_(u'shipping street and number'), max_length=255, blank=True)
    shipping_zip = models.CharField(_(u'shipping ZIP'), max_length=255, blank=True)
    shipping_city = models.CharField(_(u'shipping city'), max_length=255, blank=True)
    shipping_country = CountryField(_(u'shipping country'), blank=True)

    # Delivery details
    delivery_method = models.CharField(_(u'delivery method'), choices=DELIVERY_METHOD, max_length=15,
        default=DELIVERY_METHOD.PERSONAL_PICKUP)

    # sums (auto calculated fields)
    total = models.DecimalField(_(u'total'), max_digits=10, decimal_places=2,
        blank=True, default=0)
    vat = models.DecimalField(_(u'VAT'), max_digits=10, decimal_places=2,
        blank=True, null=True, default=0)

    # VAT exemption (EN 16931 BT-120/121), for items not taxed at a standard or zero rate
    vat_exemption_reason = models.CharField(_(u'VAT exemption reason'), max_length=255, blank=True)
    vat_exemption_reason_code = models.CharField(_(u'VAT exemption reason code'), max_length=30, blank=True,
        help_text=_(u'VATEX code, e.g. VATEX-EU-AE'))

    # Other
    if invoicing_settings.OUTPUTS_INSTALLED:  # exports (django-outputs) are optional
        export_items = GenericRelation('outputs.ExportItem', related_query_name='invoice')
    attachments = JSONField(_(u'attachments'),
        blank=True, null=True, default=None)
    created = models.DateTimeField(_(u'created'), auto_now_add=True)
    modified = models.DateTimeField(_(u'modified'), auto_now=True)
    objects = InvoiceQuerySet.as_manager()

    class Meta:
        db_table = 'invoicing_invoices'
        verbose_name = _(u'invoice')
        verbose_name_plural = _(u'invoices')
        ordering = ('date_issue', 'sequence')
        default_permissions = ('list', 'view', 'add', 'change', 'delete')
        indexes = [
            # named explicitly: db_index=True would generate invoicing_invoices_number_37651db0, which since
            # 0012_rename_number_to_sequence is the name of the index on sequence
            models.Index(fields=['number'], name='invoicing_number_idx'),
            models.Index(fields=['number'], name='invoicing_number_like_idx', opclasses=['varchar_pattern_ops']),
            # the newest issued or received invoices first, as in ORDER BY created DESC NULLS LAST
            models.Index('origin', F('created').desc(nulls_last=True), name='invoicing_origin_created_idx'),
        ]

    def __str__(self):
        return self.number

    def __unicode__(self):
        return self.number

    @transaction.atomic
    def save(self, **kwargs):
        if self.sequence in EMPTY_VALUES:
            self.sequence = Invoice.get_next_sequence(
                type=self.type,
                important_date=self.date_issue,
                number_prefix=getattr(self, 'number_prefix', None),
                generator=getattr(self, 'sequence_generator', None),
                fill_gaps=getattr(self, 'fill_sequence_gaps', None))
        if self.number in EMPTY_VALUES:
            self.number = self._get_number()

        return super(Invoice, self).save(**kwargs)

    def get_absolute_url(self):
        return getattr(settings, 'INVOICING_INVOICE_ABSOLUTE_URL',
            lambda invoice: reverse('invoicing:invoice_detail', args=(invoice.pk,))
        )(self)

    @staticmethod
    def get_next_sequence(type, important_date, number_prefix=None, related_invoices=None, generator=None, fill_gaps=None):
        """
        Returns next invoice sequence based on ``settings.INVOICING_SEQUENCE_GENERATOR``.

        ``fill_gaps`` is forwarded to the generator only when explicitly given, so that
        custom generators without that argument keep working.
        """

        if not generator:
            generator = getattr(settings, 'INVOICING_SEQUENCE_GENERATOR', 'invoicing.helpers.sequence_generator')
            generator = import_string(generator)

        kwargs = {
            'type': type,
            'important_date': important_date,
            'number_prefix': number_prefix,
            'counter_period': None,
            'related_invoices': related_invoices
        }

        if fill_gaps is not None:
            kwargs['fill_gaps'] = fill_gaps

        return generator(**kwargs)

    def _get_number(self):
        """
        Returns next invoice sequence based on ``settings.INVOICING_NUMBER_FORMATTER``.
        """

        if hasattr(self, 'number_formatter'):
            formatter = self.number_formatter
        else:
            formatter = getattr(settings, 'INVOICING_NUMBER_FORMATTER', 'invoicing.helpers.number_formatter')
            formatter = import_string(formatter)

        return formatter(self)

    def get_tax_rate(self):
        if self.taxation_policy:
            # There is taxation policy -> get tax rate
            return self.taxation_policy.get_tax_rate_by_invoice(self)
        else:
            supplier_country_code = self.supplier_country.code if self.supplier_country else None

            # If there is not any special taxation policy, set default tax rate
            return TaxationPolicy.get_default_tax(supplier_country_code, self.date_tax_point)

    @property
    def taxation_policy(self):
        taxation_policy = getattr(settings, 'INVOICING_TAXATION_POLICY', None)

        if taxation_policy is not None:
            return import_string(taxation_policy)

        # Check if supplier is from EU
        if self.supplier_country:
            if EUTaxationPolicy.is_in_EU(self.supplier_country.code):
                return EUTaxationPolicy

        return None

    @property
    def is_received(self):
        return self.origin == Invoice.ORIGIN.RECEIVED

    @property
    def is_issued(self):
        return self.origin == Invoice.ORIGIN.ISSUED

    @property
    def is_overdue(self):
        if self.total == 0:
            return False

        if self.status in [self.STATUS.PAID, self.STATUS.CANCELED, self.STATUS.CREDITED]:
            return False

        if self.type == self.TYPE.CREDIT_NOTE:
            return False

        return self.date_due < now().date()

    @property
    def overdue_days(self):
        return (now().date() - self.date_due).days

    @property
    def days_to_overdue(self):
        return (self.date_due - now().date()).days

    @property
    def payment_term(self):
        return (self.date_due - self.date_issue).days if self.total > 0 else 0

    def set_supplier_data(self, supplier):
        self.supplier_name = supplier.get('name')
        self.supplier_street = supplier.get('street', '')
        self.supplier_zip = supplier.get('zip', '')
        self.supplier_city = supplier.get('city', '')
        self.supplier_country = supplier.get('country_code')
        self.supplier_registration_id = supplier.get('registration_id', '')
        self.supplier_tax_id = supplier.get('tax_id', '')
        self.supplier_vat_id = supplier.get('vat_id', '')
        self.supplier_additional_info = supplier.get('additional_info', None)
        self.supplier_endpoint_scheme = supplier.get('endpoint_scheme', '')
        self.supplier_endpoint_id = supplier.get('endpoint_id', '')

        bank = supplier.get('bank')
        self.bank_name = bank.get('name')
        self.bank_street = bank.get('street')
        self.bank_zip = bank.get('zip')
        self.bank_city = bank.get('city')
        self.bank_country = bank.get('country_code')
        self.bank_iban = bank.get('iban')
        self.bank_swift_bic = bank.get('swift_bic')

    def set_customer_data(self, customer):
        self.customer_name = customer.get('name')
        self.customer_street = customer.get('street', '')
        self.customer_zip = customer.get('zip', '')
        self.customer_city = customer.get('city', '')
        self.customer_country = customer.get('country_code')
        self.customer_registration_id = customer.get('registration_id', '')
        self.customer_tax_id = customer.get('tax_id', '')
        self.customer_vat_id = customer.get('vat_id', '')
        self.customer_additional_info = customer.get('additional_info', None)
        self.customer_endpoint_scheme = customer.get('endpoint_scheme', '')
        self.customer_endpoint_id = customer.get('endpoint_id', '')

    def set_shipping_data(self, shipping):
        self.shipping_name = shipping.get('name', '')
        self.shipping_street = shipping.get('street', '')
        self.shipping_zip = shipping.get('zip', '')
        self.shipping_city = shipping.get('city', '')
        self.shipping_country = shipping.get('country_code', '')

    # http://www.superfaktura.sk/blog/neplatca-dph-vzor-faktury/
    def is_supplier_vat_id_visible(self):
        # TODO: deprecated method
        is_supplier_vat_id_visible = getattr(settings, 'INVOICING_IS_SUPPLIER_VAT_ID_VISIBLE', None)

        if is_supplier_vat_id_visible is not None:
            return is_supplier_vat_id_visible(self)

        if self.vat is None and self.supplier_country == self.customer_country:
            return False

        # VAT is not 0
        if self.vat != 0 or self.item_set.filter(tax_rate__gt=0).exists():
            return True

        # VAT is 0, check if customer is from EU and from same country as supplier
        return self.is_EU_customer() and self.supplier_country != self.customer_country

    def is_EU_customer(self):
        return EUTaxationPolicy.is_in_EU(self.customer_country.code) if self.customer_country else False

    def is_reverse_charge(self):
        if self.item_set.exists() and not self.item_set.filter(tax_rate=None).exists():
            return False

        taxation_policy = self.taxation_policy
        if taxation_policy is None:
            # no taxation policy (e.g. a supplier outside the EU): no reverse charge
            return False

        return taxation_policy.is_reverse_charge(self.supplier_vat_id, self.customer_vat_id)

    @property
    def vat_summary(self):
        # rates_and_sum = self.item_set.all().annotate(base=Sum(F('qty')*F('price_per_unit'))).values('tax_rate', 'base')
        # rates_and_sum = self.item_set.all().values('tax_rate').annotate(Sum('price_per_unit'))
        # rates_and_sum = self.item_set.all().values('tax_rate').annotate(Sum(F('qty')*F('price_per_unit')))

        from django.db import connection
        cursor = connection.cursor()
        cursor.execute('select tax_rate as rate, SUM(quantity*unit_price*(100-discount)/100.0) as base, ROUND(CAST(SUM(quantity*unit_price*((100-discount)/100.0)*(tax_rate/100.0)) AS numeric), 2) as vat from invoicing_items where invoice_id = %s group by tax_rate;', [self.pk])

        desc = cursor.description
        return [
            dict(zip([col[0] for col in desc], row))
            for row in cursor.fetchall()
        ]

    @cached_property
    def has_discount(self):
        if not self.item_set.exists():
            return False

        discounts = list(set(self.item_set.values_list('discount', flat=True)))
        return len(discounts) > 1 or discounts[0] > 0

    @cached_property
    def has_unit(self):
        if not self.item_set.exists():
            return False

        units = list(set(self.item_set.values_list('unit', flat=True)))
        return len(units) > 1 or units[0] != Item.UNIT_EMPTY

    @cached_property
    def has_quantities(self):
        """Whether the items table needs the quantity, unit and line price (before VAT) columns: not
        when every item is one piece without a unit or discount, as the line price then equals the
        unit price. The unit price stays: an invoice must show it (Directive 2006/112/EC, art. 226)."""
        if not self.item_set.exists():
            return False
        return self.has_unit or self.has_discount or self.item_set.exclude(quantity=1).exists()

    @cached_property
    def max_quantity(self):
        quantity = self.item_set.aggregate(Max('quantity'))
        return quantity.get('quantity__max', 1) if quantity else 0

    @cached_property
    def sum_quantity(self):
        quantity = self.item_set.aggregate(Sum('quantity'))
        return quantity.get('quantity__sum') or 0 if quantity else 0

    @cached_property
    def all_items_with_single_quantity(self):
        return self.item_set.count() == self.sum_quantity

    @property
    def subtotal(self):
        sum = 0
        for item in self.item_set.all():
            sum += item.subtotal

        sum -= Decimal(self.credit)  # subtract credit

        return round(sum, 2)

    @property
    def discount(self):
        sum = 0
        for item in self.item_set.all():
            sum += item.discount_amount
        return round(sum, 2)

    @property
    def discount_percentage(self):
        percentage = 100 * self.discount / self.total_before_discount
        return round(percentage, 2)

    @property
    def total_before_discount(self):
        return Decimal(self.total) + self.discount + Decimal(self.credit)

    @deprecated
    @property
    def total_without_discount(self):
        return self.total_before_discount

    @property
    def to_pay(self):
        return self.total - self.already_paid

    def calculate_vat(self):
        if len(self.vat_summary) == 1 and self.vat_summary[0]['vat'] is None:
            return None

        vat = 0
        for vat_rate in self.vat_summary:
            vat += vat_rate['vat'] or 0
        return vat

    def calculate_total(self):
        total = 0

        for vat_rate in self.vat_summary:
            total += Decimal(vat_rate['base']) + Decimal(vat_rate['vat'] or 0)

        total -= Decimal(self.credit)  # subtract credit
        return round(total, 2)

    def recalculate_tax(self):
        for item in self.item_set.all():
            item.calculate_tax()
            item.save()

    def create_copy(self, **kwargs):
        # prepare new instance data
        from django.forms import model_to_dict
        invoice_dict = model_to_dict(self, exclude=['id', 'related_invoices', 'number', 'sequence'])

        # update data with custom params
        invoice_dict.update(kwargs)

        # check presence of custom sequence generator and number formatter
        sequence_generator = invoice_dict.pop('sequence_generator', None)
        number_formatter = invoice_dict.pop('number_formatter', None)

        # create new instance but don't save yet
        new_instance = Invoice(**invoice_dict)

        # pass custom sequence generator and number formatter if provided
        if sequence_generator is not None:
            new_instance.sequence_generator = sequence_generator
        if number_formatter is not None:
            new_instance.number_formatter = number_formatter

        # save new instance with new sequence and number
        new_instance.save()

        # A copy is a new invoice, not related to the original, except a document
        # referring to it: an invoice settling an advance or proforma invoice, or a
        # credit note of an invoice.
        if (self.type, new_instance.type) in self.RELATED_COPY_TYPES:
            new_instance.related_invoices.set([self])

        # duplicate items
        for item in self.item_set.all():
            item_kwargs = model_to_dict(item, exclude=['id', 'invoice'])
            item_kwargs.update({'invoice': new_instance})
            Item.objects.create(**item_kwargs)

        # return copied invoice
        return new_instance

    @transaction.atomic
    def create_credit_note(self, **kwargs):
        """
        Credits the whole invoice: a credit note copying its items with negative prices
        (the amount to be refunded), referring to it (``related_invoices`` and
        ``related_document``), while the invoice itself becomes ``CREDITED``.

        ``kwargs`` go to ``create_copy()``: the credit note's dates, ``sequence`` and
        ``number`` (generated as for any invoice if not given), ``note``, etc.
        """
        if self.type != self.TYPE.INVOICE:
            raise ValueError(f'Only an invoice can be credited, not {self.get_type_display()} {self.number}.')

        defaults = {
            'type': self.TYPE.CREDIT_NOTE,
            'status': self.STATUS.NEW,
            'related_document': self.number,
            'date_sent': None,
            'date_paid': None,
            'already_paid': Decimal(0),
            # total = items - credit: the negated items need the negated credit
            'credit': -self.credit,
        }
        credit_note = self.create_copy(**{**defaults, **kwargs})  # related by create_copy()

        for item in credit_note.item_set.all():
            item.unit_price = -item.unit_price
            item.save()

        self.status = self.STATUS.CREDITED
        self.save()

        credit_note.refresh_from_db()
        return credit_note


class Item(models.Model):
    WEIGHT = [(i, i) for i in range(0, 20)]
    UNIT_EMPTY = 'EMPTY'
    UNIT_PIECES = 'PIECES'
    UNIT_HOURS = 'HOURS'
    UNITS = (
        (UNIT_EMPTY, ''),
        (UNIT_PIECES, _(u'pcs.')),
        (UNIT_HOURS, _(u'hours'))
    )

    invoice = models.ForeignKey(Invoice, verbose_name=_(u'invoice'), on_delete=models.CASCADE)
    title = models.TextField(_(u'title'))
    quantity = models.DecimalField(_(u'quantity'), max_digits=10, decimal_places=3, default=1, validators=[MinValueValidator(0.001)])
    unit = models.CharField(_(u'unit'), choices=UNITS, max_length=6, default=UNIT_PIECES)
    unit_price = models.DecimalField(_(u'unit price'), max_digits=10, decimal_places=2)
    discount = models.DecimalField(_(u'discount (%)'), max_digits=4, decimal_places=1, default=0)
    tax_rate = models.DecimalField(_(u'tax rate (%)'), max_digits=3, decimal_places=1,
        help_text=_(u'Enter amount or keep blank for no tax or reverse charge (if applicable)'),
        blank=True, null=True, default=None)
    vat_category = models.CharField(_(u'VAT category'), max_length=2, choices=VatCategory.CHOICES, blank=True,
        help_text=_(u'keep blank to derive it from the tax rate'))
    tag = models.CharField(_(u'tag'), max_length=128,
        blank=True, null=True, default=None)
    weight = models.IntegerField(_(u'weight'), choices=WEIGHT, help_text=_(u'ordering'),
        blank=True, null=True, default=0)
    created = models.DateTimeField(_(u'created'), auto_now_add=True)
    modified = models.DateTimeField(_(u'modified'), auto_now=True)
    objects = ItemQuerySet.as_manager()

    class Meta:
        db_table = 'invoicing_items'
        verbose_name = _(u'item')
        verbose_name_plural = _(u'items')
        ordering = ('-invoice', 'weight', 'created')

    def __str__(self):
        return self.title

    def get_absolute_url(self):
        return getattr(settings, 'INVOICING_INVOICE_ITEM_ABSOLUTE_URL', lambda item: '')(self)

    @property
    def subtotal(self):
        subtotal = round(self.unit_price * self.quantity, 2)
        return round(Decimal(subtotal) * Decimal((100 - self.discount) / 100), 2)

    @property
    def subtotal_before_discount(self):
        return round(self.unit_price * self.quantity, 2)

    @property
    def discount_amount(self):
        subtotal = round(self.unit_price_with_vat * self.quantity, 2)
        return round(Decimal(subtotal) * Decimal(self.discount / 100), 2)

    @property
    def vat(self):
        return round(self.subtotal * Decimal(self.tax_rate) / 100 if self.tax_rate else 0, 2)

    @property
    def vat_before_discount(self):
        return round(self.subtotal_before_discount * Decimal(self.tax_rate) / 100 if self.tax_rate else 0, 2)

    @property
    def unit_price_with_vat(self):
        tax_rate = self.tax_rate if self.tax_rate else 0
        return round(Decimal(self.unit_price) * Decimal((100 + tax_rate) / 100), 2)

    @property
    def total(self):
        return round(self.subtotal + self.vat, 2)

    @property
    def total_before_discount(self):
        return round(self.subtotal_before_discount + self.vat_before_discount, 2)

    def calculate_tax(self):
        self.tax_rate = self.invoice.get_tax_rate()

    def save(self, **kwargs):
        # TODO: move to validator
        if self.tax_rate not in EMPTY_VALUES and self.invoice.supplier_vat_id in EMPTY_VALUES:
            raise ValueError(f'Tax rate is {self.tax_rate}% but supplier VAT ID is not set. Invoice #{self.invoice.pk}, number {self.invoice.number}')

        # TODO: find out if user explicitly set None as value or should be set automatically
        # self.calculate_tax()
        # if self.tax_rate in EMPTY_VALUES and self.pk is None:
        # If tax rate is not set while creating new invoice item, set it according billing details
        # self.tax_rate = self.invoice.get_tax_rate()

        return super(Item, self).save(**kwargs)

from .signals import *
