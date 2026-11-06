const streamEl = document.getElementById("stream");
const messagesEl = document.getElementById("messages");
const emptyState = document.getElementById("empty-state");
const form = document.getElementById("composer");
const input = document.getElementById("question");
const askButton = document.getElementById("ask");
const readyNotice = document.getElementById("ready-notice");
const rail = document.getElementById("rail");
const railBody = document.getElementById("rail-body");
const railCount = document.getElementById("rail-count");
const railToggle = document.getElementById("rail-toggle");
const railToggleCount = document.getElementById("rail-toggle-count");
const railBackdrop = document.getElementById("rail-backdrop");
const railHandle = document.getElementById("rail-handle");

const mobileQuery = window.matchMedia("(max-width: 900px)");
const state = {
  busy: false,
  ready: null,
  activeN: null,
  activeSection: null,
  lastFocus: null,
  controller: null,
};

function scrollBottom() {
  streamEl.scrollTo({ top: streamEl.scrollHeight });
}

function parseEvent(raw) {
  let name = "message";
  const dataLines = [];
  for (const line of raw.split("\n")) {
    if (line.startsWith("event:")) {
      name = line.slice(6).trim();
    } else if (line.startsWith("data:")) {
      dataLines.push(line.slice(5).trim());
    }
  }
  if (dataLines.length === 0) return null;
  return { name, data: JSON.parse(dataLines.join("\n")) };
}

function renderAnswer(text, validNumbers = null) {
  let html = escapeHtml(text);
  if (validNumbers && validNumbers.size === 0) {
    // citations 为空时正文里的 [n] 指向不存在的依据：留着只会让人去右栏找。
    html = html.replace(/\[\d{1,2}\]/g, "");
  }
  return html
    .replace(/\[(\d{1,2})\]/g, (match, n) => {
      // 拒答时模型仍可能在正文里引用编号，但 citations 是空的：
      // 没有依据可点，就按普通文字显示，别做成假入口。
      if (validNumbers && !validNumbers.has(Number(n))) return match;
      return `<button class="cite-ref" type="button" data-n="${n}" aria-label="查看依据 ${n}">${n}</button>`;
    })
    .replaceAll("\n", "<br>");
}

function detectCitationRefs(text) {
  const found = [];
  const regex = /\[(\d{1,2})\]/g;
  let match;
  while ((match = regex.exec(text)) !== null) {
    const n = Number(match[1]);
    if (!found.includes(n)) found.push(n);
  }
  return found;
}

/** 依据卡里高亮与问题最相关的那一句，找不到就整段不高亮。 */
function bestSentence(text, question) {
  const sentences = text
    .split(/(?<=[。！？；])/)
    .map((part) => part.trim())
    .filter((part) => part.length >= 6);
  if (sentences.length === 0) return null;
  const chars = new Set(Array.from(question));
  let best = null;
  let bestScore = 0;
  for (const sentence of sentences) {
    let score = 0;
    for (const char of sentence) {
      if (chars.has(char)) score += 1;
    }
    if (score > bestScore) {
      bestScore = score;
      best = sentence;
    }
  }
  return bestScore >= 4 ? best : null;
}

function excerptHtml(text, question) {
  // 卡片只显示四行：窗口要以命中的那句为中心，否则高亮落在截断之外，
  // 用户看到的永远是 chunk 开头，对不上正文里的引用。
  const sentence = bestSentence(text, question);
  if (!sentence) {
    const head = text.slice(0, 150).trimEnd();
    return `${escapeHtml(head)}${text.length > 150 ? "…" : ""}`;
  }
  const index = text.indexOf(sentence);
  if (index === -1) return escapeHtml(text.slice(0, 150));
  const start = Math.max(0, index - 60);
  const end = Math.min(text.length, index + sentence.length + 40);
  const before = escapeHtml(text.slice(start, index).replace(/^\s+/, ""));
  const after = escapeHtml(text.slice(index + sentence.length, end).trimEnd());
  return [
    start > 0 ? "…" : "",
    before,
    `<mark>${escapeHtml(sentence)}</mark>`,
    after,
    end < text.length ? "…" : "",
  ].join("");
}

function updateRailCount(count) {
  railCount.textContent = `${count} 条`;
  railToggleCount.textContent = String(count);
}

function clearRail(text) {
  const note = document.createElement("p");
  note.className = "rail-empty";
  note.textContent = text;
  railBody.replaceChildren(note);
  updateRailCount(0);
}

function citationHref(citation) {
  const page = citation.page_start ?? 1;
  return `/catalog#${encodeURIComponent(citation.doc_id)}@p.${page}`;
}

