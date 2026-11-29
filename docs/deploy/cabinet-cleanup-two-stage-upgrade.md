# Cabinet cleanup: two-stage schema update

This release keeps the applied `th001history` and `th002cardreview` migrations unchanged. The production Alembic graph has two branches after the shared base. `cleanupcabinet001` merges `td021intakeactor` and `selfcardprod003`. The graph alone does **not** order the latter before `th002cardreview`; the checked procedure does.

```text
production selfcardprod002 -> selfcardprod003 (strict relative-event guard)
                                      \
shared base -> th001history -> th002cardreview -> ... -> td021intakeactor
                                      /                  \
                                      cleanupcabinet001 <-+
```

`alembic/test_only_versions/td024_cabinet_cleanup_test_merge.py` is outside the normal production version location. It merges the deployed TEST head `td023unifiedtestmerge` with `cleanupcabinet001`, reconciles `general`/`military` and nullable `actor_id`, validates both strict history guard functions, and installs a missing guard trigger only when its function is already valid. A disabled or unexpected trigger stops the upgrade. The deployed TEST-only migration files must be supplied alongside it when upgrading TEST. They are not part of the production release migration path.

## Production procedure (future deployment only)

1. Take and verify a restorable database backup. Confirm the actual release files, DB identity, app DB role, and current revision `selfcardprod002`. Keep the previous application release available.
2. Configure `DATABASE_URL` for the intended database. Set explicit local backend and frontend health URLs for that deployment. Run:

   ```text
   python -m scripts.ops.upgrade_cabinet_cleanup --expected-db <database_name> --backend-health-url http://127.0.0.1:<backend_port>/health --frontend-url http://127.0.0.1:<frontend_port>/
   ```

3. The script checks the baseline schema, applies **only** `selfcardprod003`, verifies the enabled strict guard and revision, then applies `cleanupcabinet001`. It checks nullable event actors, strict snapshot guards, required tables and card sections, then checks both application URLs. Any failed check stops with `STOPPED:` and a nonzero exit code. No `stamp` or direct version-table edit is used.
4. If interrupted after stage 1, inspect the reported failure and rerun the same command. The script recognizes `selfcardprod003`, verifies its guard, and proceeds to stage 2 without reapplying stage 1. If it reports any other revision or missing guard, stop and investigate; do not run a generic `alembic upgrade head`.
5. If the DB reaches `cleanupcabinet001` but an application health check fails, keep traffic on the previous release while diagnosing application compatibility. A rerun verifies the final schema and repeats health checks.

After cleanup has archived history, a schema downgrade can reject nullable historical actors and would risk losing the new archive contract. For a failed rollout, keep the DB at its verified revision and restore the previous application only if compatible; otherwise restore the verified database backup and application together. Do not bypass guards or alter `alembic_version` manually. Verify revision, table owners, role privileges and application health after recovery.

## TEST procedure (future deployment only)

Confirm the deployed TEST Alembic revision `td023unifiedtestmerge` and its actual migration source files. Use a version location containing the production migration files, the deployed TEST-only migration files and `alembic/test_only_versions`; target `td024cabinetcleanupmerge`. Validate the final revision, `general` and `military` constraint, nullable actors, both enabled archive guards, role privileges, and TEST frontend/backend health. Keep the TEST-only files out of the production version location. Do not copy TEST or production personal data to local testing.

The existing `run_isolated_test_db.py` seeds the required initial roles and users. Synthetic tests also use its `_seed_catalogs` helper. TEST history replay stages at `td016employeehistory` before the deployed `td023unifiedtestmerge`, matching the recorded TEST deployment sequence. The separate TEST merge runs after both the TEST and production cleanup lines and is idempotent for already present section values and nullable actors.

## Remaining gates

- A rollout must use the complete intended application composition; a directory name alone does not prove frontend/backend contents.
- The bridge and final merge require the application's migration role to own or be permitted to alter their tables and functions. Check the actual production and TEST roles before rollout.
- Existing protective blockers for unit 27 and task 16 remain. This release does not classify uncertain data as test data.
- Direct card-editing tests that fail on the deployed self-card source are tracked separately from this integration's regressions.
