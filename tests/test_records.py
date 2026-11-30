"""記録と指示の仕組みが、リポジトリに揃っていることを確かめる（v0.2）。"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

TEMPLATES = ["issue.md", "decision.md", "journal.md", "deploy.md", "conversation.md"]


def test_instruction_file_exists_and_is_short():
    f = ROOT / "CLAUDE.md"
    assert f.exists()
    assert len(f.read_text(encoding="utf-8").splitlines()) <= 200


def test_record_templates_exist():
    for name in TEMPLATES:
        assert (ROOT / "docs" / "records" / "templates" / name).exists(), name


def test_pull_request_template_exists():
    assert (ROOT / ".github" / "pull_request_template.md").exists()


def test_env_file_is_ignored():
    assert ".env" in (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
