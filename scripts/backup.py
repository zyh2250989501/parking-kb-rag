"""把语料、记账文件与能重建的小件打成一个包。

不备 data/qdrant 与 data/bm25.pkl：服务运行时它们是活的，在线拷贝可能拷出半截；
而两者都能由 chunks.jsonl 重建——serve.py 启动时发现缺了会自动重建。
恢复时解开这个包、起服务即可，不用先跑一遍重建。
"""

import argparse
import tarfile
from datetime import datetime
from pathlib import Path

ITEMS = (
    "corpus",
    ".env",
    "data/chunks.jsonl",
    "data/documents.jsonl",
    "data/kb.sqlite",
)
PREFIX = "kb-"


def prune(dest: Path, keep: int) -> None:
    archives = sorted(dest.glob(f"{PREFIX}*.tar.gz"))
    stale = archives[:-keep] if keep > 0 else archives
    for path in stale:
        path.unlink()


def create_backup(root: Path, dest: Path, keep: int = 7) -> Path:
    dest.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    archive = dest / f"{PREFIX}{stamp}.tar.gz"
    with tarfile.open(archive, "w:gz") as tar:
        for item in ITEMS:
            path = root / item
            if path.exists():
                tar.add(path, arcname=item)
    prune(dest, keep)
    return archive


def main() -> None:
    parser = argparse.ArgumentParser(description="打包知识库语料与索引状态。")
    parser.add_argument("--root", type=Path, default=Path("."))
    parser.add_argument("--dest", type=Path, default=None, help="默认 <root>/backups")
    parser.add_argument("--keep", type=int, default=7, help="保留最近几份")
    args = parser.parse_args()

    dest = args.dest or args.root / "backups"
    archive = create_backup(args.root, dest, args.keep)
    size = archive.stat().st_size / 1024 / 1024
    print(f"备份完成：{archive}（{size:.1f} MB）")


if __name__ == "__main__":
    main()
