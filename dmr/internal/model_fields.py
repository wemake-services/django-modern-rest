from typing import TYPE_CHECKING

from django.conf import settings
from django.contrib.auth.base_user import AbstractBaseUser

# What happens here?
# Django uses dynamic user model, which lives in `settings.AUTH_USER_MODEL`
# in runtime. However, during type-checking, we can't know the exact model.
# But, we know that it still must be at least `AbstractBaseUser`. Which we use.
if TYPE_CHECKING:
    AuthUserModel = AbstractBaseUser  # must not be a `TypeAlias`
else:
    AuthUserModel = settings.AUTH_USER_MODEL
