from django.conf import settings


LANGUAGES = getattr(settings, 'INVOICING_LANGUAGES', getattr(settings, 'LANGUAGES', []))

# Exports need django-outputs (the "exporters" extra); without it invoicing works, only exports are off.
OUTPUTS_INSTALLED = 'outputs' in settings.INSTALLED_APPS

# Default managers configuration - can be overridden in Django settings
# see README.rst for configuration examples.
DEFAULT_INVOICING_MANAGERS = {
    "invoicing.exporters.pdf.managers.PdfManager": {},
    "invoicing.exporters.xlsx.managers.XlsxManager": {}
} if OUTPUTS_INSTALLED else {}

# Allow users to configure only the managers they need
INVOICING_MANAGERS = getattr(settings, 'INVOICING_MANAGERS', DEFAULT_INVOICING_MANAGERS)