"""
RSGI config for django_test_app project.

It exposes the RSGI callable as a module-level variable named
``application``, to be served by granian with ``--interface rsgi``.
"""

import os

from dmr.rsgi import get_rsgi_application

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'server.settings')

application = get_rsgi_application()
