-- Read-only verification script for 20270102000001_add_researcher_profiles.sql.
-- Strictly read-only (SELECT statements only). Safe to run on staging after applying the migration.
-- Every check emits explicit PASS, FAIL, or WARNING status values.

-- CHECK 1: Table exists with Row Level Security enabled
SELECT
    'CHECK_1_TABLE_AND_RLS' AS check_id,
    'public.researcher_profiles' AS target,
    (c.oid IS NOT NULL) AS exists_flag,
    coalesce(c.relrowsecurity, false) AS rls_enabled,
    CASE
        WHEN c.oid IS NULL THEN 'FAIL'
        WHEN NOT c.relrowsecurity THEN 'FAIL'
        ELSE 'PASS'
    END AS status,
    CASE
        WHEN c.oid IS NULL THEN 'Table public.researcher_profiles is missing.'
        WHEN NOT c.relrowsecurity THEN 'Row Level Security is disabled on public.researcher_profiles.'
        ELSE 'Table exists with RLS enabled.'
    END AS detail
FROM (SELECT 1) AS _
LEFT JOIN pg_namespace n ON n.nspname = 'public'
LEFT JOIN pg_class c ON c.relnamespace = n.oid AND c.relname = 'researcher_profiles' AND c.relkind = 'r';

-- CHECK 2: All 11 expected columns exist with expected types and NOT NULL constraints
WITH expected_columns (col_name, expected_type) AS (
    VALUES
        ('owner_id', 'uuid'),
        ('full_name', 'text'),
        ('role_title', 'text'),
        ('affiliation', 'text'),
        ('bio', 'text'),
        ('orcid', 'text'),
        ('scholar_url', 'text'),
        ('visibility', 'text'),
        ('research_fields', 'text[]'),
        ('created_at', 'timestamp with time zone'),
        ('updated_at', 'timestamp with time zone')
),
actual_columns AS (
    SELECT
        a.attname AS col_name,
        format_type(a.atttypid, a.atttypmod) AS actual_type,
        a.attnotnull AS is_not_null
    FROM pg_class c
    JOIN pg_namespace n ON n.oid = c.relnamespace AND n.nspname = 'public'
    JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped
    WHERE c.relname = 'researcher_profiles' AND c.relkind = 'r'
)
SELECT
    'CHECK_2_COLUMNS' AS check_id,
    ec.col_name AS target,
    ac.actual_type,
    coalesce(ac.is_not_null, false) AS is_not_null,
    CASE
        WHEN ac.col_name IS NULL THEN 'FAIL'
        WHEN ac.actual_type <> ec.expected_type THEN 'FAIL'
        WHEN NOT ac.is_not_null THEN 'FAIL'
        ELSE 'PASS'
    END AS status
FROM expected_columns ec
LEFT JOIN actual_columns ac ON ac.col_name = ec.col_name
ORDER BY ec.col_name;

-- CHECK 3: Primary key on owner_id and ON DELETE CASCADE FK to auth.users(id)
SELECT
    'CHECK_3_OWNER_FK' AS check_id,
    'owner_id' AS target,
    exists (
        SELECT 1
        FROM pg_constraint con
        JOIN pg_class c ON c.oid = con.conrelid
        JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = 'public'
          AND c.relname = 'researcher_profiles'
          AND con.contype = 'p'
          AND con.conkey = ARRAY[(
              SELECT attnum FROM pg_attribute
              WHERE attrelid = c.oid AND attname = 'owner_id' AND NOT attisdropped
          )]
    ) AS has_owner_pk,
    exists (
        SELECT 1
        FROM pg_constraint con
        JOIN pg_class c ON c.oid = con.conrelid
        JOIN pg_namespace n ON n.oid = c.relnamespace
        JOIN pg_class ref_c ON ref_c.oid = con.confrelid
        JOIN pg_namespace ref_n ON ref_n.oid = ref_c.relnamespace
        WHERE n.nspname = 'public'
          AND c.relname = 'researcher_profiles'
          AND con.contype = 'f'
          AND ref_n.nspname = 'auth'
          AND ref_c.relname = 'users'
          AND con.conkey = ARRAY[(
              SELECT attnum FROM pg_attribute
              WHERE attrelid = c.oid AND attname = 'owner_id' AND NOT attisdropped
          )]
          AND con.confkey = ARRAY[(
              SELECT attnum FROM pg_attribute
              WHERE attrelid = ref_c.oid AND attname = 'id' AND NOT attisdropped
          )]
          AND con.confdeltype = 'c'
    ) AS has_cascade_fk,
    CASE
        WHEN exists (
            SELECT 1
            FROM pg_constraint con
            JOIN pg_class c ON c.oid = con.conrelid
            JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE n.nspname = 'public'
              AND c.relname = 'researcher_profiles'
              AND con.contype = 'p'
              AND con.conkey = ARRAY[(
                  SELECT attnum FROM pg_attribute
                  WHERE attrelid = c.oid AND attname = 'owner_id' AND NOT attisdropped
              )]
        ) AND exists (
            SELECT 1
            FROM pg_constraint con
            JOIN pg_class c ON c.oid = con.conrelid
            JOIN pg_namespace n ON n.oid = c.relnamespace
            JOIN pg_class ref_c ON ref_c.oid = con.confrelid
            JOIN pg_namespace ref_n ON ref_n.oid = ref_c.relnamespace
            WHERE n.nspname = 'public'
              AND c.relname = 'researcher_profiles'
              AND con.contype = 'f'
              AND ref_n.nspname = 'auth'
              AND ref_c.relname = 'users'
              AND con.conkey = ARRAY[(
                  SELECT attnum FROM pg_attribute
                  WHERE attrelid = c.oid AND attname = 'owner_id' AND NOT attisdropped
              )]
              AND con.confkey = ARRAY[(
                  SELECT attnum FROM pg_attribute
                  WHERE attrelid = ref_c.oid AND attname = 'id' AND NOT attisdropped
              )]
              AND con.confdeltype = 'c'
        ) THEN 'PASS'
        ELSE 'FAIL'
    END AS status;

