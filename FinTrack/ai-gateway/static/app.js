/* ============================================================================
   FinTrack — App JavaScript
   ============================================================================
   Vanilla JS. No build step. No framework. Organized in logical modules.

   Sections:
     1. CONFIG        — constants (user_id, API base, etc.)
     2. API           — thin wrapper over fetch() with error handling
     3. TOAST         — notification system (replaces alert())
     4. LOADING       — helpers to toggle button loading state
     5. ROUTER        — hash-based routing (#/chat, #/transactions, #/profile)
     6. CHAT PAGE     — chat UI behavior (send, history, reset)
     7. BOOT          — wire everything together on page load
   ============================================================================ */


/* ─── 1. CONFIG ──────────────────────────────────────────────────────────── */

const USER_ID  = "abhishek";
const API_BASE = "";  // same origin — gateway serves this HTML


/* ─── 2. API ─────────────────────────────────────────────────────────────── */
/* Thin wrapper over fetch that:
     - prefixes API_BASE automatically
     - throws on non-2xx (with server error detail if available)
     - parses JSON
   This way every page just does `await api.get('/foo')` and shares one
   consistent error-handling style. */

const api = {
  async request(method, path, body) {
    const opts = { method, headers: {} };
    if (body !== undefined) {
      opts.headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(body);
    }
    const res = await fetch(API_BASE + path, opts);
    if (!res.ok) {
      let detail = `HTTP ${res.status}`;
      try { const j = await res.json(); detail = j.detail || detail; } catch {}
      const err = new Error(detail);
      err.status = res.status;
      throw err;
    }
    if (res.status === 204) return null;
    const ct = res.headers.get("content-type") || "";
    return ct.includes("application/json") ? res.json() : res.text();
  },
  get:    (path)       => api.request("GET",    path),
  post:   (path, body) => api.request("POST",   path, body),
  patch:  (path, body) => api.request("PATCH",  path, body),
  del:    (path)       => api.request("DELETE", path),
};


/* ─── 3. TOAST ───────────────────────────────────────────────────────────── */
/* Usage: toast.success("Logged ₹300"), toast.error("Something broke")
   Auto-dismisses after `duration` ms. Stacks in bottom-right. */

const toast = (function () {
  let container = null;
  function ensureContainer() {
    if (container) return container;
    container = document.createElement("div");
    container.className = "toast-container";
    document.body.appendChild(container);
    return container;
  }
  function show(message, type = "info", duration = 3200) {
    const el = document.createElement("div");
    el.className = `toast ${type}`;
    el.textContent = message;
    ensureContainer().appendChild(el);
    setTimeout(() => {
      el.classList.add("is-leaving");
      setTimeout(() => el.remove(), 240);
    }, duration);
  }
  return {
    success: (m) => show(m, "success"),
    error:   (m) => show(m, "error", 5000),
    info:    (m) => show(m, "info"),
  };
})();


/* ─── 4. LOADING HELPER ──────────────────────────────────────────────────── */
/* Any .btn element can be toggled into/out of its loading state.
   Pattern: `const stop = loading(btn); try { ...await... } finally { stop(); }` */

function loading(btnEl) {
  btnEl.classList.add("is-loading");
  btnEl.disabled = true;
  return function stop() {
    btnEl.classList.remove("is-loading");
    btnEl.disabled = false;
  };
}


/* ─── 5. ROUTER ──────────────────────────────────────────────────────────── */
/* Hash-based router. Routes map hash → data-route container.
   The matching nav <a> gets .is-active, so the underline moves automatically. */

const ROUTES = {
  "":                "chat",   // default
  "#/":              "chat",
  "#/chat":          "chat",
  "#/transactions":  "transactions",
  "#/insights":      "insights",
  // Back-compat: bookmarks / muscle memory to the old route still work.
  "#/profile":       "insights",
};

function renderRoute() {
  const hash  = window.location.hash;
  const route = ROUTES[hash] || "chat";

  document.querySelectorAll("[data-route]").forEach((el) => {
    el.hidden = el.dataset.route !== route;
  });
  document.querySelectorAll(".app-nav a").forEach((a) => {
    a.classList.toggle("is-active", a.dataset.routeTo === route);
  });
  // Fire event so pages can refresh when activated
  window.dispatchEvent(new CustomEvent("route:changed", { detail: { route } }));
}

window.addEventListener("hashchange", renderRoute);


/* ─── 6. CHAT PAGE ───────────────────────────────────────────────────────── */
/* All chat-specific behavior lives in this IIFE so it doesn't leak globals. */

