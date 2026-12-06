from typing import final

from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _
from typing_extensions import override

from dmr.internal.model_fields import AuthUserModel


@final
class BlocklistedJWToken(models.Model):
    """
    Model for Blocklisted token.

    .. versionchanged:: 0.18.0
        Removes explicit annotations from model.

    """

    # TODO: add `verbose_name` to all the fields:
    user = models.ForeignKey(  # pyright: ignore[reportAssignmentType]
        AuthUserModel,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
    )
    jti = models.CharField(unique=True, max_length=255)
    expires_at = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = 'dmr.security.jwt.blocklist' not in settings.INSTALLED_APPS
        verbose_name = _('BlocklistedJWToken')
        verbose_name_plural = _('BlocklistedJWTokens')

    @override
    def __str__(self) -> str:
        return f'Blocked JWT token for {self.user} {self.jti}'
