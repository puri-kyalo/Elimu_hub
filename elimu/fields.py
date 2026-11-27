from django.conf import settings
from django.db import models

from . import crypto


class EncryptedCharField(models.TextField):
    """Stores ciphertext. Not searchable or unique: use only for values you display, never query by."""

    def get_prep_value(self, value):
        value = super().get_prep_value(value)
        return crypto.encrypt(value, settings.FIELD_ENCRYPTION_KEYS) if value else value

    def from_db_value(self, value, expression, connection):
        return crypto.decrypt(value, settings.FIELD_ENCRYPTION_KEYS) if value else value
