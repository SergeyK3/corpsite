# Production package: employee card and guarded test-data cleanup

The source of this package is the `integration/selfcard-cleanup-20261129` commit recorded in the release report. Build it from that Git SHA; do not assemble files from the active TEST directory. The branch contains `origin/master` at `b355de00c5a577e55c3617be5be8fd3bb1efd45e`, deployed employee-card commit `79b9653f`, cleanup commit `0533d6b3`, two-stage migration commit `0ccbcd04`, and official-catalog protection commit `4065b64d`.

The deployed production backend and frontend both use `self-card-79b9653f-20261129`. A read-only inventory of 2,565 production source files under `app`, `alembic`, `corpsite-ui`, `scripts`, and `db` found 2,543 matching the integration base and 21 matching the deployed `79b9653f` commit. No source file differed from both. The single production-only file, `corpsite-ui/next-env.d.ts`, is generated. Existing systemd, environment files, shared dependencies and storage must be retained during rollout.

## Contents and boundaries

- Employee self-card requests and personnel review, guarded cleanup, official dictionary protection, production hotfixes already in `origin/master`, production Alembic revisions through `cleanupcabinet001`, and `scripts/ops/upgrade_cabinet_cleanup.py`.
- The independent TEST memo and operational-order work (`40618be5`, `c92af029`) is not in this branch. Do not copy its deployed TEST files into the production package.
- `alembic/test_only_versions/td024_cabinet_cleanup_test_merge.py` is retained in the repository for TEST history but excluded from the production archive. Production Alembic uses only `alembic/versions`; do not add `test_only_versions` to its version locations.
- No production table data, account, password, secret, upload, database dump, `node_modules`, or virtual environment is part of the Git package. Install dependencies from the committed lock/requirements files and retain production data paths.

## Reproduction and rollout gates

Create an immutable source archive with `git archive --format=zip --output=<archive> <release-sha> -- . ':(exclude)alembic/test_only_versions/**'`. Verify `git rev-parse <release-sha>` and archive SHA-256 before deployment. The archive contains the source and this manifest without the TEST-only migration directory.

Production currently reports `selfcardprod002`, non-null event actors, enabled `personnel_file_events_immutable` on relative change events, no cleanup archive tables, and `general`/`military` in the request-section constraint. These match the starting contract exercised on synthetic isolated PostgreSQL. Follow [cabinet-cleanup-two-stage-upgrade.md](cabinet-cleanup-two-stage-upgrade.md): verified backup, `selfcardprod003`, strict guard check, `cleanupcabinet001`, schema checks, backend/frontend health. Do not use `stamp` or edit `alembic_version`. Preserve the previous release for recovery.

The release gate includes the isolated PostgreSQL migration and cleanup suites, employee-card API tests, targeted frontend tests and TypeScript check. The repository-wide frontend suite currently contains unrelated failures and can exhaust the default Node heap; report these separately before authorizing production rollout. This document does not authorize a push, migration of a public database or deployment.
