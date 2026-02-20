let CURRENT_PREFS = window.__PREFS__ || {};
let PINNED_CATEGORY = null;

function tzOffsetMinutes(){ return new Date().getTimezoneOffset(); }

async function postJSON(url, payload) {
  const res = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    const msg = await res.text();
    throw new Error(msg || `Request failed: ${res.status}`);
  }
  return res.json();
}

async function logEvent(action, element_id, meta){
  const m = meta && typeof meta === 'object' ? meta : {};
  m.tz_offset_minutes = tzOffsetMinutes();
  return postJSON('/api/log', { action, element_id, meta: m });
}

async function getJSON(url) {
  const res = await fetch(url);
  if (!res.ok) throw new Error(`Request failed: ${res.status}`);
  return res.json();
}

function applyPrefs(prefs) {
  CURRENT_PREFS = prefs || {};
  document.body.classList.toggle("dark", !!CURRENT_PREFS.dark_mode);

  const modePill = document.getElementById("mode-pill");
  const scalePill = document.getElementById("scale-pill");
  if (modePill) modePill.textContent = CURRENT_PREFS.dark_mode ? "Dark mode ON" : "Dark mode OFF";
  if (scalePill) scalePill.textContent = `Button scale: ${Number(CURRENT_PREFS.button_scale).toFixed(2)}`;

  const scale = Math.max(1.0, Math.min(1.25, Number(CURRENT_PREFS.button_scale || 1.0)));
  document.documentElement.style.setProperty("--btn-scale", String(scale));

  // Rebuild category bar in learned order
  const bar = document.getElementById("category-bar");
  if (bar && Array.isArray(CURRENT_PREFS.category_order)) {
    const existing = new Map();
    for (const btn of bar.querySelectorAll("button.chip")) existing.set(btn.id, btn);
    bar.innerHTML = "";
    for (const c of CURRENT_PREFS.category_order) {
      const id = `cat-${c}`;
      if (existing.has(id)) bar.appendChild(existing.get(id));
    }
    // outline pinned
    for (const btn of bar.querySelectorAll("button.chip")) {
      const isPinned = PINNED_CATEGORY && btn.id === `cat-${PINNED_CATEGORY}`;
      btn.style.outline = isPinned ? "2px solid color-mix(in srgb, var(--accent) 65%, transparent)" : "none";
    }
  }
}

async function refreshPrefs() {
  const prefs = await getJSON("/api/prefs");
  applyPrefs(prefs);
  return prefs;
}

function sortTasks(tasks, prefs) {
  const order = Array.isArray(prefs?.category_order) ? prefs.category_order : [];
  const rank = new Map();
  order.forEach((c, i) => rank.set(c, i));

  return [...tasks].sort((a, b) => {
    const ap = PINNED_CATEGORY && a.category === PINNED_CATEGORY ? 0 : 1;
    const bp = PINNED_CATEGORY && b.category === PINNED_CATEGORY ? 0 : 1;
    if (ap !== bp) return ap - bp;

    const ar = rank.has(a.category) ? rank.get(a.category) : 999;
    const br = rank.has(b.category) ? rank.get(b.category) : 999;
    if (ar !== br) return ar - br;

    const ad = a.done ? 1 : 0;
    const bd = b.done ? 1 : 0;
    if (ad !== bd) return ad - bd;

    return (b.id || 0) - (a.id || 0);
  });
}

async function renderTasks() {
  const prefs = await refreshPrefs();
  const tasks = await getJSON("/api/tasks");
  const list = document.getElementById("task-list");
  if (!list) return;

  const sorted = sortTasks(tasks, prefs);

  list.innerHTML = "";
  for (const t of sorted) {
    const li = document.createElement("li");
    li.className = "task";
    li.id = `task-${t.id}`;

    const left = document.createElement("div");
    left.className = "meta";

    const title = document.createElement("div");
    title.className = "title";
    title.textContent = t.title;

    const sub = document.createElement("div");
    sub.className = "sub";
    sub.textContent = `${t.category} • ${t.done ? "Done" : "Not done"}`;

    left.appendChild(title);
    left.appendChild(sub);

    const actions = document.createElement("div");
    actions.className = "row";

    const badge = document.createElement("span");
    badge.className = "badge";
    badge.textContent = t.category;

    const btn = document.createElement("button");
    btn.className = "btn";
    btn.textContent = t.done ? "Mark Undone" : "Mark Done";
    btn.addEventListener("click", async () => {
      await postJSON(`/api/tasks/${t.id}/toggle`, {});
      await logEvent("task_toggle_click", `task-${t.id}`);
      await renderTasks();
    });

    actions.appendChild(badge);
    actions.appendChild(btn);

    const del = document.createElement("button");
    del.className = "btn";
    del.textContent = "Remove";
    del.addEventListener("click", async () => {
      if (!confirm("Remove this task?")) return;
      await fetch(`/api/tasks/${t.id}`, { method: "DELETE" });
      await logEvent("task_remove_click", `task-${t.id}`);
      await renderTasks();
    });
    actions.appendChild(del);

    li.appendChild(left);
    li.appendChild(actions);
    list.appendChild(li);
  }
}

// Misclick detector: double-click on background
let lastBgClick = 0;
document.addEventListener("click", async (ev) => {
  const target = ev.target;
  const tag = target?.tagName?.toLowerCase() || "";
  const isInteractive = ["button", "input", "select", "textarea", "a", "label"].includes(tag) ||
    (target?.closest && target.closest("button, input, select, textarea, a"));

  if (!isInteractive) {
    const now = Date.now();
    if (now - lastBgClick <= 420) {
      try {
        await logEvent("misclick", "background");
        await renderTasks();
      } catch (_) {}
      lastBgClick = 0;
      return;
    }
    lastBgClick = now;
  }
});

function hookCategoryClicks() {
  const bar = document.getElementById("category-bar");
  if (!bar) return;
  bar.addEventListener("click", async (ev) => {
    const btn = ev.target.closest("button.chip");
    if (!btn) return;

    const cat = btn.id.replace("cat-", "");
    PINNED_CATEGORY = cat;

    try {
      await logEvent("category_click", btn.id, { pinned: cat });
    } catch (_) {}

    applyPrefs(CURRENT_PREFS);
    await renderTasks();
  });
}

function hookForm() {
  const form = document.getElementById("task-form");
  const title = document.getElementById("task-title");
  const category = document.getElementById("task-category");
  if (!form || !title || !category) return;

  form.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const t = title.value.trim();
    const c = category.value;
    if (!t) return;

    await postJSON("/api/tasks", { title: t, category: c });
    await logEvent("task_submit_click", "btn-add", { category: c });
    title.value = "";
    await renderTasks();
  });
}

function hookRefresh() {
  const btn = document.getElementById("btn-refresh");
  if (!btn) return;
  btn.addEventListener("click", async () => {
    await logEvent("refresh_click", "btn-refresh");
    await renderTasks();
  });
}

(function init() {
  applyPrefs(CURRENT_PREFS);
  hookCategoryClicks();
  hookForm();
  hookRefresh();
  renderTasks();
})();