# Researcher Profiles Migration — Operator Runbook

**Migration:** `supabase/migrations/20270102000001_add_researcher_profiles.sql`  
**Target (this runbook):** Non-production **staging** Supabase project `eeipjpnxbqjbgmqlxpxp`  
**Production reference:** `uhwsbovuzmwvbgrynfiy` *(already applied separately — do **not** re-run against production as part of staging prep)*

---

## 1. Prerequisites

- Access to the **staging** Supabase SQL Editor (`eeipjpnxbqjbgmqlxpxp`) with a role permitted to create tables/triggers/policies in `public` and reference `auth.users(id)`.
- Confirm you are on the exact staging project ref (`eeipjpnxbqjbgmqlxpxp`) before running any SQL — **never** run against `uhwsbovuzmwvbgrynfiy` unless executing an explicit production change window.
- `auth.users` exists with `id uuid` primary key (standard Supabase Auth schema).
- Roles `anon` and `authenticated` exist (standard Supabase PostgreSQL roles).
- No changes to the migration file are required for staging parity with production.

---

## 2. Preflight Checks (Read-Only)

Run these read-only queries in the staging SQL Editor **before** applying the migration:

```sql
-- 1. Confirm current database / schema and whether the table already exists
select current_database(), current_user, now() as checked_at;

select to_regclass('public.researcher_profiles') as existing_table,
       to_regclass('public.researchgraph_touch_researcher_profile()') as existing_trigger_fn;

-- 2. Confirm prerequisite auth.users(id) and Supabase roles exist
select attname, format_type(atttypid, atttypmod) as data_type
from pg_attribute
where attrelid = 'auth.users'::regclass
  and attname = 'id'
  and not attisdropped;

select rolname from pg_roles where rolname in ('anon', 'authenticated') order by rolname;

-- 3. Check if default privileges in public grant unexpected rights to PUBLIC or anon
select defaclrole::regrole, defaclnamespace::regnamespace, defaclobjtype, defaclacl
from pg_default_acl
where defaclnamespace = 'public'::regnamespace
  and defaclobjtype = 'r';
```

**Stop and investigate if:**
- `auth.users.id` is missing or not `uuid`.
- `anon` or `authenticated` is missing.
- `public.researcher_profiles` already exists with unexpected columns or row count (`select count(*) from public.researcher_profiles;`) — note that `create table if not exists` will **not** alter an existing incompatible definition.

---

## 3. Apply Procedure

1. Open Supabase Dashboard → Project `eeipjpnxbqjbgmqlxpxp` → **SQL Editor**.
2. Paste the exact contents of `supabase/migrations/20270102000001_add_researcher_profiles.sql` (wrapped in `begin; ... commit;`, so any error rolls back atomically).
3. Execute **once** and confirm `Success. No rows returned`.
4. (Optional, only if PostgREST subsequently returns a stale schema-cache error) run:
   ```sql
   notify pgrst, 'reload schema';
   ```

---

## 4. Post-Apply Verification

1. Run the strictly **read-only** verification script:
   `supabase/verification/verify_researcher_profiles.sql`
2. Confirm **every row** reports `status = 'PASS'`:
   - `CHECK_1_TABLE_AND_RLS`: `public.researcher_profiles` exists with `rls_enabled = true`.
   - `CHECK_2_COLUMNS`: all 11 expected columns exist with expected types, `NOT NULL`, and PK on `owner_id`.
   - `CHECK_3_OWNER_FK`: `owner_id` references `auth.users(id)` with `ON DELETE CASCADE`.
   - `CHECK_4_TRIGGER_FUNCTION`: `researchgraph_touch_researcher_profile()` exists, `prosecdef = false`, and `search_path=public` is set.
   - `CHECK_5_TRIGGER`: `researcher_profiles_touch_updated_at` trigger exists on `public.researcher_profiles` (`BEFORE UPDATE`).
   - `CHECK_6_RLS_POLICIES`: all 4 policies (`select`, `insert`, `update`, `delete`) exist for `{authenticated}` using `(select auth.uid())`.
   - `CHECK_7_NO_ANON_OR_PUBLIC_PRIVS`: `anon` and `PUBLIC` hold zero privileges on `public.researcher_profiles`.
   - `CHECK_8_AUTHENTICATED_PRIVS`: `authenticated` holds **only** `DELETE, INSERT, SELECT, UPDATE` (no `TRUNCATE`, `REFERENCES`, or `TRIGGER`).
