"""The production bridge must precede the existing review migration."""

from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory


ROOT = Path(__file__).resolve().parents[2]


def _ids(value):
    if value is None:
        return ()
    return (value,) if isinstance(value, str) else tuple(value)


def _ancestors(scripts: ScriptDirectory, revision_id: str) -> set[str]:
    found: set[str] = set()
    pending = [revision_id]
    while pending:
        current = scripts.get_revision(pending.pop())
        for parent in (*_ids(current.down_revision), *_ids(current.dependencies)):
            if parent not in found:
                found.add(parent)
                pending.append(parent)
    return found


def test_guard_bridge_precedes_review_and_final_reconciliation():
    scripts = ScriptDirectory.from_config(Config(str(ROOT / "alembic.ini")))
    assert "selfcardprod003" in _ancestors(scripts, "th002cardreview")
    assert "th002cardreview" in _ancestors(scripts, "td021intakeactor")
    assert {"selfcardprod003", "td021intakeactor"}.issubset(
        _ancestors(scripts, "cleanupcabinet001"))
    assert {revision.revision for revision in scripts.get_revisions("heads")} == {
        "cleanupcabinet001"}
