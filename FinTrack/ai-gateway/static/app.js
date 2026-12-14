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
}

document.addEventListener("DOMContentLoaded", boot);

