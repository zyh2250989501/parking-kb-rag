# 部署到内网服务器

目标机：Dell 塔式服务器（服务编号 `BRVP2G3`），无独显，CPU 推理。
以下步骤按 Ubuntu 22.04 / 24.04 写，路径假设装在 `/opt/parking-kb`。

## 1. 准备

```bash
sudo useradd -r -s /bin/bash -m parking
sudo mkdir -p /opt/parking-kb && sudo chown parking:parking /opt/parking-kb
# 把仓库、corpus/、data/、.venv/ 整个拷过来（data/ 可以不带，启动会重建）
sudo -u parking cp -r ./* /opt/parking-kb/
```

离线环境用移动硬盘带：仓库 + `pip download` 出来的 wheel 包 + 模型缓存目录
（`~/.cache/huggingface`、`data/reranker_onnx`）。

```bash
python3 -m venv .venv
.venv/bin/pip install --no-index --find-links=/media/usb/wheels -r requirements.txt
```

## 2. 配置口令

`.env` 里必须有 `ADMIN_PASSWORD`，否则管理页与上传/删除/重建接口全部关闭（503）：

```ini
ADMIN_USERNAME=admin
ADMIN_PASSWORD=换成一个足够长的口令
```

`.env` 已在 `.gitignore` 里，别提交，别贴到文档或聊天里。

## 3. 装服务

```bash
sudo cp deploy/parking-kb.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now parking-kb
systemctl status parking-kb
journalctl -u parking-kb -f      # 看日志
```

改完 `.env` 需要 `sudo systemctl restart parking-kb`。

## 4. 首次验证

1. 浏览器打开 `http://<服务器内网IP>:8000/`，能问答。
2. `/admin` 弹出登录框，输入第 2 步的口令。
3. 管理页的「已有文档」表里有文件名——**如果没有，先点一次「重建索引」**，
   旧库没有 `source_path` 字段，重建后才会补上。
4. 拔掉外网（或 `sudo ufw deny out to any`）重启服务，问答仍可用。

## 5. 备份

```bash
sudo -u parking .venv/bin/python scripts/backup.py
```

产物在 `backups/kb-<日期>-<时间>.tar.gz`，保留最近 7 份。
备份内容：`corpus/`、`.env`、`data/chunks.jsonl`、`data/documents.jsonl`、`data/kb.sqlite`。
不备 `data/qdrant` 与 `data/bm25.pkl`——它们在运行时是活的，在线拷贝可能拷坏，而且启动时会自动重建。

建议挂个每日定时任务：

```bash
sudo -u parking crontab -e
# 0 2 * * * cd /opt/parking-kb && .venv/bin/python scripts/backup.py >> backups/backup.log 2>&1
```

**备份要落到另一块盘上**，同一块盘坏了备份跟着一起没。

恢复：解包到 `/opt/parking-kb`，起服务。缺的向量索引和 BM25 会在启动时重建（慢几分钟），问答随即可用。

## 6. 如果那台机器装的是 Windows

systemd 用不了，替代方案二选一：

- **任务计划程序**：新建任务，「触发器」设为开机时，「操作」填
  `D:\parking-kb\.venv\Scripts\python.exe -u scripts\serve.py --host 0.0.0.0 --port 8000 --device cpu`，
  勾选「不管用户是否登录都要运行」「使用最高权限运行」。
- **NSSM**（`nssm install parking-kb`）：把上面的命令填进去，自动重启更省心。

注意两个 Windows 上的坑：防火墙要放行 8000 端口；服务账户要有 `corpus/` 和 `data/` 的读写权限。
