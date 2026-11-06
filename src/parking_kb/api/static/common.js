function escapeHtml(text) {
  return String(text)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

/**
 * 顶栏状态：优先读 /admin/status；接口不可用时退回文档列表。
 * 返回 true（就绪）/ false（明确未就绪）/ null（状态未知，不拦着提问）。
 */
async function loadKbStatus(element) {
  const label = element.querySelector(".kb-status-text");
  const apply = (ready, text) => {
    element.classList.toggle("is-ready", ready === true);
    element.classList.toggle("is-down", ready === false);
    element.setAttribute("aria-label", text);
    label.textContent = text;
  };

  try {
    const response = await fetch("/admin/status");
    if (response.ok) {
      const status = await response.json();
      apply(
        status.ready,
        status.ready
          ? `已收录 ${status.documents} 份 · 索引就绪`
          : "知识库尚未就绪"
      );
      return status.ready;
    }
  } catch (error) {
    // 管理接口不在就退回公开接口，下面继续判断。
  }

  try {
    const response = await fetch("/documents");
    const documents = await response.json();
    const ready = documents.length > 0;
    apply(ready, ready ? `已收录 ${documents.length} 份 · 索引就绪` : "知识库尚未就绪");
    return ready;
  } catch (error) {
    apply(null, "知识库状态未知");
    return null;
  }
}

/** 软键盘弹出时把布局高度跟到可视区，避免输入条被挡住。 */
function syncViewportHeight() {
  const height = window.visualViewport
    ? window.visualViewport.height
    : window.innerHeight;
  document.documentElement.style.setProperty("--viewport-height", `${height}px`);
}
