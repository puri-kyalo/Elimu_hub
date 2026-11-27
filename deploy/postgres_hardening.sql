-- Run ONCE as the database owner AFTER `python manage.py migrate`.
-- 1) Create a low-privilege runtime role for the app (migrations use the owner role instead).
--    CREATE ROLE elimu_app LOGIN PASSWORD '<strong-secret>' NOBYPASSRLS;
--    GRANT CONNECT ON DATABASE <dbname> TO elimu_app;
--    GRANT USAGE ON SCHEMA public TO elimu_app;
--    GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO elimu_app;
--    GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO elimu_app;

-- 2) AUDIT LOG: insert-only. The app role can add rows but never change or remove them.
REVOKE UPDATE, DELETE, TRUNCATE ON elimu_auditlog FROM elimu_app;
GRANT SELECT, INSERT ON elimu_auditlog TO elimu_app;

-- Belt and braces: even the owner role is blocked from editing rows (drop the trigger deliberately to override).
CREATE OR REPLACE FUNCTION elimu_auditlog_immutable() RETURNS trigger AS $$
BEGIN
  RAISE EXCEPTION 'elimu_auditlog is append-only';
END; $$ LANGUAGE plpgsql;
DROP TRIGGER IF EXISTS elimu_auditlog_no_change ON elimu_auditlog;
CREATE TRIGGER elimu_auditlog_no_change BEFORE UPDATE OR DELETE ON elimu_auditlog
  FOR EACH ROW EXECUTE FUNCTION elimu_auditlog_immutable();

-- 3) ROW-LEVEL SECURITY: a second wall between schools. The app sets `app.tenant_id` per request
--    (elimu/tenancy.py); with it unset, these tables return NO rows (fails closed).
ALTER TABLE elimu_admissionapplication ENABLE ROW LEVEL SECURITY;
ALTER TABLE elimu_admissionapplication FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS tenant_isolation ON elimu_admissionapplication;
CREATE POLICY tenant_isolation ON elimu_admissionapplication
  USING      (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
  WITH CHECK (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid);

ALTER TABLE elimu_learnerprofile ENABLE ROW LEVEL SECURITY;
ALTER TABLE elimu_learnerprofile FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS tenant_isolation ON elimu_learnerprofile;
CREATE POLICY tenant_isolation ON elimu_learnerprofile
  USING      (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
  WITH CHECK (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid);

-- NOTE: because of FORCE, run migrations/backups as a role with BYPASSRLS (or the superuser), never as elimu_app.
-- Encrypted backups example:  pg_dump -Fc <db> | gpg --encrypt --recipient backups@your-org > elimu-$(date +%F).dump.gpg
