const statDocuments = document.getElementById("stat-documents");
const statChunks = document.getElementById("stat-chunks");
const statCorpus = document.getElementById("stat-corpus");
const statSnapshot = document.getElementById("stat-snapshot");
const statusBadge = document.getElementById("status-badge");
const statusDetail = document.getElementById("status-detail");
const refreshButton = document.getElementById("refresh");
const dropzone = document.getElementById("dropzone");
const fileInput = document.getElementById("file");
const uploadLog = document.getElementById("upload-log");
const reindexButton = document.getElementById("reindex");
const reindexResult = document.getElementById("reindex-result");
const docRows = document.getElementById("doc-rows");
const docsResult = document.getElementById("docs-result");

// 服务端要求写操作带这个头，否则判为跨站伪造。读接口不需要。
const WRITE_HEADERS = { "X-Admin-Request": "1" };

// 会话过期、或口令被改之后，任何管理接口都会回 401。直接退回登录页：
// 否则用户看到的只是一句「HTTP 401」，不知道下一步该干什么。
function redirectIfUnauthorized(response) {
  if (response.status === 401) {
    window.location.replace("/admin/login");
    return true;
  }
  return false;
}

function formatBytes(bytes) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

function formatSnapshot(value) {
  if (!value) return "—";
  // 日期和时间分两行：窄卡片里自动换行会从日期中间断开。
  return value.replace("T", "\n");
}

async function refreshStatus() {
  try {
    const response = await fetch("/admin/status");
    if (redirectIfUnauthorized(response)) return;
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const status = await response.json();
    statDocuments.textContent = status.documents;
    statChunks.textContent = status.chunks;
    statCorpus.textContent = status.corpus_files;
    statSnapshot.textContent = formatSnapshot(status.snapshot_at);
    statusBadge.textContent = status.reindexing
      ? "重建中"
      : status.ready
        ? "就绪"
        : "未就绪";
    statusBadge.className = `status-badge ${status.ready ? "is-ready" : "is-down"}`;
    statusDetail.textContent = status.ready
      ? `当前索引包含 ${status.documents} 份文档、${status.chunks} 个片段。`
      : "索引里还没有内容：先导入文档，再重建索引。";
  } catch (error) {
    statusBadge.textContent = "读取失败";
    statusBadge.className = "status-badge is-down";
    statusDetail.textContent = `无法读取索引状态：${error.message}`;
  }
}

function cell(text, className) {
  const element = document.createElement("td");
  element.textContent = text;
  if (className) element.className = className;
  return element;
}

function documentRow(doc) {
  const row = document.createElement("tr");
  const name = doc.filename || "（未重建，文件名未知）";
  row.append(
    cell(name, doc.exists ? "cell-name" : "cell-name is-missing"),
    cell(doc.title),
    cell(doc.status, doc.status === "失效" ? "cell-status is-expired" : "cell-status"),
    cell(doc.effective_date || "—", "cell-date"),
    cell(`${doc.page_count || "—"} / ${doc.chunks}`, "cell-count")
  );

  const actions = document.createElement("td");
  actions.className = "cell-actions";
  const button = document.createElement("button");
  button.type = "button";
  button.className = "btn btn-quiet btn-danger";
  button.textContent = "删除";
  if (!doc.filename) {
    // 没有文件名就没法定位语料文件：先重建索引把它补上。
    button.disabled = true;
    button.title = "先重建索引，补上文件名后再删";
  } else {
    button.addEventListener("click", () => deleteDocument(doc, button));
  }
  actions.appendChild(button);
  row.appendChild(actions);
  return row;
}

function renderDocuments(documents) {
  docRows.replaceChildren();
  if (!documents.length) {
    const row = document.createElement("tr");
    const empty = cell("语料目录里还没有文档。", "cell-empty");
    empty.colSpan = 6;
    row.appendChild(empty);
    docRows.appendChild(row);
    return;
  }
  for (const doc of documents) {
    docRows.appendChild(documentRow(doc));
  }
}

async function refreshDocuments() {
  try {
    const response = await fetch("/admin/documents");
    if (redirectIfUnauthorized(response)) return;
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const data = await response.json();
    renderDocuments(data.documents);
  } catch (error) {
    docsResult.classList.add("is-error");
    docsResult.textContent = `文档列表读取失败：${error.message}`;
  }
}