3. Run an authenticated staging smoke test (two test users A and B) confirming:
   - Unauthenticated `GET /api/profile` and `PATCH /api/profile` return `401`.
   - User A `PATCH /api/profile` persists and returns `persisted: true`; repeated `PATCH` updates `updated_at`.
   - User B `GET /api/profile` returns `persisted: false` / empty profile (cannot read User A's row).
   - Direct PostgREST request with `anon` key fails closed (`401`/`403`/permission denied).
   - Clean up User A's synthetic staging profile row afterwards.

> **Disposable local DB testing:** `supabase/verification/test_researcher_profiles_local.sql` exercises migration idempotence, check constraints, trigger updates, grant matrix, and two-owner RLS isolation on a **disposable local PostgreSQL instance only**. Do **not** run that script against staging or production.

---

## 5. Review Findings, Limitations & Future Hardening Notes

The migration is safe to apply as-is for staging/production parity, with the following documented limitations:

1. **No `visibility = 'public'` cross-user policy:** `visibility` accepts `'public'` or `'private'`, but RLS enforces `owner_id = (select auth.uid())` for all `SELECT` queries. `'public'` is stored metadata only — other users **cannot** read a profile marked `'public'`.
2. **Backend validation is stricter than DB `CHECK` constraints** (direct PostgREST calls bypass Python normalization in `backend/paper_identity.py`):
   - `orcid`: DB checks `char_length(orcid) <= 64` only; backend enforces `^\d{4}-\d{4}-\d{4}-\d{3}[\dX]$`.
   - `scholar_url`: DB checks `scholar_url = '' or (char_length(scholar_url) <= 300 and scholar_url ~* '^https://')`; backend also rejects whitespace, missing dot in hostname, and embedded `user:pass@`.
   - `research_fields`: DB checks `cardinality(research_fields) <= 12`, but does not cap element length (`48` chars in backend) or reject empty/`NULL` elements.
3. **No explicit `revoke all ... from public;`**: Relies on default PostgreSQL table privileges not granting rights to `PUBLIC` (covered by preflight check #3 and verification `CHECK_7_NO_ANON_OR_PUBLIC_PRIVS`).
4. **Trigger function `EXECUTE` default**: `public.researchgraph_touch_researcher_profile()` is `RETURNS trigger` (not callable directly via PostgREST RPC), though `EXECUTE` is not explicitly revoked from `PUBLIC`/`anon`/`authenticated`.
5. **Trigger does not pin `created_at`**: `researchgraph_touch_researcher_profile()` updates `new.updated_at := now()` on `UPDATE`, without explicitly forcing `new.created_at := old.created_at`.
6. **Idempotence scope**: Re-running succeeds safely when the schema matches, because of `if not exists`, `create or replace`, and `drop ... if exists`. It does **not** reconcile drifted columns/constraints if the table was manually altered earlier, and briefly acquires table DDL locks inside the transaction.
7. **Legacy unified verifier**: `supabase/verification/verify_full_staging_schema.sql` currently covers only the first 6 migrations (`20261125`–`20261207`); use `supabase/verification/verify_researcher_profiles.sql` for this migration.
8. **Optional future follow-up migration** (do not modify this already-applied migration): consider tightening `orcid`/`scholar_url`/`research_fields` checks, explicitly revoking `PUBLIC` privileges, pinning `new.created_at := old.created_at` in the trigger, and adding this table to `verify_full_staging_schema.sql`.

---

## 6. Rollback Considerations

There is no automated down-migration script. Because `public.researcher_profiles` holds user-entered profile data:

1. **Always check row count and export data first** before dropping anything:
   ```sql
   select count(*) from public.researcher_profiles;
   -- Export rows before proceeding if count > 0
   ```
2. **Preferred rollback for app issues** (non-destructive): revert the backend/frontend release or stop calling `/api/profile` while leaving the RLS-protected table in place.
3. **Full schema removal (destructive — only when row count is 0 or backup is verified):**
   ```sql
   begin;
   drop trigger if exists researcher_profiles_touch_updated_at on public.researcher_profiles;
   drop table if exists public.researcher_profiles;
   drop function if exists public.researchgraph_touch_researcher_profile();
   commit;
   notify pgrst, 'reload schema';
   ```
4. Dropping the table does **not** delete rows from `auth.users` or any other `public.*` table (the FK is outbound from `researcher_profiles.owner_id` → `auth.users(id)`).