const chat = (function () {
  const $chat  = () => document.getElementById("chat-main");
  const $empty = () => document.getElementById("chat-empty");
  const $input = () => document.getElementById("chat-input");
  const $send  = () => document.getElementById("chat-send");

  function escapeHtml(s) {
    return String(s ?? "")
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  }

  /* ─── Lightweight Markdown renderer (safe, no deps) ───────────────────
     The LLM returns markdown-ish replies like "you've used **72%** of your
     ₹5000 food budget. - try to..." — we need to render this properly
     instead of showing literal asterisks. Steps:
       1. Escape HTML first → anything the model emits is XSS-safe.
       2. Convert fenced code ```...``` first (preserves content as-is).
       3. Convert inline markdown (bold / italic / code / links).
       4. Convert block-level markdown (headers, lists, paragraphs).
     Intentionally minimal — just the subset LLMs actually produce. */
  function renderMarkdown(src) {
    if (!src) return "";

    // --- 1. Escape all HTML first ---
    let s = escapeHtml(src);

    // --- 2. Fenced code blocks (```...```) — pull them out with placeholders
    //        so inline rules don't mangle their contents. ---
    const codeBlocks = [];
    s = s.replace(/```([\s\S]*?)```/g, (_, body) => {
      const idx = codeBlocks.length;
      codeBlocks.push(`<pre class="md-code"><code>${body.trim()}</code></pre>`);
      return `\u0000CODE${idx}\u0000`;
    });

    // --- 3. Block-level: split into paragraphs on blank lines. Within each,
    //        detect lists / headers / plain paragraphs. ---
    const blocks = s.split(/\n{2,}/).map((block) => {
      const lines = block.split("\n");

      // Headers (### foo, ## foo, # foo) — only if the whole block is one line
      if (lines.length === 1) {
        const h = lines[0].match(/^(#{1,4})\s+(.+)$/);
        if (h) {
          const lvl = Math.min(h[1].length + 1, 6);  // # → h2, ## → h3, ...
          return `<h${lvl} class="md-h">${renderInline(h[2])}</h${lvl}>`;
        }
      }

      // Unordered list: every line starts with "- " or "* "
      if (lines.every((l) => /^\s*[-*]\s+/.test(l))) {
        const items = lines.map(
          (l) => `<li>${renderInline(l.replace(/^\s*[-*]\s+/, ""))}</li>`
        ).join("");
        return `<ul class="md-ul">${items}</ul>`;
      }

      // Ordered list: every line starts with "N. "
      if (lines.every((l) => /^\s*\d+\.\s+/.test(l))) {
        const items = lines.map(
          (l) => `<li>${renderInline(l.replace(/^\s*\d+\.\s+/, ""))}</li>`
        ).join("");
        return `<ol class="md-ol">${items}</ol>`;
      }

      // Plain paragraph — preserve single \n as <br> inside.
      return `<p class="md-p">${lines.map(renderInline).join("<br>")}</p>`;
    });

    let out = blocks.join("");

    // --- 4. Restore fenced code blocks ---
    out = out.replace(/\u0000CODE(\d+)\u0000/g, (_, i) => codeBlocks[Number(i)]);

    return out;
  }

  // Inline markdown rules (bold, italic, inline-code, links). Order matters:
  // bold ** before italic * so "**x**" doesn't become "<em>*x*</em>".
  function renderInline(line) {
    return line
      // inline code first (so its contents aren't bolded/italicised)
      .replace(/`([^`]+?)`/g, '<code class="md-ic">$1</code>')
      // bold **x**  (not `**` alone)
      .replace(/\*\*([^*\n]+?)\*\*/g, "<strong>$1</strong>")
      // italic *x*  — require non-space right after * to avoid matching "a * b"
      .replace(/(^|[^*])\*(?!\s)([^*\n]+?)\*(?!\*)/g, "$1<em>$2</em>")
      // markdown link [text](url) — url already HTML-escaped by step 1
      .replace(/\[([^\]]+)\]\(([^)\s]+)\)/g,
        '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>');
  }

  function hideEmpty() { const e = $empty(); if (e) e.hidden = true; }

  function addMessage(role, text, toolsUsed) {
    hideEmpty();
    const wrap = document.createElement("div");
    wrap.className = "msg " + role;

    const bubble = document.createElement("div");
    bubble.className = "bubble";

    // User messages = plain text (never render their asterisks as markdown —
    // they typed literally what they typed). AI/error = markdown-rendered.
    if (role === "user") {
      bubble.innerHTML = escapeHtml(text).replace(/\n/g, "<br>");
    } else {
      bubble.innerHTML = renderMarkdown(text);
    }

    if (toolsUsed && toolsUsed.length) {
      const tags = document.createElement("div");
      tags.className = "tool-tags";
      toolsUsed.forEach((t) => {
        const tag = document.createElement("span");
        tag.className = "tool-tag";
        tag.textContent = "🔧 " + t;
        tags.appendChild(tag);
      });
      bubble.appendChild(tags);
    }
    wrap.appendChild(bubble);
    $chat().appendChild(wrap);
    $chat().scrollTop = $chat().scrollHeight;
    return wrap;
  }

  function addThinking() {
    hideEmpty();
    const wrap = document.createElement("div");
    wrap.className = "msg ai";
    wrap.innerHTML = `<div class="bubble"><div class="thinking">thinking <span class="dots"><span></span><span></span><span></span></span></div></div>`;
    $chat().appendChild(wrap);
    $chat().scrollTop = $chat().scrollHeight;
    return wrap;
  }

  async function send() {
    const text = $input().value.trim();
    if (!text) return;

    addMessage("user", text);
    $input().value = "";
    $input().style.height = "auto";
    const stop = loading($send());
    const thinkingEl = addThinking();

    try {
      const data = await api.post("/chat", {
        user_id: USER_ID,
        message: text,
        history: [],
      });
      thinkingEl.remove();
      addMessage("ai", data.reply, data.tools_used);

      // If the LLM touched financial data, refresh the summary badge.
      // We check tools_used to avoid wasted calls on pure Q&A requests
      // (like "how am I doing" that only reads data).
      const WRITE_TOOLS = new Set([
        "log_expense", "log_income", "delete_transaction",
        "set_budget",  "update_budget", "delete_budget",
        "add_holding", "log_sip",
        "create_goal", "add_goal_contribution", "update_goal", "complete_goal",
      ]);
      if (data.tools_used && data.tools_used.some((t) => WRITE_TOOLS.has(t))) {
        summary.refresh();   // fire-and-forget; errors logged to console
        today.refresh();     // sidebar also reflects fresh data
      }
    } catch (err) {
      thinkingEl.remove();
      const errEl = addMessage("ai", "⚠️ " + err.message);
      errEl.classList.remove("ai");
      errEl.classList.add("error");
      toast.error(err.message);
    } finally {
      stop();
      $input().focus();
    }
  }

  async function resetConversation() {
    if (!confirm("Clear your entire conversation history?\n\n(Transactions and budgets stay — only chat memory is wiped.)")) return;
    try {
      await api.del("/conversations/" + USER_ID);
      $chat().innerHTML = "";
      const emptyNode = document.getElementById("chat-empty");
      if (emptyNode) {
        $chat().appendChild(emptyNode);
        emptyNode.hidden = false;
      }
      toast.success("Chat history cleared");
    } catch (err) {
      toast.error("Reset failed: " + err.message);
    }
  }

  async function loadHistory() {
    try {
      const data = await api.get("/conversations/" + USER_ID);
      if (!data.messages || data.messages.length === 0) return;

      let pendingTools = [];
      for (const m of data.messages) {
        if (m.role === "user" && m.content) {
          addMessage("user", m.content);
          pendingTools = [];
        } else if (m.role === "assistant" && m.tool_calls && m.tool_calls.length) {
          for (const tc of m.tool_calls) {
            if (tc.function && tc.function.name) pendingTools.push(tc.function.name);
          }
        } else if (m.role === "assistant" && m.content) {
          addMessage("ai", m.content, pendingTools);
          pendingTools = [];
        }
      }
    } catch (e) {
      console.warn("Could not load history:", e);
    }
  }

  function bindEvents() {
    $input().addEventListener("input", () => {
      $input().style.height = "auto";
      $input().style.height = Math.min($input().scrollHeight, 160) + "px";
    });
    $input().addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); }
    });
    $send().addEventListener("click", send);
    const resetBtn = document.getElementById("chat-reset");
    if (resetBtn) resetBtn.addEventListener("click", resetConversation);
    document.querySelectorAll(".empty-state .hint").forEach((el) => {
      el.addEventListener("click", () => {
        $input().value = el.dataset.prefill;
        $input().focus();
        $input().dispatchEvent(new Event("input"));
      });
    });
  }

  return { bindEvents, loadHistory };
})();

/* ─── 6b. SUMMARY MODULE (header month-badge) ───────────────────────────── */
/* Fetches /summary/{user_id} and populates the compact pill in the header.
   Exposes:
     summary.refresh()  — fetches latest + updates DOM, with a brief pulse
   Any part of the app that mutates finance data (chat response, future
   PATCH/DELETE from Transactions page) should call summary.refresh(). */

const summary = (function () {
  const MONTH_NAMES = ["Jan","Feb","Mar","Apr","May","Jun",
                       "Jul","Aug","Sep","Oct","Nov","Dec"];

  function fmtMoney(n) {
    // Indian number formatting (1,00,000 style). Falls back gracefully.
    try { return new Intl.NumberFormat("en-IN").format(Math.round(n)); }
    catch { return String(Math.round(n)); }
  }

  async function refresh() {
    const badge = document.getElementById("month-badge");
    if (!badge) return;
    try {
      const s = await api.get("/summary/" + USER_ID);
      // s = {month: "2026-12", income, expense, saved, savings_rate, by_category}
      const [year, m] = s.month.split("-");
      document.getElementById("mb-label").textContent =
        `${MONTH_NAMES[parseInt(m, 10) - 1]} ${year}`;   // "Dec 2026"
      document.getElementById("mb-in").textContent   = fmtMoney(s.income);
      document.getElementById("mb-out").textContent  = fmtMoney(s.expense);

      // Saved can be negative — flip the colour via data attribute
      const savedEl = document.getElementById("mb-saved");
      const savedWrap = document.getElementById("mb-saved-wrap");
      savedEl.textContent = fmtMoney(Math.abs(s.saved));
      savedWrap.dataset.sign = s.saved < 0 ? "negative" : "positive";
      // Add a minus sign for negative values (abs was used above for cleanness)
      if (s.saved < 0) {
        savedEl.textContent = "-" + savedEl.textContent;
      }

      badge.hidden = false;
      badge.classList.add("is-refreshing");
      setTimeout(() => badge.classList.remove("is-refreshing"), 420);
    } catch (err) {
      console.warn("summary.refresh failed:", err);
      // Don't hide the badge on failure — leave the last-known values
    }
  }

  return { refresh };
})();

/* ─── 6c. TODAY SIDEBAR ─────────────────────────────────────────────────── */
/* Fetches today's transactions and renders them in the right sidebar.
   Row click → prefills chat input with a delete command.
   Toggle button → collapses to a slim strip. */

const today = (function () {
  const $sidebar = () => document.getElementById("chat-sidebar");
  const $body    = () => document.getElementById("sidebar-body");
  const $empty   = () => document.getElementById("sidebar-empty");

  function todayStr() {
    // Return "YYYY-MM-DD" for the user's local day (not UTC)
    const d = new Date();
    const yr = d.getFullYear();
    const mo = String(d.getMonth() + 1).padStart(2, "0");
    const dy = String(d.getDate()).padStart(2, "0");
    return `${yr}-${mo}-${dy}`;
  }

  function fmtTime(isoStr) {
    try {
      const d = new Date(isoStr);
      const hh = String(d.getHours()).padStart(2, "0");
      const mm = String(d.getMinutes()).padStart(2, "0");
      return `${hh}:${mm}`;
    } catch { return ""; }
  }

  function fmtMoney(n) {
    try { return new Intl.NumberFormat("en-IN").format(Math.round(n)); }
    catch { return String(Math.round(n)); }
  }

  function renderRow(tx) {
    const row = document.createElement("div");
    row.className = "sidebar-row";
    row.dataset.txId = tx.id;

    const top = document.createElement("div");
    top.className = "sidebar-row-top";
    const amount = document.createElement("span");
    amount.className = `sidebar-row-amount ${tx.type === "income" ? "income" : "expense"}`;
    amount.textContent = `${tx.type === "income" ? "+" : ""}₹${fmtMoney(tx.amount)}`;
    const time = document.createElement("span");
    time.className = "sidebar-row-time";
    time.textContent = fmtTime(tx.transaction_at);
    top.appendChild(amount);
    top.appendChild(time);

    const desc = document.createElement("div");
    desc.className = "sidebar-row-desc";
    desc.textContent = tx.description || tx.merchant || "(no description)";

    const cat = document.createElement("span");
    cat.className = "sidebar-row-cat";
    cat.textContent = tx.category;

    row.appendChild(top);
    row.appendChild(desc);
    row.appendChild(cat);

    // Click → prefill chat input with a delete command for this exact txn.
    // Uses the transaction_id so the LLM can call delete_transaction directly.
    row.addEventListener("click", () => {
      const input = document.getElementById("chat-input");
      if (!input) return;
      input.value = `Delete the ₹${fmtMoney(tx.amount)} ${tx.category} transaction `
                  + `"${tx.description || tx.merchant || tx.id.slice(0, 8)}" (id: ${tx.id})`;
      input.focus();
      input.dispatchEvent(new Event("input"));   // triggers auto-resize
    });

    return row;
  }

  async function refresh() {
    const body = $body();
    const empty = $empty();
    if (!body) return;

    try {
      // Fetch all of today's transactions for this user.
      // Backend's `month` filter is per-month, so we filter client-side by date.
      // For a 1-user app with typical daily volume, this is cheap.
      const data = await api.get(`/transactions/${USER_ID}?limit=500`);
      const today = todayStr();
      const rows = (data.transactions || []).filter((t) =>
        t.transaction_at && t.transaction_at.slice(0, 10) === today
      );

      // Clear existing rows (but keep the empty element for toggling)
      body.querySelectorAll(".sidebar-row").forEach((el) => el.remove());

      if (rows.length === 0) {
        empty.hidden = false;
      } else {
        empty.hidden = true;
        rows.forEach((tx) => body.appendChild(renderRow(tx)));
      }
    } catch (err) {
      console.warn("today.refresh failed:", err);
    }
  }

  function bindToggle() {
    const btn = document.getElementById("sidebar-toggle");
    if (!btn) return;
    btn.addEventListener("click", () => {
      const sb = $sidebar();
      sb.classList.toggle("is-collapsed");
      btn.title = sb.classList.contains("is-collapsed") ? "Expand" : "Collapse";
    });
  }

  return { refresh, bindToggle };
})();





/* ─── 6d. KEYBOARD SHORTCUTS + HELP MODAL ────────────────────────────────── */
/* Global keyboard handlers. Works from anywhere on the page:
     '/' or Cmd/Ctrl+K   -> focus chat input
     'g' then 'c/t/p'    -> nav to Chat/Transactions/Profile (GitHub-style)
     '?'                 -> toggle help modal
     Esc                 -> close modal / blur input
     Cmd/Ctrl + Enter    -> send message (already handled inside chat module)

   Rules of safe shortcut handling:
     - Never hijack keys when user is typing into an input/textarea
       EXCEPT for Esc/Cmd+K/Cmd+Enter (industry convention)
     - Debounce 'g'-prefix via a short timeout (1s)
*/

const modal = (function () {
  const $ = () => document.getElementById("help-modal");
  function open()  { const m = $(); if (m) m.hidden = false; }
  function close() { const m = $(); if (m) m.hidden = true;  }
  function toggle() { const m = $(); if (m) m.hidden = !m.hidden; }
  function bindClose() {
    const btn = document.getElementById("help-close");
    if (btn) btn.addEventListener("click", close);
    // Click outside the .modal dialog = close
    const overlay = $();
    if (overlay) {
      overlay.addEventListener("click", (e) => {
        if (e.target === overlay) close();
      });
    }
  }
  function isOpen() { const m = $(); return m && !m.hidden; }
  return { open, close, toggle, bindClose, isOpen };
})();


const shortcuts = (function () {
  // Track the "g" prefix for sequence shortcuts
  let gPressed = false;
  let gTimeout = null;

  function isTyping(e) {
    // "Typing" = focus is in an <input> or <textarea> (contentEditable too)
    const t = e.target;
    if (!t) return false;
    const tag = (t.tagName || "").toLowerCase();
    return tag === "input" || tag === "textarea" || t.isContentEditable;
  }

  function flashInput() {
    const input = document.getElementById("chat-input");
    if (!input) return;
    input.focus();
    input.classList.remove("is-flashed");
    // reflow to restart animation
    void input.offsetWidth;
    input.classList.add("is-flashed");
    setTimeout(() => input.classList.remove("is-flashed"), 500);
  }

  function navigate(route) {
    window.location.hash = "#/" + route;
  }

  function onKey(e) {
    const mod = e.metaKey || e.ctrlKey;    // Cmd on Mac, Ctrl elsewhere

    // === Always-active shortcuts (work even while typing) ===

    // Esc: close modal first; if none open, unfocus the input
    if (e.key === "Escape") {
      if (modal.isOpen()) { modal.close(); e.preventDefault(); return; }
      if (document.activeElement && document.activeElement.blur) {
        document.activeElement.blur();
      }
      return;
    }

    // Cmd/Ctrl + K  →  focus input (industry standard)
    if (mod && e.key.toLowerCase() === "k") {
      e.preventDefault();
      flashInput();
      return;
    }

    // Cmd/Ctrl + Enter in chat textarea → send (chat module handles it, but
    // we also accept this from anywhere by delegating through a synthetic
    // event on the send button).
    if (mod && e.key === "Enter") {
      const sendBtn = document.getElementById("chat-send");
      if (sendBtn && !sendBtn.disabled) {
        e.preventDefault();
        sendBtn.click();
      }
      return;
    }

    // === Typing-only guard: block the rest while in an input ===
    if (isTyping(e)) return;

    // '/' -> focus input (fires when NOT already typing)
    if (e.key === "/") {
      e.preventDefault();
      flashInput();
      return;
    }

    // '?' -> help modal (Shift+/ on US keyboards sends '?')
    if (e.key === "?") {
      e.preventDefault();
      modal.toggle();
      return;
    }

    // 'g' prefix: start a 1-second window for the next key
    if (!gPressed && e.key === "g") {
      gPressed = true;
      clearTimeout(gTimeout);
      gTimeout = setTimeout(() => { gPressed = false; }, 1000);
      return;
    }

    // Second key after 'g'
    if (gPressed) {
      gPressed = false;
      clearTimeout(gTimeout);
      const k = e.key.toLowerCase();
      if (k === "c") { navigate("chat"); e.preventDefault(); return; }
      if (k === "t") { navigate("transactions"); e.preventDefault(); return; }
      if (k === "i") { navigate("insights"); e.preventDefault(); return; }
      // Legacy alias: 'g p' still jumps to Insights (used to be Profile).
      if (k === "p") { navigate("insights"); e.preventDefault(); return; }
    }
  }

  function bind() {
    document.addEventListener("keydown", onKey);
  }

  return { bind };
})();



/* ─── 6e. TRANSACTIONS PAGE (table + filter + inline edit + delete) ────── */
/* Full Transactions page. Lazy-loads when the user navigates to #/transactions.
   Uses three REST endpoints (all live on main):
     GET    /transactions/{user_id}?month=YYYY-MM&category=X
     PATCH  /transactions/{id}?user_id=X   body: {fields to update}
     DELETE /transactions/{id}?user_id=X
   After any mutation, refreshes the header month-badge and Today sidebar
   so cross-page state stays honest. */

const transactions = (function () {

  /* ----- state (module-local — no leaky globals) ---------------------- */
  let allRows       = [];     // last fetched rows (pre search-filter)
  let currentFilter = { month: "", category: "", search: "" };
  let isLoaded      = false;  // first-load guard; set true after first fetch
  let editingTx     = null;   // the row currently open in the edit modal

  /* ----- tiny helpers ------------------------------------------------- */
  function $(id)        { return document.getElementById(id); }
  function fmtMoney(n)  {
    try { return new Intl.NumberFormat("en-IN").format(Math.round(n)); }
    catch { return String(Math.round(n)); }
  }
  function fmtDate(iso) {
    // "2026-12-15T14:03:00" → "15 Dec 2026"
    try {
      const d = new Date(iso);
      return d.toLocaleDateString("en-IN",
        { day: "2-digit", month: "short", year: "numeric" });
    } catch { return iso; }
  }
  function toDateInput(iso) {
    // "2026-12-15T14:03:00" → "2026-12-15" (for <input type=date>)
    try { return new Date(iso).toISOString().slice(0, 10); }
    catch { return ""; }
  }
  function escapeHtml(s) {
    return String(s ?? "")
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  }
  function currentMonthStr() {
    const d = new Date();
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
  }

  /* ----- fetching + rendering ---------------------------------------- */

  async function fetchRows() {
    const params = new URLSearchParams();
    if (currentFilter.month)    params.set("month",    currentFilter.month);
    if (currentFilter.category) params.set("category", currentFilter.category);
    params.set("limit", "500");

    $("tx-loading").hidden = false;
    $("tx-empty").hidden   = true;

    try {
      const data = await api.get(
        `/transactions/${USER_ID}?${params.toString()}`
      );
      allRows = data.transactions || [];
    } catch (err) {
      toast.error("Could not load transactions: " + err.message);
      allRows = [];
    } finally {
      $("tx-loading").hidden = true;
    }
    render();
  }

  function render() {
    // Apply client-side search filter (server handles month+category).
    const needle = currentFilter.search.trim().toLowerCase();
    const rows = !needle ? allRows : allRows.filter((r) => {
      const hay = `${r.description || ""} ${r.merchant || ""}`.toLowerCase();
      return hay.includes(needle);
    });

    // Update stats strip
    let income = 0, expense = 0;
    rows.forEach((r) => {
      if (r.type === "income") income  += Number(r.amount) || 0;
      else                     expense += Number(r.amount) || 0;
    });
    $("tx-stat-count").textContent   = rows.length;
    $("tx-stat-income").textContent  = "₹" + fmtMoney(income);
    $("tx-stat-expense").textContent = "₹" + fmtMoney(expense);
    const net = income - expense;
    const netEl = $("tx-stat-net");
    netEl.textContent    = (net < 0 ? "-₹" : "₹") + fmtMoney(Math.abs(net));
    netEl.dataset.sign   = net < 0 ? "negative" : "positive";

    // Update category <select> options from data we've seen
    syncCategoryOptions();

    // Render table body
    const tbody = $("tx-tbody");
    tbody.innerHTML = "";

    if (rows.length === 0) {
      $("tx-empty").hidden = false;
      return;
    }
    $("tx-empty").hidden = true;

    const frag = document.createDocumentFragment();
    rows.forEach((r) => frag.appendChild(renderRow(r)));
    tbody.appendChild(frag);
  }

  function renderRow(r) {
    const tr = document.createElement("tr");
    tr.className = "tx-row";
    tr.dataset.id = r.id;

    const typeCls  = r.type === "income" ? "income" : "expense";
    const amountSign = r.type === "income" ? "+" : "-";

    tr.innerHTML = `
      <td class="tx-col-date">${escapeHtml(fmtDate(r.transaction_at))}</td>
      <td class="tx-col-type"><span class="tx-type-pill ${typeCls}">${r.type}</span></td>
      <td class="tx-col-cat">${escapeHtml(r.category || "—")}</td>
      <td class="tx-col-desc">${escapeHtml(r.description || "")}</td>
      <td class="tx-col-merchant">${escapeHtml(r.merchant || "")}</td>
      <td class="tx-col-amount ${typeCls}">${amountSign}₹${fmtMoney(r.amount)}</td>
      <td class="tx-col-actions">
        <button class="btn btn-ghost tx-edit-btn" title="Edit">✎</button>
      </td>
    `;
    // Row click → edit modal (except clicks on the actions column itself,
    // where the button handles it separately — avoids double-opening).
    tr.addEventListener("click", (e) => {
      if (e.target.closest("button")) return;   // let the explicit btn handle it
      openEdit(r);
    });
    tr.querySelector(".tx-edit-btn").addEventListener("click", (e) => {
      e.stopPropagation();
      openEdit(r);
    });
    return tr;
  }

  function syncCategoryOptions() {
    const sel = $("tx-category");
    if (!sel) return;
    const current = sel.value;
    const cats = Array.from(new Set(allRows.map((r) => r.category).filter(Boolean)))
                      .sort();
    // Rebuild options (keep "All")
    sel.innerHTML = '<option value="">All categories</option>' +
      cats.map((c) => `<option value="${escapeHtml(c)}">${escapeHtml(c)}</option>`)
          .join("");
    // Restore previous selection if still valid
    if (current && cats.includes(current)) sel.value = current;
  }

  /* ----- edit modal --------------------------------------------------- */

  function openEdit(r) {
    editingTx = r;
    $("tx-edit-id").value          = r.id;
    $("tx-edit-amount").value      = r.amount ?? "";
    $("tx-edit-category").value    = r.category || "";
    $("tx-edit-date").value        = toDateInput(r.transaction_at);
    $("tx-edit-description").value = r.description || "";
    $("tx-edit-merchant").value    = r.merchant || "";
    $("tx-edit-payment").value     = r.payment_method || "";
    $("tx-edit-modal").hidden = false;
    setTimeout(() => $("tx-edit-amount").focus(), 60);
  }

  function closeEdit() {
    $("tx-edit-modal").hidden = true;
    editingTx = null;
  }

  async function saveEdit(e) {
    e.preventDefault();
    if (!editingTx) return;

    // Build a PATCH body with ONLY fields that actually changed — matches
    // the gateway's exclude_unset semantics and avoids wiping values the
    // user didn't touch.
    const patch = {};
    const amt = parseFloat($("tx-edit-amount").value);
    if (!isNaN(amt) && amt !== Number(editingTx.amount)) patch.amount = amt;

    const cat = $("tx-edit-category").value.trim();
    if (cat && cat !== (editingTx.category || "")) patch.category = cat;

    const date = $("tx-edit-date").value;
    if (date && date !== toDateInput(editingTx.transaction_at)) {
      patch.transaction_at = date;   // backend parses YYYY-MM-DD
    }

    const desc = $("tx-edit-description").value;
    if (desc !== (editingTx.description || "")) patch.description = desc;

    const merch = $("tx-edit-merchant").value;
    if (merch !== (editingTx.merchant || "")) patch.merchant = merch;

    const pay = $("tx-edit-payment").value;
    if (pay !== (editingTx.payment_method || "")) patch.payment_method = pay;

    if (Object.keys(patch).length === 0) {
      toast.info("No changes to save");
      closeEdit();
      return;
    }

    const btn  = $("tx-edit-save");
    const stop = loading(btn);
    try {
      await api.patch(
        `/transactions/${editingTx.id}?user_id=${encodeURIComponent(USER_ID)}`,
        patch
      );
      toast.success("Transaction updated");
      closeEdit();
      await fetchRows();         // reload table
      summary.refresh();         // keep header badge honest
      today.refresh();           // keep sidebar honest
    } catch (err) {
      toast.error("Update failed: " + err.message);
    } finally {
      stop();
    }
  }

  async function deleteCurrent() {
    if (!editingTx) return;
    const label = editingTx.description || editingTx.merchant
                 || editingTx.id.slice(0, 8);
    if (!confirm(`Delete this transaction?\n\n  ₹${fmtMoney(editingTx.amount)} · ${editingTx.category} · ${label}\n\nThis cannot be undone.`)) return;

    const btn  = $("tx-edit-delete");
    const stop = loading(btn);
    try {
      await api.del(
        `/transactions/${editingTx.id}?user_id=${encodeURIComponent(USER_ID)}`
      );
      toast.success("Transaction deleted");
      closeEdit();
      await fetchRows();
      summary.refresh();
      today.refresh();
    } catch (err) {
      toast.error("Delete failed: " + err.message);
    } finally {
      stop();
    }
  }


  /* ----- wiring ------------------------------------------------------- */

  function bind() {
    // Filter inputs
    $("tx-month").value = currentMonthStr();          // sensible default
    currentFilter.month = $("tx-month").value;

    $("tx-month").addEventListener("change", (e) => {
      currentFilter.month = e.target.value;
      fetchRows();
    });
    $("tx-category").addEventListener("change", (e) => {
      currentFilter.category = e.target.value;
      fetchRows();
    });
    // Search is purely client-side → no refetch, just re-render
    let searchTimer = null;
    $("tx-search").addEventListener("input", (e) => {
      currentFilter.search = e.target.value;
      clearTimeout(searchTimer);
      searchTimer = setTimeout(render, 120);
    });
    $("tx-refresh").addEventListener("click", fetchRows);

    // Edit modal
    $("tx-edit-close").addEventListener("click",  closeEdit);
    $("tx-edit-cancel").addEventListener("click", closeEdit);
    $("tx-edit-form").addEventListener("submit",  saveEdit);
    $("tx-edit-delete").addEventListener("click", deleteCurrent);
    // Click outside dialog = close
    $("tx-edit-modal").addEventListener("click", (e) => {
      if (e.target === $("tx-edit-modal")) closeEdit();
    });
  }

  // Lazy-load on route enter. We hook into the shared 'route:changed' event
  // emitted by the router — keeps the first render fast (chat only).
  function onRouteChanged(e) {
    if (e.detail && e.detail.route === "transactions" && !isLoaded) {
      isLoaded = true;
      fetchRows();
    }
  }

  return {
    bind,
    onRouteChanged,
    // Expose for other modules to trigger a reload when they mutate data
    // (e.g. a future bulk-delete from the chat)
    reload: fetchRows,
  };
})();


/* ─── 6f. INSIGHTS PAGE (charts + tucked-away danger zone) ────────────────── */
/* Lives at #/insights (was #/profile). Responsibilities:
     1. Render month-level visuals from existing endpoints:
          - GET /summary/{user_id}?month=YYYY-MM     (KPIs + donut by category)
          - GET /transactions/{user_id}?month=…      (daily bars + top merchants)
     2. Keep the "Danger zone" (clear chat, reset month) behind a <details>,
        wired the same way as before (POST /admin/reset-month + interlock).
   Charts are hand-drawn SVG so there's no chart-lib dependency, matching
   the project's no-build-step rule. */

const insights = (function () {
  function $(id) { return document.getElementById(id); }

  let isLoaded     = false;   // first-visit lazy-load flag
  let currentMonth = "";      // "YYYY-MM"

  /* ----- tiny helpers (shared style with other modules) -------------- */
  function fmtMoney(n) {
    try { return new Intl.NumberFormat("en-IN").format(Math.round(n)); }
    catch { return String(Math.round(n)); }
  }
  function currentMonthStr() {
    const d = new Date();
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
  }
  function monthLabel(ym) {
    const names = ["Jan","Feb","Mar","Apr","May","Jun",
                   "Jul","Aug","Sep","Oct","Nov","Dec"];
    const [y, m] = ym.split("-");
    return `${names[parseInt(m, 10) - 1]} ${y}`;
  }
  // Stable palette for categories (loops if we ever exceed 8).
  const PALETTE = [
    "#7c9cff", "#4ad6b4", "#f5b84a", "#ef4444",
    "#a78bfa", "#38bdf8", "#f472b6", "#84cc16",
  ];
  function colorFor(idx) { return PALETTE[idx % PALETTE.length]; }
  function escapeHtml(s) {
    return String(s ?? "")
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  }

  /* ----- data fetch + orchestrator ----------------------------------- */
  async function refreshAll() {
    const month = currentMonth || currentMonthStr();
    $("in-sub").textContent = `Showing ${monthLabel(month)}.`;
    // Fetch everything in parallel — no dependency between endpoints.
    const [summary, txnsResp, runsResp] = await Promise.all([
      api.get(`/summary/${USER_ID}?month=${month}`).catch(() => null),
      api.get(`/transactions/${USER_ID}?month=${month}&limit=500`).catch(() => null),
      api.get(`/jobs/${USER_ID}/runs?limit=3`).catch(() => null),
    ]);
    renderKpis(summary);
    renderDonut(summary);
    renderDaily(txnsResp, month);
    renderMerchants(txnsResp);
    renderActivity(runsResp);
  }

  /* ----- KPI tiles ---------------------------------------------------- */
  function renderKpis(s) {
    if (!s) return;
    $("in-k-income").textContent  = fmtMoney(s.income);
    $("in-k-expense").textContent = fmtMoney(s.expense);

    const saved = s.saved || 0;
    const savedEl = $("in-k-saved");
    savedEl.textContent = (saved < 0 ? "-" : "") + fmtMoney(Math.abs(saved));
    savedEl.parentElement.parentElement.dataset.sign =
      saved < 0 ? "negative" : "positive";

    const rate = s.savings_rate || 0;
    $("in-k-rate").textContent = Math.round(rate);
    const bar = $("in-k-rate-bar");
    bar.style.width = `${Math.max(0, Math.min(100, rate))}%`;
    bar.dataset.sign = rate < 0 ? "negative" : "positive";

    $("in-k-income-sub").textContent  = s.income  > 0 ? "money in"  : "no income logged";
    $("in-k-expense-sub").textContent = s.expense > 0 ? "money out" : "no expenses yet";
    $("in-k-saved-sub").textContent   =
      saved > 0 ? "set aside this month" :
      saved < 0 ? "spent more than earned" : "break-even";
  }

  /* ----- Donut chart (SVG) ------------------------------------------- */
  function renderDonut(s) {
    const host   = $("in-donut");
    const legend = $("in-donut-legend");
    const empty  = $("in-donut-empty");
    host.innerHTML = "";
    legend.innerHTML = "";

    const entries = s && s.by_category
      ? Object.entries(s.by_category).sort((a, b) => b[1] - a[1])
      : [];
    const total = entries.reduce((a, [, v]) => a + v, 0);

    if (entries.length === 0 || total <= 0) {
      host.hidden = true; legend.hidden = true; empty.hidden = false;
      return;
    }
    host.hidden = false; legend.hidden = false; empty.hidden = true;

    // Donut geometry: stroked circle, dashoffset trick per slice.
    const SIZE = 180, R = 70, C = 2 * Math.PI * R;
    let offset = 0;
    const slices = entries.map(([cat, amt], i) => {
      const frac = amt / total;
      const len  = frac * C;
      const slice = `<circle cx="${SIZE/2}" cy="${SIZE/2}" r="${R}"
                             fill="none" stroke="${colorFor(i)}"
                             stroke-width="26"
                             stroke-dasharray="${len} ${C - len}"
                             stroke-dashoffset="${-offset}"
                             transform="rotate(-90 ${SIZE/2} ${SIZE/2})" />`;
      offset += len;
      return slice;
    }).join("");

    host.innerHTML = `
      <svg viewBox="0 0 ${SIZE} ${SIZE}" class="donut-svg" aria-label="Spending by category">
        <circle cx="${SIZE/2}" cy="${SIZE/2}" r="${R}" fill="none"
                stroke="var(--surface-2)" stroke-width="26" />
        ${slices}
        <text x="${SIZE/2}" y="${SIZE/2 - 4}" text-anchor="middle"
              class="donut-total-label">total</text>
        <text x="${SIZE/2}" y="${SIZE/2 + 20}" text-anchor="middle"
              class="donut-total-value">₹${fmtMoney(total)}</text>
      </svg>
    `;

    legend.innerHTML = entries.map(([cat, amt], i) => {
      const pct = (amt / total * 100).toFixed(1);
      return `
        <li>
          <span class="legend-swatch" style="background:${colorFor(i)}"></span>
          <span class="legend-cat">${escapeHtml(cat)}</span>
          <span class="legend-amt">₹${fmtMoney(amt)}</span>
          <span class="legend-pct">${pct}%</span>
        </li>`;
    }).join("");
  }

  /* ----- Daily spend bar chart (SVG) --------------------------------- */
  function renderDaily(resp, month) {
    const host  = $("in-daily");
    const empty = $("in-daily-empty");
    host.innerHTML = "";

    const rows = (resp && resp.transactions) || [];
    const expenses = rows.filter((r) => r.type === "expense");
    if (expenses.length === 0) {
      host.hidden = true; empty.hidden = false; return;
    }
    host.hidden = false; empty.hidden = true;

    // Build a dense day-by-day array for the whole month (0 for days with no spend)
    const [y, m] = month.split("-").map(Number);
    const daysInMonth = new Date(y, m, 0).getDate();
    const byDay = new Array(daysInMonth).fill(0);
    expenses.forEach((r) => {
      if (!r.transaction_at) return;
      const d = new Date(r.transaction_at).getDate();
      if (d >= 1 && d <= daysInMonth) byDay[d - 1] += Number(r.amount) || 0;
    });
    const maxVal = Math.max(...byDay, 1);

    // SVG bar chart — fixed 600×160 viewbox, scales via CSS.
    const W = 600, H = 160, PAD_L = 36, PAD_R = 8, PAD_T = 12, PAD_B = 22;
    const innerW = W - PAD_L - PAD_R;
    const innerH = H - PAD_T - PAD_B;
    const slot = innerW / daysInMonth;
    const barW = Math.max(3, slot - 2);

    const bars = byDay.map((v, i) => {
      const h  = (v / maxVal) * innerH;
      const x  = PAD_L + i * slot + (slot - barW) / 2;
      const yy = PAD_T + (innerH - h);
      const title = v > 0
        ? `Day ${i + 1}: ₹${fmtMoney(v)}`
        : `Day ${i + 1}: no spend`;
      return `<rect class="daily-bar ${v > 0 ? "has" : "none"}"
                    x="${x}" y="${yy}" width="${barW}" height="${h}" rx="2">
                <title>${title}</title>
              </rect>`;
    }).join("");

    const midDay  = Math.round(daysInMonth / 2);
    const xTicks = [1, midDay, daysInMonth].map((d) => {
      const x = PAD_L + (d - 0.5) * slot;
      return `<text x="${x}" y="${H - 6}" text-anchor="middle" class="daily-axis">${d}</text>`;
    }).join("");
    const yMaxLabel = `<text x="${PAD_L - 6}" y="${PAD_T + 10}" text-anchor="end"
                            class="daily-axis">₹${fmtMoney(maxVal)}</text>`;

    host.innerHTML = `
      <svg viewBox="0 0 ${W} ${H}" class="daily-svg"
           preserveAspectRatio="none" aria-label="Daily spending">
        <line x1="${PAD_L}" y1="${PAD_T + innerH}" x2="${W - PAD_R}" y2="${PAD_T + innerH}"
              class="daily-base" />
        ${bars}
        ${yMaxLabel}
        ${xTicks}
      </svg>
    `;
    const total = byDay.reduce((a, b) => a + b, 0);
    $("in-daily-sub").textContent = `peak ₹${fmtMoney(maxVal)} · total ₹${fmtMoney(total)}`;
  }

  /* ----- Top merchants (horizontal bar list) ------------------------- */
  function renderMerchants(resp) {
    const host  = $("in-merchants");
    const empty = $("in-merchants-empty");
    host.innerHTML = "";

    const rows = (resp && resp.transactions) || [];
    const byMerchant = new Map();
    rows.filter((r) => r.type === "expense" && r.merchant)
        .forEach((r) => {
          const k = r.merchant;
          byMerchant.set(k, (byMerchant.get(k) || 0) + (Number(r.amount) || 0));
        });

    const list = [...byMerchant.entries()].sort((a, b) => b[1] - a[1]).slice(0, 8);
    if (list.length === 0) {
      host.hidden = true; empty.hidden = false; return;
    }
    host.hidden = false; empty.hidden = true;

    const max = list[0][1];
    host.innerHTML = list.map(([name, amt], i) => {
      const w = (amt / max * 100).toFixed(1);
      return `
        <li class="merchant-row">
          <span class="merchant-rank">${i + 1}</span>
          <span class="merchant-name">${escapeHtml(name)}</span>
          <span class="merchant-bar-wrap">
            <span class="merchant-bar" style="width:${w}%; background:${colorFor(i)}"></span>
          </span>
          <span class="merchant-amt">₹${fmtMoney(amt)}</span>
        </li>`;
    }).join("");
  }

  /* ----- Recent activity (scheduled job runs) ----------------------- */
  function renderActivity(resp) {
    const section = $("in-activity");
    const list    = $("in-activity-list");
    if (!section || !list) return;

    const runs = (resp && resp.runs) || [];
    if (runs.length === 0) {
      // No runs yet → keep the whole section hidden (less visual noise).
      section.hidden = true;
      return;
    }
    section.hidden = false;

    list.innerHTML = runs.map((r) => {
      // Timestamp "15 Dec, 14:03"
      const ts = r.started_at
        ? new Date(r.started_at).toLocaleString("en-IN", {
            day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit",
            hour12: false,
          })
        : "—";

      // Pull a short preview from the output JSON. Each job writes a
      // different shape; we read both of the common ones gracefully.
      const o = r.output || {};
      let preview = "";
      if (o.skipped) {
        preview = `skipped (${o.reason || "no action needed"})`;
      } else if (o.message) {
        // Strip markdown for a cleaner one-liner preview.
        preview = o.message.replace(/[*_`#>]/g, "").trim();
      } else if (o.error) {
        preview = `error: ${o.error}`;
      } else {
        preview = "completed";
      }
      if (preview.length > 110) preview = preview.slice(0, 107) + "…";

      // Job name → human label
      const label = r.job_name === "monthly_summary" ? "Monthly recap"
                  : r.job_name === "sip_reminder"    ? "SIP reminder"
                  : r.job_name;

      return `
        <li class="activity-row">
          <span class="activity-status activity-status-${r.status}">${r.status}</span>
          <span class="activity-name">${escapeHtml(label)}</span>
          <span class="activity-preview">${escapeHtml(preview)}</span>
          <span class="activity-time">${escapeHtml(ts)}</span>
        </li>
      `;
    }).join("");
  }

  /* ----- Danger-zone handlers (kept from the old profile module) ------ */

  async function clearChat() {
    if (!confirm(
      "Clear your entire conversation history?\n\n" +
      "(Transactions, budgets, goals and holdings stay untouched — " +
      "only chat memory is wiped.)"
    )) return;

    const btn  = $("pf-clear-chat");
    const stop = loading(btn);
    try {
      const res = await api.del("/conversations/" + encodeURIComponent(USER_ID));
      toast.success(res && res.message ? res.message : "Chat history cleared");
      // Also empty the chat page's DOM so if the user navigates back, it's fresh
      const chatEl = document.getElementById("chat-main");
      if (chatEl) {
        chatEl.innerHTML = "";
        const empty = document.getElementById("chat-empty");
        if (empty) { chatEl.appendChild(empty); empty.hidden = false; }
      }
    } catch (err) {
      toast.error("Clear failed: " + err.message);
    } finally {
      stop();
    }
  }

  /* ----- Reset-month modal ------------------------------------------- */
  function currentMonthStr() {
    const d = new Date();
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
  }

  function openResetModal() {
    $("pf-reset-month-input").value = currentMonthStr();
    $("pf-reset-confirm").value = "";
    $("pf-reset-submit").disabled = true;
    $("pf-reset-hint").textContent = "Waiting for confirmation…";
    $("pf-reset-hint").dataset.state = "waiting";
    $("pf-reset-modal").hidden = false;
    setTimeout(() => $("pf-reset-confirm").focus(), 60);
  }
  function closeResetModal() { $("pf-reset-modal").hidden = true; }

  function onConfirmInput() {
    // Only enable submit when the user has typed EXACTLY "RESET".
    // Matches the backend's interlock in POST /admin/reset-month.
    const ok = $("pf-reset-confirm").value === "RESET";
    $("pf-reset-submit").disabled = !ok;
    $("pf-reset-hint").textContent = ok
      ? "Confirmed — this will delete data."
      : "Waiting for confirmation…";
    $("pf-reset-hint").dataset.state = ok ? "armed" : "waiting";
  }

  async function submitReset(e) {
    e.preventDefault();
    const month = $("pf-reset-month-input").value;
    if (!month) { toast.error("Pick a month first"); return; }
    if ($("pf-reset-confirm").value !== "RESET") {
      toast.error('Type RESET (all caps) to confirm'); return;
    }

    const btn  = $("pf-reset-submit");
    const stop = loading(btn);
    try {
      const res = await api.post("/admin/reset-month", {
        user_id: USER_ID,
        month:   month,
        confirm: "RESET",
      });
      // Backend returns {ok, month, transactions_deleted, conversations_deleted}
      const txN = res.transactions_deleted ?? 0;
      const cvN = res.conversations_deleted ?? 0;
      toast.success(
        `Reset ${month}: ${txN} txn${txN === 1 ? "" : "s"} + ${cvN} message${cvN === 1 ? "" : "s"} cleared`
      );
      closeResetModal();

      // Refresh every cross-page data surface so nothing is stale.
      summary.refresh();
      today.refresh();
      if (typeof transactions !== "undefined" && transactions.reload) {
        transactions.reload();
      }
      refreshAll();   // Re-render our own charts (month is now empty)
      // Also clear chat DOM — memory is gone, visible log should match.
      const chatEl = document.getElementById("chat-main");
      if (chatEl) {
        chatEl.innerHTML = "";
        const empty = document.getElementById("chat-empty");
        if (empty) { chatEl.appendChild(empty); empty.hidden = false; }
      }
    } catch (err) {
      toast.error("Reset failed: " + err.message);
    } finally {
      stop();
    }
  }

  /* ----- Wiring ------------------------------------------------------- */
  function bind() {
    // Month picker — switches which month the charts render
    $("in-month").value = currentMonthStr();
    currentMonth = $("in-month").value;
    $("in-month").addEventListener("change", (e) => {
      currentMonth = e.target.value || currentMonthStr();
      refreshAll();
    });

    // Danger-zone bindings (unchanged from the old profile module)
    $("pf-clear-chat").addEventListener("click",  clearChat);
    $("pf-reset-month").addEventListener("click", openResetModal);
    $("pf-reset-close").addEventListener("click",  closeResetModal);
    $("pf-reset-cancel").addEventListener("click", closeResetModal);
    $("pf-reset-confirm").addEventListener("input", onConfirmInput);
    $("pf-reset-form").addEventListener("submit",   submitReset);
    // Click outside dialog = close
    $("pf-reset-modal").addEventListener("click", (e) => {
      if (e.target === $("pf-reset-modal")) closeResetModal();
    });
  }

  function onRouteChanged(e) {
    if (e.detail && e.detail.route === "insights" && !isLoaded) {
      isLoaded = true;
      refreshAll();
    }
  }

  // Expose refreshAll so other modules can trigger a re-render after
  // destructive actions (reset-month already does this via the handler).
  return { bind, onRouteChanged, refresh: refreshAll };
})();


/* ─── 7. BOOT ────────────────────────────────────────────────────────────── */

async function boot() {
  renderRoute();
  chat.bindEvents();
  transactions.bind();
  insights.bind();
  window.addEventListener("route:changed", transactions.onRouteChanged);
  window.addEventListener("route:changed", insights.onRouteChanged);

  // Health check — shows tools_count + model in header status
  try {
    const h = await api.get("/health");
    document.getElementById("status-text").textContent =
      `${h.tools_count} tools · ${h.model}`;
  } catch {
    document.getElementById("status-text").textContent = "offline";
  }

  await chat.loadHistory();
  await summary.refresh();
  today.bindToggle();
  await today.refresh();
  shortcuts.bind();
  modal.bindClose();

  // Deep-link support: if the user landed directly on a non-default route,
  // trigger that module's lazy-load since the router fired before we bound.
  const hash = window.location.hash;
  if (hash === "#/transactions") {
    transactions.onRouteChanged({ detail: { route: "transactions" } });
  } else if (hash === "#/insights" || hash === "#/profile") {
    insights.onRouteChanged({ detail: { route: "insights" } });
  }
}

document.addEventListener("DOMContentLoaded", boot);


