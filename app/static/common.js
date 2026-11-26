// Общие помощники: запросы к API, экранирование, автокомплит офферов.

async function api(method, url, body) {
  const resp = await fetch(url, {
    method,
    headers: body ? { "Content-Type": "application/json" } : {},
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = resp.status === 204 ? null : await resp.json().catch(() => null);
  if (!resp.ok) {
    let msg = data && data.detail;
    if (Array.isArray(msg)) msg = msg.map((e) => e.msg.replace(/^Value error, /, "")).join("\n");
    throw new Error(msg || `Ошибка ${resp.status}`);
  }
  return data;
}

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

/**
 * Автокомплит по офферам Keitaro.
 * input — поле ввода; onPick(offer) вызывается при выборе; возвращает {get, clear}.
 */
function offerAutocomplete(input, onPick) {
  const wrap = document.createElement("div");
  wrap.className = "ac";
  input.parentNode.insertBefore(wrap, input);
  wrap.appendChild(input);
  const list = document.createElement("div");
  list.className = "ac-list";
  wrap.appendChild(list);

  let items = [];
  let active = -1;
  let picked = null;
  let timer = null;
  let seq = 0;

  function render() {
    if (!items.length) {
      list.innerHTML = '<div class="ac-empty">Ничего не найдено</div>';
    } else {
      list.innerHTML = items
        .map((o, i) => `<div class="ac-item${i === active ? " active" : ""}" data-i="${i}"><span class="id">${o.id}</span>${esc(o.name.replace(/^\d+\s+/, ""))}</div>`)
        .join("");
    }
    list.classList.add("open");
  }

  function pick(o) {
    picked = o;
    input.value = `${o.name}`;
    list.classList.remove("open");
    onPick && onPick(o);
  }

  async function search() {
    const my = ++seq;
    const res = await api("GET", `/api/offers?q=${encodeURIComponent(input.value)}&limit=30`);
    if (my !== seq) return; // пришёл ответ на устаревший запрос
    items = res;
    active = items.length ? 0 : -1;
    render();
  }

  input.addEventListener("input", () => {
    picked = null;
    clearTimeout(timer);
    timer = setTimeout(search, 150);
  });
  input.addEventListener("focus", () => { if (!picked) search(); });
  input.addEventListener("keydown", (e) => {
    if (!list.classList.contains("open")) return;
    if (e.key === "ArrowDown") { active = Math.min(active + 1, items.length - 1); render(); e.preventDefault(); }
    else if (e.key === "ArrowUp") { active = Math.max(active - 1, 0); render(); e.preventDefault(); }
    else if (e.key === "Enter" && items[active]) { pick(items[active]); e.preventDefault(); }
    else if (e.key === "Escape") list.classList.remove("open");
  });
  list.addEventListener("mousedown", (e) => {
    const el = e.target.closest(".ac-item");
    if (el) { pick(items[+el.dataset.i]); e.preventDefault(); }
  });
  input.addEventListener("blur", () => setTimeout(() => list.classList.remove("open"), 100));

  return {
    get: () => picked,
    clear: () => { picked = null; input.value = ""; },
  };
}
