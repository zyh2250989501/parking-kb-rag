import sys
import tarfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import backup as backup_script  # noqa: E402


def make_repo(root: Path) -> None:
    (root / "corpus").mkdir()
    (root / "corpus" / "办法.pdf").write_bytes(b"%PDF-1.4")
    (root / "corpus" / "sources.yaml").write_text("docs: []\n", encoding="utf-8")
    (root / ".env").write_text("DEEPSEEK_API_KEY=test\n", encoding="utf-8")
    data = root / "data"
    data.mkdir()
    for name in ("chunks.jsonl", "documents.jsonl", "kb.sqlite"):
        (data / name).write_text("x\n", encoding="utf-8")
    # 这两个是能重建的，备份里不该出现。
    (data / "bm25.pkl").write_bytes(b"\x00")
    (data / "qdrant").mkdir()
    (data / "qdrant" / "meta.json").write_text("{}", encoding="utf-8")


def test_archive_holds_corpus_env_and_small_artifacts(tmp_path):
    make_repo(tmp_path)
    dest = tmp_path / "backups"

    archive = backup_script.create_backup(tmp_path, dest, keep=7)

    with tarfile.open(archive) as tar:
        names = set(tar.getnames())
    assert "corpus/办法.pdf" in names
    assert "corpus/sources.yaml" in names
    assert ".env" in names
    assert "data/chunks.jsonl" in names
    assert "data/documents.jsonl" in names
    assert "data/kb.sqlite" in names
    assert not any(name.startswith("data/qdrant") for name in names)
    assert "data/bm25.pkl" not in names


def test_keeps_only_the_newest_archives(tmp_path):
    make_repo(tmp_path)
    dest = tmp_path / "backups"
    dest.mkdir()
    for index in range(5):
        (dest / f"kb-2026010{index + 1}-000000.tar.gz").write_bytes(b"old")

    archive = backup_script.create_backup(tmp_path, dest, keep=3)

    remaining = sorted(path.name for path in dest.glob("kb-*.tar.gz"))
    assert len(remaining) == 3
    assert remaining[-1] == archive.name
