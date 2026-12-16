---
name: corpsite-safe-object-deletion
description: Add or review safe deletion of confirmed test objects in a Corpsite registry, reusing the test employee kit dependency planner and audit path. Use when a registry needs a test-data delete preview and final SYSADMIN confirmation.
---

# Safe deletion of Corpsite test objects

Start with the registry's actual database root. A displayed row may be a view over an account, employee, person, document, or several objects. Resolve its stable IDs server-side and show that mapping in the preview. Do not infer ownership from a displayed name or login alone.

Reuse `app/services/test_employee_cleanup_service.py` when the root is an employee kit: `kit_preview`, `confirm_kit_origin`, and `kit_execute` already provide the dependency graph, generated evidence, one confirmation, snapshot checks, transaction, authorship sidecars, and audit. A new registry should add a thin adapter for its row identity and access rules; it should not copy the planner or create a second deletion engine. Reuse `TestEmployeeKitDialog` for the UI when its contract fits.

For a new root type, extend the shared planner only after checking its real foreign keys, composite keys, unkeyed ID references, snapshots, files, audit journals, and author columns. Classify each related row:

- **Owned:** exclusive to the confirmed test root. Include it and its children in the delete plan.
- **Shared:** contains another employee's or another document's data. Keep the parent; include only the confirmed root's separable children.
- **Protected history:** immutable audit, signed or sent history, or another person's data. Preserve it and retain original author IDs and names in the existing history sidecar or a documented immutable identity registry. If a safe split is unavailable, explain the blocker and keep deletion disabled.

The preview must list exact IDs, titles, counts, retained objects, blockers, and the child-to-parent delete order. Generate evidence for every candidate test object, but treat it as unconfirmed until an active SYSADMIN explicitly accepts one acknowledgment for the entire current manifest. A test-looking name is not proof. Do not let a registry button bypass the existing test-origin mark or server-side role check.

At confirmation and execution, recompute the full plan under the existing catalog and row locks. Compare its digest and selected IDs with the preview and accepted manifest; reject changes or new dependencies with a fresh preview. Delete children before parents in one transaction, write the actor, manifest, original authorship, and result to the existing audit, and leave protected shared data intact. After a synthetic deletion, check the root and owned rows are gone while shared rows, history, author identity, and audit remain.

For TEST releases, follow `AGENTS.md` and use the server-side release lock for the entire stage, build, migration, and switch. Do not touch PROD when the request limits work to TEST. Never delete an existing card when the request reserves the final decision for the SYSADMIN; test actual execution on a separate synthetic fixture.

Keep this skill current when the shared planner, confirmation contract, retained-history handling, audit, or post-delete checks change. Update the instructions alongside the code change, using verified behavior rather than an untested assumption.
