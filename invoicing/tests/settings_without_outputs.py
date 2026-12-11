"""Settings of a project using invoicing without the "exporters" extra (no django-outputs)."""
SECRET_KEY = 'test'
USE_TZ = True
INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django_countries',
    'djmoney',
    'model_utils',
    'invoicing',
]
DATABASES = {'default': {'ENGINE': 'django.db.backends.sqlite3', 'NAME': ':memory:'}}
TEMPLATES = [{
    'BACKEND': 'django.template.backends.django.DjangoTemplates',
    'APP_DIRS': True,
    'OPTIONS': {'context_processors': [
        'django.template.context_processors.request',
        'django.contrib.auth.context_processors.auth',
        'django.contrib.messages.context_processors.messages',
    ]},
}]
MIDDLEWARE = [
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
]
INVOICING_SUPPLIER = {'name': 'Test', 'country_code': 'SK'}
ROOT_URLCONF = 'invoicing.tests.einvoicing.admin_urls'
LANGUAGES = [('en', 'English'), ('sk', 'Slovak')]  # Invoice.language holds 2 characters
