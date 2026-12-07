"""RSGI benchmark app mirroring apps.dmr:async_app."""

from apps import dmr  # noqa: F401  # configures settings and urlpatterns

from dmr.rsgi import get_rsgi_application

application = get_rsgi_application()
