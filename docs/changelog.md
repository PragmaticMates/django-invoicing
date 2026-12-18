# Changelog

## 15.2.2

- MRP v1: the e-mailed zip is attached under the exporter's filename (`MRP_invoice_export.zip` by default); `MrpV1Manager.export_list_mrp` did not pass one to the task, so it arrived as an unnamed attachment. The task also falls back to the exporter's filename for jobs queued without one, and the export is now built in the language of the request.

## 15.2.1

- MRP v2: an invoice whose XML cannot be built (any error, not only a failed XSD validation) fails on its own; it used to stop the whole export, so none of the invoices were sent.
- MRP v2: `send_invoices_to_mrp` marks the items a fatal error left unsent as failed (*The export stopped before this invoice was sent.*); they used to stay blank, as if their export were still running.
- `Invoice.is_reverse_charge()` returns `False` for an invoice without a taxation policy (a supplier outside the EU) instead of raising `AttributeError`; the HTML invoice and the MRP v2 export call it.

## 15.2.0

- MRP v2: `send_invoices_to_mrp(export_id, manager, send_summary_email=True)` returns one result per invoice (`invoice_number`, `request_id`, `status` and, on failure, `error`); it used to return nothing. A caller that reports the results itself, e.g. one that emails customers only the invoices MRP accepted, passes `send_summary_email=False` so the export creator does not get the summary email as well. The admin action keeps sending it.

## 15.1.0

- The HTML invoice (and the PDF made from it) leaves out the quantity, unit and price (before VAT) columns when every item is one piece without a unit or discount: the line price would only repeat the unit price. The unit price stays, as an invoice must show it (Directive 2006/112/EC, art. 226). `Invoice.has_quantities` tells whether the columns are needed.
- Works without the `exporters` extra, as the installation guide says: without `outputs` in `INSTALLED_APPS` the `Invoice.export_items` relation, the default PDF/XLSX managers and the admin filter *not yet exported with exporter* are left out. Before, the system check refused to start (`fields.E307`), and `invoicing.utils` failed to import without `requests-futures`.
- Migrations 0037 and 0038 run on every database: the indexes are built concurrently on PostgreSQL and as plain indexes elsewhere (without NULLS LAST, which only PostgreSQL accepts in an index). Before, they failed on SQLite.
- The VAT summary (and so `Invoice.vat` and `total`) is right on SQLite: `tax_rate/100` and `(100-discount)/100` were integer divisions there, so VAT came out as 0.
- `default_auto_field` is `AutoField`, as in the migrations: projects with `DEFAULT_AUTO_FIELD = BigAutoField` no longer get a migration for the invoicing app from `makemigrations`.
- `python-dateutil` is a declared dependency: `invoicing/apps.py` imports it.
- CI installs each matrix entry's Django (it always installed the newest one) and also tests Python 3.13, Django 5.2 and 6.0.
- The `exporters` extra also installs `requests-futures` (printing invoices through an HTML-to-PDF API) and requires `django-outputs>=4.2.3`, whose migrations no longer need `django-gm2m`.

## 15.0.0

- `Invoice.create_credit_note(**kwargs)`: credits the whole invoice in one transaction. The credit note copies its items with negative prices (and the negated `credit`), refers to it through `related_invoices` and `related_document`, starts `NEW` and unsent, and the invoice becomes `CREDITED`. Sent as an e-invoice, it is a UBL CreditNote with a `BillingReference` to the invoice.
- `Invoice.create_copy()` no longer adds the original to the copy's `related_invoices`. A copy (e.g. next month's invoice) is a new invoice, not one that refers to the original, and as the relation is symmetrical every invoice used to list all its copies and its original. The exceptions are documents referring to the original (`Invoice.RELATED_COPY_TYPES`): an invoice made from an advance or proforma invoice, which settles it, and a credit note made from an invoice (`create_copy(type=Invoice.TYPE.CREDIT_NOTE)`, as `create_credit_note()` does).
- New `remove_copy_relations` management command: removes the relations `create_copy()` made up to 14.2.0, keeping those it still makes (`Invoice.RELATED_COPY_TYPES`) and any of a credit note. It lists them first; `--apply` removes them.

## 14.2.0

- Index on `Invoice.origin` and `created` (newest first, migration `0038`, built concurrently): a list of the newest issued or received invoices reads 10 rows instead of the whole table, and counting the invoices of one origin becomes an index-only scan.

## 14.1.0

- Indexes on `Invoice.number` (migration `0037`, built concurrently): a plain one and one with `varchar_pattern_ops` for prefix lookups (`number__startswith`). Looking an invoice up by its number used to read the whole table.

## 14.0.2

- E-invoicing: a credit note kept in negative amounts (the amount to be refunded) is exported with positive amounts, as a UBL CreditNote states them. Before, its negative item prices failed Peppol rule BR-27 and it could be neither exported nor sent.

## 14.0.1

- The MRP v2 XSDs (`exporters/mrp/v2/xsd`) are in the package again; `MANIFEST.in` named a path that no longer existed, so the MRP v2 export skipped its XML validation.

## 14.0.0

