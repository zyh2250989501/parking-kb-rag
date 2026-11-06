import argparse
import json
import logging
from dataclasses import asdict
from pathlib import Path

import uvicorn

from parking_kb.api.admin import AdminService
from parking_kb.api.auth import AdminAuth
from parking_kb.api.main import ChatService, create_app
from parking_kb.config import load_settings, use_offline_hub
from parking_kb.generate.client import CachedProvider, OpenAICompatibleProvider
from parking_kb.generate.schema import AnswerGenerator
from parking_kb.index.dense import COLLECTION, BgeM3Embedder, DenseIndex
from parking_kb.index.sparse import SparseIndex
from parking_kb.index.store import ChunkStore, load_chunks_jsonl
from parking_kb.ingest.pipeline import run_ingest
from parking_kb.retrieve.hybrid import HybridRetriever
from parking_kb.retrieve.onnx_reranker import OnnxReranker
from parking_kb.retrieve.rerank import BgeReranker
from parking_kb.types import DocumentMeta


def load_documents(path: Path) -> list[DocumentMeta]:
    with path.open(encoding="utf-8") as handle:
        return [
            DocumentMeta(**json.loads(line))
            for line in handle
            if line.strip()
        ]


def write_jsonl(items: list, path: Path) -> None:
    with path.open("w", encoding="utf-8") as handle:
        for item in items:
            handle.write(json.dumps(asdict(item), ensure_ascii=False) + "\n")


def _build_reranker(settings, backend: str, device: str):
    """auto/onnx 优先走 GPU 上的 ONNX，失败回退 torch。

    不用 --device 判断：这个参数是给 torch 侧的嵌入模型用的，而这台机器上
    装的是 CPU 版 torch，device 恒为 cpu，用它判断会永远走不到 GPU。
    """
    model_path = settings.data_dir / "reranker_onnx" / "model.onnx"
    if backend != "torch" and model_path.exists():
        try:
            reranker = OnnxReranker.load(
                model_path, max_length=settings.rerank_max_length
            )
            print(f"重排后端：ONNX（{reranker.session.get_providers()[0]}）", flush=True)
            return reranker
        except Exception as exc:  # noqa: BLE001 - 回退到 torch，不阻断启动
            print(f"ONNX 重排不可用（{exc}），回退 torch", flush=True)
    return BgeReranker(
        settings.reranker_model,
        device=device,
        max_length=settings.rerank_max_length,
    )


def main() -> None:
    # 问答日志、限流告警走 logging；uvicorn 只配它自己的 logger，不配根 logger。
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    parser = argparse.ArgumentParser(description="Serve the RAG chat demo.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--chunks", type=Path, default=Path("data/chunks.jsonl"))
    parser.add_argument(
        "--documents", type=Path, default=Path("data/documents.jsonl")
    )
    parser.add_argument("--db", type=Path, default=Path("data/kb.sqlite"))
    parser.add_argument("--dense-dir", type=Path, default=Path("data/qdrant"))
    parser.add_argument("--bm25", type=Path, default=Path("data/bm25.pkl"))
    parser.add_argument("--env", type=Path, default=Path(".env"))
    parser.add_argument("--device", default=None)
    parser.add_argument(
        "--rerank-backend", choices=("auto", "onnx", "torch"), default="auto"
    )
    parser.add_argument("--rebuild-index", action="store_true")
    parser.add_argument(
        "--allow-online",
        action="store_true",
        help="允许访问 huggingface.co；只有首次下载模型时才需要",
    )
    args = parser.parse_args()

    # 必须在任何模型加载之前设置：模型都已经缓存在本地了。
    use_offline_hub(args.allow_online)

    env_file = args.env if args.env.exists() else None
    settings = load_settings(env_file)
    device = args.device or settings.device

    chunks = load_chunks_jsonl(args.chunks)
    store = ChunkStore(args.db)
    store.upsert_documents(load_documents(args.documents))
    store.upsert_chunks(chunks)

    embedder = BgeM3Embedder(settings.embedding_model, device=device)
    dense = DenseIndex(args.dense_dir)
    if args.rebuild_index or not dense.client.collection_exists(COLLECTION):
        dense.build(chunks, embedder)
    if args.rebuild_index or not args.bm25.exists():
        sparse = SparseIndex.build(chunks)
        sparse.save(args.bm25)
    else:
        sparse = SparseIndex.load(args.bm25)

    reranker = _build_reranker(settings, args.rerank_backend, device)
    generator = AnswerGenerator(
        CachedProvider(
            OpenAICompatibleProvider(
                base_url=settings.deepseek_base_url,
                api_key=settings.deepseek_api_key,
                model=settings.deepseek_model,
                max_tokens=settings.chat_max_tokens,
            ),
            settings.data_dir / "llm_cache",
        )
    )
    retriever = HybridRetriever(dense, sparse, store, embedder, reranker)

    def rebuild() -> dict:
        """管理页的「重建索引」：重扫语料 → 重写库 → 重建两路索引。"""
        report = run_ingest(settings.corpus_dir, settings.data_dir)
        new_chunks = load_chunks_jsonl(settings.data_dir / "chunks.jsonl")
        new_documents = load_documents(settings.data_dir / "documents.jsonl")
        if not new_chunks:
            # 先别动现有索引：语料目录清空或全部解析失败时，保住还能用的旧库。
            raise ValueError("语料目录里没有可入库的文档，已保留原索引")
        store.replace_all(new_documents, new_chunks)
        dense.build(new_chunks, embedder)
        new_sparse = SparseIndex.build(new_chunks)
        new_sparse.save(args.bm25)
        retriever.sparse = new_sparse
        retriever.refresh_documents()
        return {
            "documents": report.document_count,
            "chunks": report.chunk_count,
            "failures": [f"{item.path}：{item.error}" for item in report.failures],
        }

    def remove(filename: str, doc_id: str) -> dict:
        """删一份文档：文件、库、两路索引、两个 jsonl，一样都不能漏。

        jsonl 尤其不能漏：启动时是从它们喂库和索引的，只删 SQLite 的话
        重启之后这份文档会原地复活。
        """
        chunks_path = settings.data_dir / "chunks.jsonl"
        documents_path = settings.data_dir / "documents.jsonl"
        (settings.corpus_dir / filename).unlink(missing_ok=True)
        store.delete_document(doc_id)
        dense.delete_documents([doc_id])

        before = load_chunks_jsonl(chunks_path)
        remaining = [item for item in before if item.doc_id != doc_id]
        write_jsonl(remaining, chunks_path)
        write_jsonl(
            [item for item in load_documents(documents_path) if item.doc_id != doc_id],
            documents_path,
        )

        new_sparse = SparseIndex.build(remaining)
        new_sparse.save(args.bm25)
        retriever.sparse = new_sparse
        retriever.refresh_documents()
        return {"chunks": len(before) - len(remaining)}

    service = ChatService(retriever, generator, store)
    admin = AdminService(
        store,
        corpus_dir=settings.corpus_dir,
        data_dir=settings.data_dir,
        reindex=rebuild,
        remove=remove,
    )
    auth = AdminAuth(settings.admin_username, settings.admin_password)
    if not auth.enabled:
        print(
            "警告：未设置 ADMIN_PASSWORD，管理页与上传/删除/重建接口已关闭",
            flush=True,
        )
    app = create_app(service, admin, auth=auth)
    try:
        uvicorn.run(app, host=args.host, port=args.port)
    finally:
        dense.close()
        store.close()


if __name__ == "__main__":
    main()
