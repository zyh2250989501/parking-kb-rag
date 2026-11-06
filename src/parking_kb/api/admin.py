from datetime import datetime
from pathlib import Path
from threading import Lock
from time import perf_counter
from typing import Callable

from parking_kb.index.store import ChunkStore
from parking_kb.ingest.parse.registry import SUPPORTED_EXTENSIONS

# 只接受解析器真能读的格式；存进来却入不了库，比直接拒绝更糟。
# 语料目录里的记账/词典文件（sources.yaml、jieba_userdict.txt 等）不在此列，
# 所以按扩展名过滤时它们本来就不会被算作待入库文档。
UPLOAD_EXTENSIONS = SUPPORTED_EXTENSIONS


class UploadRejected(ValueError):
    """上传的文件不该进语料目录。"""


class UploadConflict(ValueError):
    """同名文件已存在，不静默覆盖。"""


class ReindexUnavailable(RuntimeError):
    """服务没有配置重建入口。"""


class ReindexBusy(RuntimeError):
    """上一次重建还没结束。"""


class DocumentNotFound(LookupError):
    """库里没有这个名字对应的文档。"""


class DeleteUnavailable(RuntimeError):
    """服务没有配置删除入口。"""


class AdminService:
    def __init__(
        self,
        store: ChunkStore,
        corpus_dir: Path,
        data_dir: Path,
        reindex: Callable[[], dict] | None = None,
        remove: Callable[[str, str], dict] | None = None,
    ):
        self.store = store
        self.corpus_dir = corpus_dir
        self.data_dir = data_dir
        self.reindex = reindex
        self.remove = remove
        self._reindex_lock = Lock()

    def status(self) -> dict:
        chunks = self.store.count_chunks()
        snapshot = self.data_dir / "chunks.jsonl"
        return {
            "documents": len(self.store.list_documents()),
            "chunks": chunks,
            "corpus_files": len(self._corpus_files()),
            "ready": chunks > 0,
            "snapshot_at": (
                datetime.fromtimestamp(snapshot.stat().st_mtime).isoformat(
                    timespec="minutes"
                )
                if snapshot.exists()
                else None
            ),
            "reindexing": self._reindex_lock.locked(),
        }

    def save_upload(self, filename: str, data: bytes) -> dict:
        # 只取 basename：浏览器传上来的名字可能带路径。
        name = Path(filename).name
        if not name or name.startswith("."):
            raise UploadRejected("文件名无效")
        if Path(name).suffix.lower() not in UPLOAD_EXTENSIONS:
            allowed = "、".join(sorted(UPLOAD_EXTENSIONS))
            raise UploadRejected(f"只支持 {allowed}")
        if not data:
            raise UploadRejected("文件是空的")
        self.corpus_dir.mkdir(parents=True, exist_ok=True)
        target = self.corpus_dir / name
        if target.exists():
            raise UploadConflict(f"语料目录里已有 {name}")
        target.write_bytes(data)
        return {"saved": name, "bytes": len(data)}

    def documents(self) -> dict:
        """管理页的文档表：库里的记录 + 对应文件还在不在。"""
        counts = self.store.count_chunks_by_doc()
        items = [
            {
                "doc_id": meta.doc_id,
                "filename": meta.source_path,
                "title": meta.title,
                "doc_type": meta.doc_type,
                "status": meta.status,
                "doc_no": meta.doc_no,
                "effective_date": meta.effective_date,
                "page_count": meta.page_count,
                "chunks": counts.get(meta.doc_id, 0),
                "exists": bool(meta.source_path)
                and (self.corpus_dir / meta.source_path).is_file(),
            }
            for meta in self.store.list_documents()
        ]
        # 按文件名排：库里默认按 doc_id（内容哈希）排，人眼看不出来顺序。
        items.sort(key=lambda item: (item["filename"] or item["title"]))
        return {"documents": items, "total": len(items)}

    def delete_document(self, filename: str) -> dict:
        if self.remove is None:
            raise DeleteUnavailable("未配置删除入口")
        relative = self._resolve(filename)
        meta = next(
            (
                item
                for item in self.store.list_documents()
                if item.source_path == relative
            ),
            None,
        )
        if meta is None:
            raise DocumentNotFound(f"库里没有 {filename}")
        # 重建期间删文档，会让索引和语料对不上。
        if not self._reindex_lock.acquire(blocking=False):
            raise ReindexBusy("索引正在重建")
        try:
            result = self.remove(filename, meta.doc_id)
        finally:
            self._reindex_lock.release()
        return {"removed": filename, "doc_id": meta.doc_id, **result}

    def _resolve(self, filename: str) -> str:
        """只允许删语料目录里的文件，且必须在目录内。"""
        root = self.corpus_dir.resolve()
        target = (self.corpus_dir / filename).resolve()
        if target == root or not target.is_relative_to(root):
            raise UploadRejected("文件名无效")
        return target.relative_to(root).as_posix()

    def run_reindex(self) -> dict:
        if self.reindex is None:
            raise ReindexUnavailable("未配置重建索引")
        if not self._reindex_lock.acquire(blocking=False):
            raise ReindexBusy("索引正在重建")
        started = perf_counter()
        try:
            report = self.reindex()
        finally:
            self._reindex_lock.release()
        return {**report, "duration_ms": int((perf_counter() - started) * 1000)}

    def _corpus_files(self) -> list[str]:
        if not self.corpus_dir.exists():
            return []
        return sorted(
            path.name
            for path in self.corpus_dir.iterdir()
            if path.is_file() and path.suffix.lower() in UPLOAD_EXTENSIONS
        )