function cardContent(citation, question) {
  const no = document.createElement("span");
  no.className = "cite-no";
  no.textContent = `[${citation.n}]`;

  const title = document.createElement("span");
  title.className = "cite-title";
  title.textContent = `《${citation.title}》`;

  const meta = document.createElement("span");
  meta.className = "cite-meta";
  meta.textContent = [citation.section_path, `p.${citation.page_start ?? "—"}`]
    .filter(Boolean)
    .join(" · ");

  const date = document.createElement("span");
  date.className = "cite-date";
  date.textContent = citation.effective_date
    ? `${citation.effective_date} 生效`
    : "生效日期未标注";

  const excerpt = document.createElement("span");
  excerpt.className = "cite-excerpt";
  excerpt.innerHTML = excerptHtml(citation.text || "（原文片段不可用）", question);

  const open = document.createElement("span");
  open.className = "cite-open";
  open.textContent = "查看原文 →";

  return [no, title, meta, date, excerpt, open];
}

function citationCard(citation, question) {
  const card = document.createElement("a");
  card.className = "cite-card";
  card.id = `cite-${citation.n}`;
  card.dataset.n = String(citation.n);
  card.href = citationHref(citation);
  card.append(...cardContent(citation, question));
  return card;
}

function ensureSkeleton(n) {
  if (railBody.querySelector(`[data-n="${n}"]`)) return;
  const card = document.createElement("div");
  card.className = "cite-card is-skeleton";
  card.id = `cite-${n}`;
  card.dataset.n = String(n);
  card.setAttribute("aria-label", `依据 ${n} 正在落位`);
  card.innerHTML = `
    <span class="cite-no">[${n}]</span>
    <span class="skeleton-line is-title"></span>
    <span class="skeleton-line" style="width: 54%"></span>
    <span class="skeleton-line" style="width: 38%"></span>`;
  railBody.appendChild(card);
}

function setRail(citations, question) {
  if (!citations.length) {
    clearRail("这次回答没有引用依据。");
    return;
  }
  // 「检索中…」的占位在卡片落位后就不该继续躺在栏里。
  railBody.querySelectorAll(".rail-empty").forEach((note) => note.remove());
  for (const citation of citations) {
    const existing = railBody.querySelector(`.cite-card[data-n="${citation.n}"]`);
    if (existing) {
      // 骨架卡原地填内容：删掉重建会让整栏在答案结束时重播一次入场。
      existing.className = "cite-card";
      existing.removeAttribute("aria-label");
      existing.href = citationHref(citation);
      existing.replaceChildren(...cardContent(citation, question || ""));
      railBody.appendChild(existing);
    } else {
      railBody.appendChild(citationCard(citation, question || ""));
    }
  }
  // 评审去掉的引用，骨架卡不能留在栏里。
  const keep = new Set(citations.map((citation) => String(citation.n)));
  railBody.querySelectorAll(".cite-card").forEach((card) => {
    if (!keep.has(card.dataset.n)) card.remove();
  });
  updateRailCount(citations.length);
  if (state.activeN != null) highlight(state.activeN, { scroll: false });
}

function highlight(n, { scroll = true } = {}) {
  state.activeN = Number(n);
  const scope = state.activeSection || document;
  scope.querySelectorAll(".cite-ref").forEach((ref) => {
    ref.classList.toggle("is-active", ref.dataset.n === String(n));
  });
  railBody.querySelectorAll(".cite-card").forEach((card) => {
    const active = card.dataset.n === String(n);
    card.classList.toggle("is-active", active);
    if (active && scroll) {
      card.scrollIntoView({ block: "nearest", behavior: "smooth" });
    }
  });
}

function isMobile() {
  return mobileQuery.matches;
}

function openRail(trigger) {
  if (!isMobile()) return;
  state.lastFocus = trigger || document.activeElement;
  rail.classList.add("is-open");
  railBackdrop.hidden = false;
  railToggle.setAttribute("aria-expanded", "true");
}

function closeRail() {
  if (!rail.classList.contains("is-open")) return;
  rail.classList.remove("is-open");
  railBackdrop.hidden = true;
  railToggle.setAttribute("aria-expanded", "false");
  if (state.lastFocus && document.contains(state.lastFocus)) {
    state.lastFocus.focus({ preventScroll: true });
  }
}

function focusCitation(n) {
  const card = railBody.querySelector(`[data-n="${n}"]`);
  if (card && card.focus) card.focus({ preventScroll: true });
}

