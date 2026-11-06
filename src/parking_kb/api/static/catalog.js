const itemsEl = document.getElementById("doc-items");
const totalEl = document.getElementById("doc-total");
const readerEmpty = document.getElementById("reader-empty");
const article = document.getElementById("doc-article");
const titleEl = document.getElementById("doc-title");
const metaEl = document.getElementById("doc-meta");
const tagsEl = document.getElementById("doc-tags");
const chunkListEl = document.getElementById("chunk-list");
const readerEl = document.getElementById("doc-reader");
const backButton = document.getElementById("back");
const catalogEl = document.querySelector(".catalog");
const tocEl = document.getElementById("doc-toc");
const tocListEl = document.getElementById("toc-list");
const tocCountEl = document.getElementById("toc-count");
const narrowQuery = window.matchMedia("(max-width: 900px)");

const state = { documents: [], filter: "全部", activeId: null };

function statusClass(status) {
  if (status === "现行") return "tag is-current";
  if (status === "失效") return "tag is-expired";
  return "tag";
}

function docMetaLine(doc) {
  return [doc.doc_type, doc.doc_no, doc.effective_date && `${doc.effective_date} 生效`]
    .filter(Boolean)
    .join(" · ");
}

function renderList() {
  itemsEl.replaceChildren();
  const filtered =
    state.filter === "全部"
      ? state.documents
      : state.documents.filter((doc) => doc.status === state.filter);

  totalEl.textContent = `共 ${filtered.length} 份`;

  if (filtered.length === 0) {
    const empty = document.createElement("li");
    empty.className = "list-empty";
    empty.textContent =
      state.documents.length === 0 ? "知识库还没有文档。" : "这个状态下没有文档。";
    itemsEl.appendChild(empty);
    return;
  }

  for (const doc of filtered) {
    const item = document.createElement("li");
    const link = document.createElement("a");
    link.className = "doc-item" + (doc.doc_id === state.activeId ? " is-active" : "");
    link.href = `#${encodeURIComponent(doc.doc_id)}`;
    link.dataset.id = doc.doc_id;

    const title = document.createElement("span");
    title.className = "doc-item-title";
    title.textContent = doc.title;

    const meta = document.createElement("span");
    meta.className = "doc-item-meta";
    meta.textContent = docMetaLine(doc) || doc.doc_id;

    const tag = document.createElement("span");
    tag.className = statusClass(doc.status);
    tag.textContent = doc.status;

    link.append(title, meta, tag);
    item.appendChild(link);
    itemsEl.appendChild(item);
  }
}

function parseHash() {
  const raw = decodeURIComponent(location.hash.slice(1));
  if (!raw) return null;
  const [docId, pagePart] = raw.split("@p.");
  if (!docId) return null;
  const page = pagePart ? Number(pagePart) : null;
  return { docId, page: Number.isFinite(page) ? page : null };
}

function normalizeSpace(text) {
  return text.replace(/\s+/g, " ").trim();
}

/** 分块之间有固定重叠，阅读视图得接上，否则同一段原文会出现两次。 */
function overlapLength(previous, current) {
  if (!previous) return 0;
  const a = normalizeSpace(previous);
  const b = normalizeSpace(current);
  const limit = Math.min(a.length, b.length, 600);
  for (let n = limit; n >= 24; n -= 1) {
    if (a.slice(-n) === b.slice(0, n)) return n;
  }
  return 0;
}

function trimLeading(text, chars) {
  // 重叠长度是在「空白折叠成一个空格」后的文本上量的：一段连续空白算一个字符。
  let seen = 0;
  let index = 0;
  let inSpace = false;
  while (index < text.length && seen < chars) {
    if (/\s/.test(text[index])) {
      if (!inSpace) {
        seen += 1;
        inSpace = true;
      }
    } else {
      seen += 1;
      inSpace = false;
    }
    index += 1;
  }
  return text.slice(index).replace(/^\s+/, "");
}

/** 长文档在手机上只能一路滚，列一份能点着跳的章节表。 */
function renderToc(sections) {
  tocListEl.replaceChildren();
  // 只有「正文」一节时，目录没有可跳的东西。
  tocEl.hidden = sections.length < 2;
  if (tocEl.hidden) return;

  tocCountEl.textContent = `· ${sections.length} 节`;
  for (const { title, heading } of sections) {
    const item = document.createElement("li");
    const link = document.createElement("button");
    link.type = "button";
    link.className = "toc-link";
    link.textContent = title;
    link.addEventListener("click", () => {
      // 先收再滚：手机上目录压在正文上方，收起会让页面整体上移；反过来的话
      // 滚动目标按展开时的位置算，动画结束时章节标题已经在视口上方。
      if (narrowQuery.matches) tocEl.open = false;
      heading.scrollIntoView({ block: "start", behavior: "smooth" });
    });
    item.appendChild(link);
    tocListEl.appendChild(item);
  }
  tocEl.open = !narrowQuery.matches;
}

