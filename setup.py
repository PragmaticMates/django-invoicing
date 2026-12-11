#!/usr/bin/env python
from setuptools import setup, find_packages

from invoicing import VERSION

setup(
    name='django-invoicing',
    version=VERSION,
    description='Django app for invoicing.',
    long_description=open('README.rst').read(),
    author='Pragmatic Mates',
    author_email='info@pragmaticmates.com',
    maintainer='Pragmatic Mates',
    maintainer_email='info@pragmaticmates.com',
    url='https://github.com/PragmaticMates/django-invoicing',
    packages=find_packages(),
    include_package_data=True,
    install_requires=(
        'django>=4.2', 'django-countries', 'django-model-utils', 'django-money',
        'django-localflavor', 'django-internationalflavor', 'lxml',
        'python-dateutil',  # invoicing/apps.py
    ),
    extras_require={
        # optional umbrella for all exporters; exports run as outputs.jobs.execute_export via
        # pragmatic.utils.dispatch_task, which need these versions at least
        # django-gm2m: django-outputs' migrations import it without declaring it;
        # requests-futures: printing invoices to PDF through an HTML-to-PDF API (utils.get_invoices_in_pdf)
        'exporters': ['django-outputs>=4.0.0', 'django-pragmatic>=7.2.0', 'django-gm2m', 'requests-futures>=1.0.0'],
        'einvoicing': ['saxonche>=12.5', 'requests'],  # Peppol Schematron validation (XSLT 2.0), SAPI-SK
    },
    classifiers=[
        'Programming Language :: Python',
        'Programming Language :: Python :: 3.5',
        'Operating System :: OS Independent',
        'Environment :: Web Environment',
        'Intended Audience :: Developers',
        'Framework :: Django',
        'License :: OSI Approved :: BSD License',
        'Development Status :: 3 - Alpha'
    ],
    license='GPL License',
    keywords="django invoice invoicing billing supplier issuer purchaser buyer commerce products taxes vat pdf",
)
