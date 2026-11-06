import os
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


def use_offline_hub(allow_online: bool = False) -> None:
    """模型都从本地缓存加载，联网只在首次下载时需要。

    huggingface.co 不可达时，`SentenceTransformer` 仍会拿
    `local_files_only=False` 去拉模板文件，连接超时后误报
    「Unrecognized processing class」——缓存其实是好的（ADR-018）。
    用 setdefault，不覆盖用户自己设的值。
    """
    if not allow_online:
        os.environ.setdefault("HF_HUB_OFFLINE", "1")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=None, extra="ignore", case_sensitive=False)

    deepseek_api_key: str
    deepseek_base_url: str = "https://api.deepseek.com"
    deepseek_model: str = "deepseek-chat"
    # 单次回答的输出上限。不设就按服务端默认，可能是几千 token。
    chat_max_tokens: int = 800
    siliconflow_api_key: str = ""
    siliconflow_base_url: str = "https://api.siliconflow.cn/v1"
    judge_model: str = "Qwen/Qwen2.5-72B-Instruct"
    embedding_model: str = "BAAI/bge-m3"
    reranker_model: str = "BAAI/bge-reranker-v2-m3"
    rerank_max_length: int = 512
    data_dir: Path = Path("data")
    corpus_dir: Path = Path("corpus")
    device: str = "cuda"
    # 管理页的共享口令。留空即关闭管理功能（含上传、删除、重建）。
    admin_username: str = "admin"
    admin_password: str = ""


def load_settings(env_file: Path | None = None) -> Settings:
    return Settings(_env_file=env_file)