-- CHECK 4: Trigger function exists, is SECURITY INVOKER, and pins search_path=public
SELECT
    'CHECK_4_TRIGGER_FUNCTION' AS check_id,
    'public.researchgraph_touch_researcher_profile()' AS target,
    (p.oid IS NOT NULL) AS exists_flag,
    coalesce(p.prosecdef, false) AS is_security_definer,
    p.proconfig,
    CASE
        WHEN p.oid IS NULL THEN 'FAIL'
        WHEN p.prosecdef THEN 'FAIL'
        WHEN NOT ('search_path=public' = ANY(coalesce(p.proconfig, ARRAY[]::text[]))) THEN 'WARNING'
        ELSE 'PASS'
    END AS status
FROM (SELECT 1) AS _
LEFT JOIN pg_namespace n ON n.nspname = 'public'
LEFT JOIN pg_proc p ON p.pronamespace = n.oid AND p.proname = 'researchgraph_touch_researcher_profile';

-- CHECK 5: BEFORE UPDATE trigger exists and is enabled
SELECT
    'CHECK_5_TRIGGER' AS check_id,
    'researcher_profiles_touch_updated_at' AS target,
    (t.oid IS NOT NULL) AS exists_flag,
    t.tgenabled,
    CASE
        WHEN t.oid IS NULL THEN 'FAIL'
        WHEN t.tgenabled NOT IN ('O', 'A') THEN 'FAIL'
        ELSE 'PASS'
    END AS status
FROM (SELECT 1) AS _
LEFT JOIN pg_namespace n ON n.nspname = 'public'
LEFT JOIN pg_class c ON c.relnamespace = n.oid AND c.relname = 'researcher_profiles'
LEFT JOIN pg_trigger t ON t.tgrelid = c.oid
    AND t.tgname = 'researcher_profiles_touch_updated_at'
    AND NOT t.tgisinternal;

-- CHECK 6: All 4 owner-scoped RLS policies exist for authenticated only
WITH expected_policies (policy_name, expected_cmd) AS (
    VALUES
        ('researcher_profiles_owner_select', 'SELECT'),
        ('researcher_profiles_owner_insert', 'INSERT'),
        ('researcher_profiles_owner_update', 'UPDATE'),
        ('researcher_profiles_owner_delete', 'DELETE')
)
SELECT
    'CHECK_6_RLS_POLICIES' AS check_id,
    ep.policy_name AS target,
    pp.cmd,
    pp.roles,
    pp.qual,
    pp.with_check,
    CASE
        WHEN pp.policyname IS NULL THEN 'FAIL'
        WHEN pp.cmd <> ep.expected_cmd THEN 'FAIL'
        WHEN pp.roles <> ARRAY['authenticated']::name[] THEN 'FAIL'
        WHEN ep.expected_cmd IN ('SELECT', 'UPDATE', 'DELETE')
            AND coalesce(pp.qual, '') NOT ILIKE '%auth.uid()%' THEN 'FAIL'
        WHEN ep.expected_cmd IN ('INSERT', 'UPDATE')
            AND coalesce(pp.with_check, '') NOT ILIKE '%auth.uid()%' THEN 'FAIL'
        ELSE 'PASS'
    END AS status
FROM expected_policies ep
LEFT JOIN pg_policies pp
    ON pp.schemaname = 'public'
   AND pp.tablename = 'researcher_profiles'
   AND pp.policyname = ep.policy_name
ORDER BY ep.policy_name;

-- CHECK 7: Zero privileges for anon and PUBLIC
WITH forbidden_grantees (grantee) AS (
    VALUES ('anon'), ('PUBLIC')
),
grants AS (
    SELECT
        fg.grantee,
        string_agg(tp.privilege_type, ', ' ORDER BY tp.privilege_type) AS granted_privileges
    FROM forbidden_grantees fg
    LEFT JOIN information_schema.table_privileges tp
        ON tp.table_schema = 'public'
       AND tp.table_name = 'researcher_profiles'
       AND tp.grantee = fg.grantee
    GROUP BY fg.grantee
)
SELECT
    'CHECK_7_NO_ANON_OR_PUBLIC_PRIVS' AS check_id,
    g.grantee AS target,
    g.granted_privileges,
    CASE
        WHEN g.granted_privileges IS NOT NULL THEN 'FAIL'
        ELSE 'PASS'
    END AS status
FROM grants g
ORDER BY g.grantee;

-- CHECK 8: Exact least-privilege grants for authenticated (no TRUNCATE/REFERENCES/TRIGGER)
SELECT
    'CHECK_8_AUTHENTICATED_PRIVS' AS check_id,
    'authenticated' AS target,
    string_agg(tp.privilege_type, ', ' ORDER BY tp.privilege_type) AS granted_privileges,
    CASE
        WHEN string_agg(tp.privilege_type, ', ' ORDER BY tp.privilege_type) = 'DELETE, INSERT, SELECT, UPDATE'
            THEN 'PASS'
        ELSE 'FAIL'
    END AS status
FROM information_schema.table_privileges tp
WHERE tp.table_schema = 'public'
  AND tp.table_name = 'researcher_profiles'
  AND tp.grantee = 'authenticated';