- New optional `invoicing.einvoicing` package for structured e-invoices (Peppol BIS Billing 3.0 / EN 16931, Slovak eFaktúra). See [E-invoicing](einvoicing.md).
    - UBL 2.1 Invoice and CreditNote builder, with EN 16931 totals computed independently and reconciled against the stored ones.
    - Validation: preflight checks, UBL 2.1 XSD, Peppol BIS 3.0.21 Schematron (needs the new `einvoicing` extra, `saxonche`), unofficial Slovak rules.
    - Add `'invoicing.einvoicing'` to `INSTALLED_APPS` for idempotent sending: `EInvoiceTransmission` stores the exact XML sent, provider document ID, status, timestamps and errors; a provider interface with a generic SAPI-SK implementation.
    - Providers can refuse a resubmission after a given failure (`EInvoiceProvider.resubmission_blocked_reason()`; `prepare()` raises `ResubmissionNotAllowed`).
    - `services.resolve_conflict()` and the admin action *Resolve conflict* close a `CONFLICT` transmission the provider did not take.
    - `UNCONFIRMED` transmissions keep being polled, as a late confirmation still turns them `ACCEPTED` or `REJECTED`.
    - Slovak translations.
- New `PeppolManager` exporter: *Export to Peppol UBL (XML)* in the admin, the selected invoices as e-invoices (one invoice as its XML, more in a zip), with the findings of those that fail in `_errors.txt`.
- SLOVAKODATA ePostman integration: `providers.slovakodata.SlovakodataProvider` (SAPI-SK for sending, Enterprise API for status, validation, lookups and webhooks, webhook management), with `from_settings` for a single account (`INVOICING_EINVOICING['SLOVAKODATA']`) or a project resolver for several.
- Webhook view (`invoicing.einvoicing.urls`): finds the account through the resolver, verifies, then refreshes the status from the provider.
- Background jobs (`invoicing.einvoicing.tasks`) via django-pragmatic, and the 15-minute maintenance scheduled by `rqscheduler` (`MAINTENANCE_CRON`).
- `services.send()`, `check()` and `send_blocked_reason()`; settings `ATTACHMENTS` and `SENDABLE_STATUSES`.
- `EInvoicingManager`: *Check e-invoice* (every check, the provider's included, findings per invoice) and *Send as e-invoice (API)* (after a confirmation page) in the admin; an *e-invoice* status column in the invoice list.
- The `exporters` extra now requires `django-outputs>=4.0.0` and `django-pragmatic>=7.2.0`, which exports have needed since 13.0.0 (`outputs.jobs.execute_export`, `pragmatic.utils.dispatch_task`).
- Invoice admin: an *E-invoicing* section with the new fields, `vat_category` on items, customer e-mail and phone. With `invoicing.einvoicing` installed, invoices sent as e-invoices are read-only except `status`, `date_paid` and `already_paid`, and the invoice page lists its transmissions.
- New `Invoice` fields `supplier_endpoint_scheme`, `supplier_endpoint_id`, `customer_endpoint_scheme`, `customer_endpoint_id`, `buyer_reference`, `vat_exemption_reason`, `vat_exemption_reason_code`, and `Item.vat_category`, all blank by default. `set_supplier_data()` / `set_customer_data()` accept `endpoint_scheme` and `endpoint_id`.

## 13.1.1

- MRP v2: the invoice note is exported as `Note` instead of `HeadNote`.

## 13.1.0

- New `INVOICING_FILL_SEQUENCE_GAPS` setting (default `False`). When enabled, the sequence generator returns the lowest unused sequence within the counter period instead of continuing after the highest one, so numbers freed up by deleted invoices get reused. A single invoice can override the setting via the `fill_sequence_gaps` instance attribute.
- New `InvoiceQuerySet.sequence_gaps()` helper listing the sequences missing from a (scoped) queryset.
- `sequence_generator()` no longer discards a legitimate sequence of `0` when resolving `INVOICING_NUMBER_START_FROM`.
- Added new invoice status `IN_COLLECTION` plus queryset helpers `.in_collection()` and `.not_in_collection()` for filtering invoices currently in collection.
- Improved MRP v2 export error handling: per-invoice XML validation failures no longer abort the whole export and are reported in the summary email, and fatal configuration errors mark the export as failed with a clear message.
- Updated exporters (PDF, XLSX, ISDOC, MRP v1, MRP v2) and managers to align with the latest `ExporterMixin` API, using `model`/`queryset` fields and queryset-based validation; managers without `required_origin` now allow mixed-origin querysets.

## 10.0.0

- Exporter classes of managers configurable via manager settings (`exporter_class`, `exporter_subclasses` keys in `INVOICING_MANAGERS`)
- Export managers refactored — shared logic consolidated in `InvoiceManagerMixin`
- New exporters: XLSX, PDF, MRP v1, MRP v2
- ISDOC exporter
- `NotExportedWithExporterListFilter` in Django Admin
- Dynamic export action registration from all configured managers
- Slovakia VAT rate updated to 23% from 2025-01-01
- ReadTheDocs configuration (`readthedocs.yaml`)
