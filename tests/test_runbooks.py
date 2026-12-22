"""Keeps alerts and runbooks in sync: every alert must link to a runbook that exists."""
import pytest

from sre import runbooks


def test_every_alert_has_an_existing_runbook():
    index = runbooks.runbook_index()
    assert len(index) == 7
    for alert, path in index.items():
        assert path.exists(), f"{alert} links to missing runbook {path.name}"
        assert path.name == f"{alert}.md"
        assert path.read_text(encoding="utf-8").startswith(f"# {alert}")


def test_every_alert_has_severity_and_summary():
    for rule in runbooks.list_alerts():
        assert rule["severity"] in {"critical", "warning"}, rule
        assert rule["summary"], rule


def test_every_runbook_is_linked_from_the_index_page():
    index_page = (runbooks.RUNBOOK_DIR / "README.md").read_text(encoding="utf-8")
    for alert in runbooks.runbook_index():
        assert f"({alert}.md)" in index_page


def test_get_runbook():
    assert "CrashLoopBackOff" in runbooks.get_runbook("ChatappPodCrashLooping")


@pytest.mark.parametrize("bad", ["../README", "ChatappPodCrashLooping.md", "", "a/b"])
def test_get_runbook_rejects_paths(bad):
    with pytest.raises(ValueError):
        runbooks.get_runbook(bad)


def test_get_runbook_unknown_alert_lists_known_ones():
    with pytest.raises(KeyError, match="ChatappPodCrashLooping"):
        runbooks.get_runbook("NoSuchAlert")