function renderArticle(detail, page) {
  const doc = detail.document;
  const chunks = detail.chunks || [];

  titleEl.textContent = doc.title;
  metaEl.textContent = [
    doc.doc_type,
    doc.doc_no,
    doc.issuer,
    doc.effective_date && `生效日期 ${doc.effective_date}`,
    doc.version && `版本 ${doc.version}`,
    doc.page_count ? `共 ${doc.page_count} 页` : null,
  ]
    .filter(Boolean)
    .join(" · ");

  tagsEl.replaceChildren();
  const statusTag = document.createElement("span");
  statusTag.className = statusClass(doc.status);
  statusTag.textContent = doc.status;
  tagsEl.appendChild(statusTag);
  if (doc.doc_type) {
    const typeTag = document.createElement("span");
    typeTag.className = "tag";
    typeTag.textContent = doc.doc_type;
    tagsEl.appendChild(typeTag);
  }

  chunkListEl.replaceChildren();
  const rendered = [];
  const sections = [];
  let currentSection = null;
  let currentHeading = null;
  let lastPage = null;
  let previousText = "";

  if (chunks.length === 0) {
    const empty = document.createElement("p");
    empty.className = "reader-empty";
    empty.textContent = "这份文档没有可展示的正文片段。";
    chunkListEl.appendChild(empty);
  }

  for (const chunk of chunks) {
    const section = chunk.section_path || "正文";
    if (section !== currentSection) {
      currentSection = section;
      const heading = document.createElement("h2");
      heading.className = "section-title";
      heading.textContent = section;
      chunkListEl.appendChild(heading);
      currentHeading = heading;
      sections.push({ title: section, heading });
      lastPage = null;
    }

    const block = document.createElement("div");
    block.className = "chunk";
    block.dataset.page = chunk.page_start ?? "";

    const pageLabel = document.createElement("span");
    pageLabel.className = "chunk-page";
    const pageNumber = chunk.page_start;
    if (pageNumber != null && pageNumber !== lastPage) {
      pageLabel.textContent = `p.${pageNumber}`;
      lastPage = pageNumber;
    }
    pageLabel.setAttribute("aria-hidden", "true");

    const rawText = chunk.text || "";
    const overlap = overlapLength(previousText, rawText);
    const text = document.createElement("p");
    text.textContent = (overlap > 0 && trimLeading(rawText, overlap)) || rawText;
    previousText = rawText;

    block.append(pageLabel, text);
    chunkListEl.appendChild(block);
    rendered.push({ chunk, block, heading: currentHeading });
  }

  renderToc(sections);

  article.hidden = false;
  readerEmpty.hidden = true;
  document.title = `${doc.title} · 文档目录`;

  if (page != null && rendered.length > 0) {
    const target =
      rendered.find(({ chunk }) => chunk.page_start === page) ||
      rendered.find(({ chunk }) => (chunk.page_start ?? 0) >= page) ||
      rendered[rendered.length - 1];
    target.block.classList.add("is-target");
    // 落到章节标题而不是片段顶点：从半句开始读，读者会先愣一下。
    // instant：别让 CSS 的 scroll-behavior: smooth 把深链变成一段慢慢滑的动画。
    (target.heading || target.block).scrollIntoView({
      block: "start",
      behavior: "instant",
    });
    setTimeout(() => target.block.classList.add("is-faded"), 2200);
  } else {
    readerEl.scrollTo({ top: 0 });
  }
}

async function openDocument(docId, page) {
  try {
    const response = await fetch(`/documents/${encodeURIComponent(docId)}`);
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const detail = await response.json();
    state.activeId = docId;
    renderList();
    // 窄屏上列表和正文不能上下叠着占屏幕：打开文档就换成整屏正文，返回键再换回来。
    catalogEl.classList.add("is-reading");
    renderArticle(detail, page);
  } catch (error) {
    catalogEl.classList.remove("is-reading");
    article.hidden = true;
    readerEmpty.hidden = false;
    readerEmpty.textContent = `没有找到这份文档（${error.message}）。`;
    document.title = "文档目录 · 智慧停车企业知识库";
  }
}

function openFromHash() {
  const target = parseHash();
  if (!target) {
    state.activeId = null;
    renderList();
    return;
  }
  openDocument(target.docId, target.page);
}

itemsEl.addEventListener("click", (event) => {
  const link = event.target.closest(".doc-item");
  if (!link) return;
  state.activeId = link.dataset.id;
  itemsEl.querySelectorAll(".doc-item").forEach((item) => {
    item.classList.toggle("is-active", item === link);
  });
});

backButton.addEventListener("click", () => {
  history.replaceState(null, "", "/catalog");
  state.activeId = null;
  catalogEl.classList.remove("is-reading");
  window.scrollTo(0, 0);
  article.hidden = true;
  readerEmpty.hidden = false;
  readerEmpty.textContent =
    "从左侧选择一份文档，按章节与页码阅读原文。问答里的「查看原文」也会直接落到对应页。";
  document.title = "文档目录 · 智慧停车企业知识库";
  renderList();
  readerEl.scrollTo({ top: 0 });
  itemsEl.querySelector(".doc-item")?.focus();
});

document.querySelectorAll(".filter").forEach((button) => {
  button.addEventListener("click", () => {
    state.filter = button.dataset.status;
    document.querySelectorAll(".filter").forEach((other) => {
      other.setAttribute("aria-pressed", String(other === button));
    });
    renderList();
  });
});

window.addEventListener("hashchange", openFromHash);

async function loadDocuments() {
  try {
    const response = await fetch("/documents");
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    state.documents = await response.json();
  } catch (error) {
    totalEl.textContent = "加载失败";
    const empty = document.createElement("li");
    empty.className = "list-empty";
    empty.textContent = `文档列表加载失败：${error.message}`;
    itemsEl.replaceChildren(empty);
    return;
  }
  renderList();
  openFromHash();
}

loadKbStatus(document.getElementById("kb-status"));
loadDocuments();