railBody.addEventListener("click", (event) => {
  const card = event.target.closest(".cite-card");
  if (!card) return;
  highlight(card.dataset.n, { scroll: false });
});

messagesEl.addEventListener("click", (event) => {
  const ref = event.target.closest(".cite-ref");
  if (!ref) return;
  const section = ref.closest(".message");
  state.activeSection = section;
  const citations = section ? section._citations : null;
  if (citations) {
    setRail(citations, section._question || "");
  }
  highlight(ref.dataset.n);
  if (isMobile()) {
    openRail(ref);
    focusCitation(ref.dataset.n);
  }
});

railBody.addEventListener("keydown", (event) => {
  if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
  const cards = Array.from(railBody.querySelectorAll("a.cite-card"));
  const index = cards.indexOf(document.activeElement);
  if (index === -1) return;
  event.preventDefault();
  const next = cards[index + (event.key === "ArrowDown" ? 1 : -1)];
  if (next) next.focus();
});

railToggle.addEventListener("click", () => openRail(railToggle));
railBackdrop.addEventListener("click", closeRail);
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") closeRail();
});

let dragStart = null;
railHandle.addEventListener("pointerdown", (event) => {
  dragStart = event.clientY;
  railHandle.setPointerCapture(event.pointerId);
});
railHandle.addEventListener("pointermove", (event) => {
  if (dragStart !== null && event.clientY - dragStart > 60) {
    dragStart = null;
    closeRail();
  }
});
railHandle.addEventListener("pointerup", () => {
  dragStart = null;
});

function resetSteps(steps) {
  steps.querySelectorAll(".step").forEach((step, index) => {
    step.classList.toggle("is-active", index === 0);
    step.classList.remove("is-done");
  });
}

function markStage(steps, stage) {
  const order = ["retrieving", "generating", "answering"];
  const index = Math.max(0, order.indexOf(stage));
  steps.querySelectorAll(".step").forEach((step, position) => {
    step.classList.toggle("is-done", position < index);
    step.classList.toggle("is-active", position === index);
  });
}

function addUserMessage(text) {
  const section = document.createElement("section");
  section.className = "message user";
  const bubble = document.createElement("div");
  bubble.className = "bubble";
  bubble.textContent = text;
  section.appendChild(bubble);
  messagesEl.appendChild(section);
  scrollBottom();
}

function setBusy(busy) {
  state.busy = busy;
  askButton.disabled = busy || state.ready === false;
  askButton.textContent = busy ? "回答中…" : "提问";
}

function addAssistantMessage() {
  const section = document.createElement("section");
  section.className = "message assistant";
  section.innerHTML = `
    <div class="steps" aria-live="polite">
      <span class="step is-active">检索资料</span>
      <span class="step">归纳</span>
      <span class="step">组织答案</span>
      <span class="steps-note" hidden>仍在检索，可继续等待或重试</span>
      <button class="cancel-btn" type="button">取消</button>
    </div>
    <div class="answer"></div>`;
  section.querySelector(".cancel-btn").addEventListener("click", () => {
    if (state.controller) state.controller.abort();
  });
  messagesEl.appendChild(section);
  scrollBottom();
  return section;
}

function finishAnswer(section, answerEl, payload, question, partial) {
  const text = payload.answer || partial;
  const citations = payload.citations || [];
  const validNumbers = new Set(citations.map((citation) => Number(citation.n)));
  answerEl.innerHTML = renderAnswer(text || "（无内容）", validNumbers);
  section.classList.toggle("abstained", Boolean(payload.abstained));
  if (payload.abstained) {
    const label = document.createElement("span");
    label.className = "abstain-label";
    label.textContent = "没有找到依据";
    answerEl.prepend(label);
  }
  section.querySelector(".steps").hidden = true;
  section._citations = citations;
  section._question = question;
  setRail(citations, question);
  scrollBottom();
  input.focus();
}

function showError(section, error, question) {
  const card = document.createElement("div");
  card.className = "error-card";
  const text = document.createElement("span");
  text.textContent = `回答失败：${error.message}`;
  const retry = document.createElement("button");
  retry.type = "button";
  retry.className = "btn btn-quiet";
  retry.textContent = "重试";
  retry.addEventListener("click", () => {
    card.remove();
    runQuestion(question, section);
  });
  card.append(text, retry);
  section.appendChild(card);
  scrollBottom();
}

