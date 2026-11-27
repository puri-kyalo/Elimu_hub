"""Tells Postgres which school the current request belongs to, so row-level-security policies (deploy/postgres_rls.sql)
act as a second wall behind the application's tenant checks."""
from django.db import connection


def set_current_tenant(tenant_id):
    if connection.vendor == "postgresql":
        with connection.cursor() as cur:
            cur.execute("SELECT set_config('app.tenant_id', %s, false)", [str(tenant_id)])


def clear_current_tenant():
    if connection.vendor == "postgresql" and connection.connection is not None:
        with connection.cursor() as cur:
            cur.execute("SELECT set_config('app.tenant_id', '', false)")
