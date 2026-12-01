# Invoice & Item models

## Invoice

`invoicing.models.Invoice` — the central model. All supplier, customer, bank, and shipping data is stored as **denormalized flat fields** directly on the invoice record. This ensures the invoice snapshot never changes even if the underlying contact data changes.

### Type choices

| Value | Meaning |
|---|---|
| `INVOICE` | Standard tax invoice |
| `ADVANCE` | Advance invoice (prepayment request) |
| `PROFORMA` | Proforma invoice (non-binding) |
| `CREDIT_NOTE` | Credit note (partial or full reversal) |

### Origin choices

| Value | Meaning |
|---|---|
| `ISSUED` | Invoice issued by the supplier (outgoing) |
| `RECEIVED` | Invoice received from a supplier (incoming) |

### Status choices

| Value | Meaning |
|---|---|
| `NEW` | Freshly created, not yet sent |
| `SENT` | Delivered to the customer |
| `RETURNED` | Returned by the customer |
| `CANCELED` | Voided |
| `PAID` | Payment received |
| `CREDITED` | Replaced by a credit note |
| `IN_COLLECTION` | Sent to collection / debt recovery |
| `UNCOLLECTIBLE` | Written off as bad debt |

`date_sent` and `date_paid` are `MonitorField` values — they are set automatically when `status` transitions to `SENT` or `PAID`.

### Payment method choices

`BANK_TRANSFER`, `CASH`, `CASH_ON_DELIVERY`, `PAYMENT_CARD`

### Counter period choices

`DAILY`, `MONTHLY`, `YEARLY`, `INFINITE` — controls the scope of the auto-incremented sequence.

### Key fields

| Field | Notes |
|---|---|
| `sequence` | Auto-assigned integer; scope determined by `INVOICING_COUNTER_PERIOD` |
| `number` | Human-readable string rendered from `INVOICING_NUMBER_FORMAT` |
| `total` | Stored Decimal, recalculated by signal on every `Item` save/delete and on `Invoice.pre_save` |
| `vat` | Stored Decimal, same lifecycle as `total`; `None` means "not applicable" |
| `credit` | Amount to subtract from the subtotal (e.g. advance payment credit) |
| `already_paid` | Amount already received; use `invoice.to_pay` for the remaining balance |
| `attachments` | JSONField for arbitrary attachment metadata |
| `related_invoices` | ManyToMany self-reference (symmetrical): a credit note and the invoice it corrects an advance or proforma invoice and the invoice settling it; set by `create_copy()` (see `Invoice.RELATED_COPY_TYPES`) |
| `supplier_endpoint_scheme` / `supplier_endpoint_id` | Seller's Peppol electronic address (EN 16931 BT-34), e.g. `0245` + DIČ; blank by default |
| `customer_endpoint_scheme` / `customer_endpoint_id` | Buyer's Peppol electronic address (BT-49); blank by default |
| `buyer_reference` | Reference assigned by the buyer (BT-10); blank by default |
| `vat_exemption_reason` / `vat_exemption_reason_code` | VAT exemption text and VATEX code (BT-120/121), for items not taxed at a standard or zero rate |

### Computed properties

| Property | Description |
|---|---|
| `is_overdue` | `True` if unpaid and `date_due` is in the past |
| `overdue_days` | Number of days past the due date |
| `days_to_overdue` | Number of days until the due date (negative if overdue) |
| `payment_term` | `(date_due - date_issue).days` |
| `subtotal` | Sum of item subtotals minus `credit` |
| `discount` | Total discount amount across all items |
| `total_before_discount` | `total + discount + credit` |
| `to_pay` | `total - already_paid` |
| `vat_summary` | List of dicts `{rate, base, vat}` grouped by tax rate; computed via raw SQL |
| `has_discount` | `True` if any item has a non-zero discount |
| `has_unit` | `True` if items use mixed or non-empty units |
| `taxation_policy` | Resolved `TaxationPolicy` class for this invoice |

### Methods

#### `Invoice.save()`

On first save (when `sequence` is blank):

1. `get_next_sequence()` is called to assign `sequence` (uses a table-level lock on PostgreSQL).
2. `_get_number()` is called to render `number` from the template.

Subsequent saves do not reassign sequence or number.

#### `Invoice.create_copy(**kwargs)`