async function runQuestion(question, section) {
  if (state.busy) return;
  state.busy = true;
  askButton.disabled = true;
  askButton.textContent = "回答中…";

  const controller = new AbortController();
  state.controller = controller;
  const answerEl = section.querySelector(".answer");
  const steps = section.querySelector(".steps");
  const note = steps.querySelector(".steps-note");
  const cancelBtn = steps.querySelector(".cancel-btn");

  section.classList.remove("abstained");
  section._citations = null;
  state.activeSection = section;
  state.activeN = null;
  answerEl.innerHTML = "";
  steps.hidden = false;
  note.hidden = true;
  cancelBtn.hidden = false;
  resetSteps(steps);
  clearRail("检索中，依据会随回答逐条落位。");

  let answer = "";
  let payload = null;
  const cited = new Set();
  const timeout = setTimeout(() => {
    note.hidden = false;
  }, 20000);

  try {
    const response = await fetch("/chat/stream", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question }),
      signal: controller.signal,
    });
    if (!response.ok || !response.body) {
      throw new Error(`HTTP ${response.status}`);
    }

    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });

      let boundary;
      while ((boundary = buffer.indexOf("\n\n")) !== -1) {
        const event = parseEvent(buffer.slice(0, boundary));
        buffer = buffer.slice(boundary + 2);
        if (!event) continue;

        if (event.name === "status") {
          markStage(steps, event.data.stage);
        } else if (event.name === "token") {
          steps.hidden = true;
          answer += event.data.text;
          answerEl.innerHTML = `${renderAnswer(answer)}<span class="caret"></span>`;
          for (const n of detectCitationRefs(answer)) {
            if (!cited.has(n)) {
              cited.add(n);
              ensureSkeleton(n);
              updateRailCount(cited.size);
            }
          }
          scrollBottom();
        } else if (event.name === "done") {
          payload = event.data;
        }
      }
    }

    if (!payload) throw new Error("连接中断");
    finishAnswer(section, answerEl, payload, question, answer);
  } catch (error) {
    steps.hidden = true;
    if (error.name === "AbortError") {
      answerEl.innerHTML = answer
        ? renderAnswer(answer, new Set())
        : '<p class="steps-note">已取消这次提问。</p>';
      clearRail("本次提问已取消，依据未生成。");
    } else {
      if (answer) answerEl.innerHTML = renderAnswer(answer, new Set());
      showError(section, error, question);
    }
  } finally {
    clearTimeout(timeout);
    state.controller = null;
    setBusy(false);
  }
}

form.addEventListener("submit", (event) => {
  event.preventDefault();
  if (state.busy || state.ready === false) return;
  const question = input.value.trim();
  if (!question) return;
  input.value = "";
  emptyState.hidden = true;
  addUserMessage(question);
  runQuestion(question, addAssistantMessage());
});

document.querySelectorAll(".suggestion").forEach((button) => {
  button.addEventListener("click", () => {
    input.value = button.textContent.trim();
    form.requestSubmit();
  });
});

syncViewportHeight();
window.addEventListener("resize", syncViewportHeight);
if (window.visualViewport) {
  window.visualViewport.addEventListener("resize", syncViewportHeight);
}

function renderLibrary(documents) {
  if (!documents.length) return;
  const library = document.getElementById("library");
  const summary = document.getElementById("library-summary");
  const list = document.getElementById("library-list");

  const counts = new Map();
  for (const doc of documents) {
    counts.set(doc.doc_type, (counts.get(doc.doc_type) || 0) + 1);
  }
  const types = Array.from(counts.entries())
    .sort((a, b) => b[1] - a[1])
    .slice(0, 4)
    .map(([type, count]) => `${type} ${count}`);
  summary.textContent = `${documents.length} 份文档 · ${types.join(" · ")}`;

  list.replaceChildren();
  for (const doc of documents.slice(0, 3)) {
    const item = document.createElement("li");
    const link = document.createElement("a");
    link.href = `/catalog#${encodeURIComponent(doc.doc_id)}`;
    const title = document.createElement("span");
    title.textContent = doc.title;
    const date = document.createElement("span");
    date.className = "doc-date";
    date.textContent = doc.effective_date
      ? `${doc.effective_date} 生效`
      : `${doc.page_count || "—"} 页`;
    link.append(title, date);
    item.appendChild(link);
    list.appendChild(item);
  }

  library.hidden = false;
}

fetch("/documents")
  .then((response) => (response.ok ? response.json() : []))
  .then(renderLibrary)
  .catch(() => {});

loadKbStatus(document.getElementById("kb-status")).then((ready) => {
  state.ready = ready;
  if (ready === false) {
    readyNotice.hidden = false;
    input.disabled = true;
    askButton.disabled = true;
  }
});
