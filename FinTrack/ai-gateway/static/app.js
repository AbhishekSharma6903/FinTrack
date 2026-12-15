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
  "":             "chat",   // default
  "#/":           "chat",
  "#/chat":       "chat",
  "#/transactions": "transactions",
  "#/profile":    "profile",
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

  function hideEmpty() { const e = $empty(); if (e) e.hidden = true; }

  function addMessage(role, text, toolsUsed) {
    hideEmpty();
    const wrap = document.createElement("div");
    wrap.className = "msg " + role;

    const bubble = document.createElement("div");
    bubble.className = "bubble";
    bubble.innerHTML = escapeHtml(text).replace(/\n/g, "<br>");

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
      if (k === "p") { navigate("profile"); e.preventDefault(); return; }
    }
  }

  function bind() {
    document.addEventListener("keydown", onKey);
  }

  return { bind };
})();




/* ─── 7. BOOT ────────────────────────────────────────────────────────────── */

async function boot() {
  renderRoute();
  chat.bindEvents();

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
}

document.addEventListener("DOMContentLoaded", boot);