Creates a full copy of the invoice including all items. The new invoice gets a fresh sequence and number. It is not related to the original (`related_invoices` stays empty): a copy is a new invoice, not a document that refers to it. The exceptions are documents referring to the original, listed in `Invoice.RELATED_COPY_TYPES`: an invoice made from an advance or proforma invoice (`advance.create_copy(type=Invoice.TYPE.INVOICE)`), which settles it, and a credit note made from an invoice (`invoice.create_copy(type=Invoice.TYPE.CREDIT_NOTE)`); for a credit note, `create_credit_note()` below does the rest too.

```python
copy = invoice.create_copy(date_issue=today, date_tax_point=today, date_due=today)
```

Any `kwargs` are applied to the new instance before saving, allowing you to override any field.

#### `Invoice.create_credit_note(**kwargs)`

Credits the whole invoice, in one transaction:

- the credit note is a `create_copy()` of the invoice with `type=CREDIT_NOTE`, `status=NEW`, no `date_sent`, `date_paid` or `already_paid`;
- its items have negative prices (the amount to be refunded), and `credit` is negated too, so its `total` is minus the invoice's;
- it refers to the invoice through `related_invoices` and `related_document` (a UBL CreditNote states it as `BillingReference`);
- the invoice becomes `CREDITED`.

`kwargs` go to `create_copy()`: the credit note's dates, `note` (e.g. the reason), and `sequence` / `number`, generated as for any invoice when not given. Only an `INVOICE` can be credited; anything else raises `ValueError`.

```python
credit_note = invoice.create_credit_note(
    date_issue=today, date_tax_point=today, date_due=today,
    note='Wrong tax point date',
)
```

Up to 14.2.0, `create_copy()` related every copy to its original. The `remove_copy_relations` management command removes those relations, keeping those it still makes (`Invoice.RELATED_COPY_TYPES`) and any of a credit note. It only lists them, until run with `--apply`:

```bash
python manage.py remove_copy_relations
python manage.py remove_copy_relations --apply
```

#### `Invoice.set_supplier_data(supplier_dict)` / `set_customer_data()` / `set_shipping_data()`

Convenience methods that copy a settings-style dict into the corresponding denormalized fields. The supplier and customer dicts also accept `endpoint_scheme` and `endpoint_id` (the Peppol electronic address).

#### `Invoice.recalculate_tax()`

Iterates over all items, calls `item.calculate_tax()`, and saves each item. This triggers the signal that recalculates `total` and `vat` on the invoice.

---

## Item

`invoicing.models.Item` — a line item belonging to an `Invoice`.

### Key fields

| Field | Notes |
|---|---|
| `invoice` | FK to `Invoice` (CASCADE delete) |
| `title` | Description of the item (TextField) |
| `quantity` | Decimal, minimum 0.001 |
| `unit` | `EMPTY`, `PIECES`, `HOURS` |
| `unit_price` | Price per unit, before discount and VAT |
| `discount` | Discount percentage (0–100) |
| `tax_rate` | VAT rate percentage; `None` means no tax or reverse charge |
| `vat_category` | EN 16931 VAT category (`S`, `Z`, `E`, `AE`, `K`, `G`, `O`) for e-invoices; blank derives it from `tax_rate`, see [E-invoicing](einvoicing.md) |
| `tag` | Optional string for grouping/filtering items |
| `weight` | Integer ordering field |

!!! warning "Validation on save"
    Saving an `Item` with a non-`None` `tax_rate` when the parent invoice has no `supplier_vat_id` raises a `ValueError`. A supplier VAT ID is required to charge VAT.

### Computed properties

| Property | Formula |
|---|---|
| `subtotal` | `unit_price × quantity × (1 - discount/100)` |
| `subtotal_before_discount` | `unit_price × quantity` |
| `discount_amount` | Discount in currency units (based on `unit_price_with_vat`) |
| `vat` | `subtotal × tax_rate / 100` (0 if no tax rate) |
| `unit_price_with_vat` | `unit_price × (1 + tax_rate/100)` |
| `total` | `subtotal + vat` |
| `total_before_discount` | `subtotal_before_discount + vat_before_discount` |

### `Item.calculate_tax()`

Sets `self.tax_rate` by calling `invoice.get_tax_rate()`. Call this before saving to apply the invoice's taxation policy to the item.
