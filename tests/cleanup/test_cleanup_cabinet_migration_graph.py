"""The production bridge is ordered by the two-stage upgrade procedure."""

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


def test_existing_review_history_is_unchanged_and_final_is_a_merge():
    scripts = ScriptDirectory.from_config(Config(str(ROOT / "alembic.ini")))
    assert scripts.get_revision("th002cardreview").down_revision == "th001history"
    assert scripts.get_revision("th002cardreview").dependencies is None
    assert "selfcardprod003" not in _ancestors(scripts, "th002cardreview")
    assert "th002cardreview" in _ancestors(scripts, "td021intakeactor")
    assert set(_ids(scripts.get_revision("cleanupcabinet001").down_revision)) == {
        "selfcardprod003", "td021intakeactor"}
    assert {revision.revision for revision in scripts.get_revisions("heads")} == {
        "cleanupcabinet001"}
