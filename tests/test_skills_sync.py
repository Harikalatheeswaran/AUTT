from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIVE = ROOT / ".github" / "skills"
STUDY = ROOT / "Agent" / "Skills"
STUDY_ONLY = {"README.md"}


def _read(path: Path) -> bytes:
    return path.read_bytes().replace(b"\r\n", b"\n")


def _files(root: Path) -> set[str]:
    return {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}


def find_drift(live: Path, study: Path, study_only: set[str] = frozenset()) -> list[str]:
    live_files = _files(live)
    study_files = _files(study) - set(study_only)
    problems = [f"missing in Agent/Skills: {name}" for name in sorted(live_files - study_files)]
    problems += [f"missing in .github/skills: {name}" for name in sorted(study_files - live_files)]
    problems += [
        f"differs: {name}"
        for name in sorted(live_files & study_files)
        if _read(live / name) != _read(study / name)
    ]
    return problems


def test_skill_trees_are_identical():
    assert find_drift(LIVE, STUDY, STUDY_ONLY) == []


def test_find_drift_reports_missing_extra_and_changed(tmp_path):
    live, study = tmp_path / "live", tmp_path / "study"
    for root in (live, study):
        root.mkdir()
    (live / "same.md").write_bytes(b"a\r\nb")
    (study / "same.md").write_bytes(b"a\nb")
    (live / "changed.md").write_text("one")
    (study / "changed.md").write_text("two")
    (live / "only_live.md").write_text("x")
    (study / "only_study.md").write_text("y")
    (study / "README.md").write_text("allowed")

    assert find_drift(live, study, {"README.md"}) == [
        "missing in Agent/Skills: only_live.md",
        "missing in .github/skills: only_study.md",
        "differs: changed.md",
    ]
