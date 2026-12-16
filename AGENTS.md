# Corpsite project rules for agents

## Safe deletion of test data

When developing or changing a procedure that deletes test data in any Corpsite
registry, apply `.codex/skills/corpsite-safe-object-deletion/SKILL.md`.
Reuse the existing dependency planner, confirmation, transaction, authorship,
and audit path where the object model permits. Update that skill in the same
change whenever the shared deletion mechanism or its safety rules change.

## Public TEST releases

Every operation that creates, builds, publishes, switches, rolls back, or
removes a release under `/opt/projects/corpsite-hire-prep/releases` **must**
hold the single TEST `flock` for the entire operation. Use the server-side
launcher `/opt/projects/corpsite-hire-prep/ops/hire_test_release_lock.py`:

```bash
sudo python3 /opt/projects/corpsite-hire-prep/ops/hire_test_release_lock.py \
  --operation stage -- bash -s < stage-test.sh
```

Use `--operation build`, `switch`, or `rollback` for the corresponding command.
Run any TEST database migration that is part of a deployment inside the same
guarded deployment window.
Pass the whole SSH script through the launcher on the **server**; do not lock
only the local preparation step. Do not run bare `npm run build`, `rsync`,
`systemctl` switch commands, rollback scripts, or old copies of one-shot
scripts against TEST outside this launcher. Python TEST stage/switch scripts
require the lock descriptor inherited from the launcher and reject direct
execution. The launcher runs
as root; do not nest `sudo` inside its child command.

For cleanup, use only
`sudo python3 /opt/projects/corpsite-hire-prep/ops/cleanup_hire_test_releases.py`
for dry-run or the same command with `--apply` when deletion is authorized.
The cleaner takes the same lock itself. Never replace or remove the lock file.
Record successful TEST switches through the launcher so the last three
complete rollback pairs remain protected. If active releases, history,
dependencies, or open-file checks disagree, stop and investigate.

The TEST cleanup timer was enabled on 16 December 2026 after explicit
authorization and a successful dry-run. Keep the fail-closed cleaner, shared
lock, and retention policy in place. PROD and Learn have separate release trees and must not be
changed while working on TEST retention. See
`docs/deploy/test-release-retention.md` for installation, policy, and recovery.