async function deleteDocument(doc, button) {
  const detail = [
    `《${doc.title}》`,
    `文号：${doc.doc_no || "未标注"}`,
    `片段：${doc.chunks} 条`,
    "",
    "删除后问答不会再引用这份文档，且无法从界面恢复。确定删除？",
  ].join("\n");
  if (!window.confirm(detail)) return;

  button.disabled = true;
  button.textContent = "删除中…";
  docsResult.classList.remove("is-error");
  try {
    const response = await fetch(
      `/admin/documents/${encodeURIComponent(doc.filename)}`,
      { method: "DELETE", headers: WRITE_HEADERS }
    );
    if (redirectIfUnauthorized(response)) return;
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(data.detail || `HTTP ${response.status}`);
    docsResult.textContent = `已删除 ${doc.filename}，移除 ${data.chunks} 个片段。`;
    await refreshDocuments();
    await refreshStatus();
  } catch (error) {
    docsResult.classList.add("is-error");
    docsResult.textContent = `删除失败：${error.message}`;
    button.disabled = false;
    button.textContent = "删除";
  }
}

function addLogEntry(name) {
  const item = document.createElement("li");
  const label = document.createElement("span");
  label.className = "name";
  label.textContent = name;
  const state = document.createElement("span");
  state.className = "state";
  state.textContent = "正在上传…";
  item.append(label, state);
  uploadLog.prepend(item);
  return { item, state };
}

async function uploadOne(file) {
  const entry = addLogEntry(file.name);
  try {
    const response = await fetch(
      `/admin/documents/${encodeURIComponent(file.name)}`,
      {
        method: "PUT",
        headers: {
          "Content-Type": file.type || "application/octet-stream",
          ...WRITE_HEADERS,
        },
        body: file,
      }
    );
    if (redirectIfUnauthorized(response)) return;
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      throw new Error(data.detail || `HTTP ${response.status}`);
    }
    entry.state.textContent = `已保存（${formatBytes(data.bytes)}），重建索引后生效`;
  } catch (error) {
    entry.item.classList.add("is-error");
    entry.state.textContent = error.message;
  }
}

async function uploadFiles(files) {
  if (!files || files.length === 0) return;
  for (const file of files) {
    await uploadOne(file);
  }
  await refreshStatus();
}

fileInput.addEventListener("change", () => {
  uploadFiles(fileInput.files);
  fileInput.value = "";
});

["dragenter", "dragover"].forEach((name) => {
  dropzone.addEventListener(name, (event) => {
    event.preventDefault();
    dropzone.classList.add("is-dragging");
  });
});

["dragleave", "drop"].forEach((name) => {
  dropzone.addEventListener(name, (event) => {
    event.preventDefault();
    dropzone.classList.remove("is-dragging");
  });
});

dropzone.addEventListener("drop", (event) => {
  uploadFiles(event.dataTransfer.files);
});

refreshButton.addEventListener("click", refreshStatus);

reindexButton.addEventListener("click", async () => {
  reindexButton.disabled = true;
  reindexButton.textContent = "重建中…";
  reindexResult.classList.remove("is-error");
  reindexResult.textContent = "正在重新解析语料并重建索引，这一步可能需要几分钟。";

  try {
    const response = await fetch("/admin/reindex", {
      method: "POST",
      headers: WRITE_HEADERS,
    });
    if (redirectIfUnauthorized(response)) return;
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      throw new Error(data.detail || `HTTP ${response.status}`);
    }
    const failures = data.failures && data.failures.length
      ? `；${data.failures.length} 个文件失败：${data.failures.join("；")}`
      : "";
    reindexResult.textContent =
      `重建完成：${data.documents} 份文档、${data.chunks} 个片段，` +
      `用时 ${(data.duration_ms / 1000).toFixed(1)} 秒${failures}。`;
  } catch (error) {
    reindexResult.classList.add("is-error");
    reindexResult.textContent = `重建失败：${error.message}`;
  } finally {
    reindexButton.disabled = false;
    reindexButton.textContent = "重建索引";
    refreshStatus();
  }
});

document.getElementById("logout").addEventListener("click", async () => {
  try {
    await fetch("/admin/logout", { method: "POST", headers: WRITE_HEADERS });
  } finally {
    window.location.replace("/admin/login");
  }
});

loadKbStatus(document.getElementById("kb-status"));
refreshStatus();
refreshDocuments();
