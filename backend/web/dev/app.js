/* ============================================================
   Developer console frontend
   ============================================================ */
(function () {
  const $ = (s) => document.querySelector(s);
  const $$ = (s) => Array.prototype.slice.call(document.querySelectorAll(s));
  const { faceName, loadLocale, text: t } = window.DeveloperUI;

  const STATE_KEYS = ["idle", "thinking", "writing", "running", "done", "error", "confirm"];
  const STATE_COLORS = {
    idle: "#0071e3", thinking: "#af52de", writing: "#00a0b0", running: "#ff9500",
    done: "#34c759", error: "#ff3b30", confirm: "#ff6b00",
  };
  const RANGES = ["1D", "5D", "1M", "6M", "1Y"];
  const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

  let targetMac = "";
  function deviceUrl(path) {
    const url = new URL(path, location.origin);
    url.searchParams.set("mac", targetMac);
    return url;
  }

  let S = null;
  let consoleLocale = null;
  let deviceLocale = null;
  let view = "overview";
  let serverMs = 0;
  let syncAt = 0;
  let pollNumber = 0;
  let appliedPoll = 0;

  /* ---------------- Utilities ---------------- */

  function toast(msg, isErr) {
    const box = $("#toasts");
    const el = document.createElement("div");
    el.className = "toast" + (isErr ? " err" : "");
    el.textContent = msg;
    box.appendChild(el);
    setTimeout(() => {
      el.style.transition = "opacity .25s ease, transform .25s ease";
      el.style.opacity = "0";
      el.style.transform = "translateY(6px)";
      setTimeout(() => el.remove(), 260);
    }, 1800);
  }

  function debounce(fn, ms) {
    let h = null;
    return function () {
      const args = arguments;
      clearTimeout(h);
      h = setTimeout(() => fn.apply(null, args), ms);
    };
  }

  async function post(url, body) {
    try {
      const r = await fetch(deviceUrl(url), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body || {}),
      });
      const txt = await r.text();
      let d = {};
      try { d = JSON.parse(txt); } catch { /* Non-JSON response. */ }
      if (!r.ok || d.ok === false) {
        toast(t("c_failed") + " · " + (d.error || ("HTTP " + r.status)), true);
        return null;
      }
      await poll();
      return d;
    } catch {
      toast(t("c_failed"), true);
      return null;
    }
  }

  function localParts() {
    if (!S) return { year: 2026, month: 1, day: 1, hour: 0, minute: 0, second: 0, weekday: 0 };
    const off = (S.location && S.location.utc_offset) || 0;
    const ms = serverMs + (Date.now() - syncAt) + off * 1000;
    const d = new Date(ms);
    return {
      year: d.getUTCFullYear(), month: d.getUTCMonth() + 1, day: d.getUTCDate(),
      hour: d.getUTCHours(), minute: d.getUTCMinutes(), second: d.getUTCSeconds(),
      weekday: (d.getUTCDay() + 6) % 7,
    };
  }

  function agoText(ts) {
    if (!ts) return "—";
    const sec = Math.max(0, Math.floor((Date.now() / 1000) - ts));
    if (sec < 60) return sec + "s";
    const min = Math.floor(sec / 60);
    if (min < 60) return min + " " + t("c_days_ago");
    return Math.floor(min / 60) + "h";
  }

  function priceText(v) {
    if (!isFinite(v)) return "—";
    if (Math.abs(v) >= 1) return v.toFixed(2);
    return v.toFixed(4);
  }

  /* ---------------- Navigation ---------------- */
  const VIEW_TITLE = {
    overview: ["ov_title", "ov_sub"],
    display: ["dsp_title", "dsp_sub"],
    content: ["cnt_title", "cnt_sub"],
    market: ["mkt_title", "mkt_sub"],
    device: ["dev_title", "dev_sub"],
  };

  function setView(v) {
    view = v;
    $$(".view").forEach((el) => el.classList.toggle("is-active", el.dataset.view === v));
    $$(".nav-item").forEach((el) => el.classList.toggle("on", el.dataset.view === v));
    const pair = VIEW_TITLE[v] || VIEW_TITLE.overview;
    $("#viewTitle").textContent = t(pair[0]);
    $("#viewSub").textContent = t(pair[1]);
    try { localStorage.setItem("tfx1.view", v); } catch (e) { /* ignore */ }
  }

  /* ---------------- Rendering ---------------- */
  function render() {
    if (!S) return;
    renderStatus();
    renderStats();
    renderAgent();
    renderPages();
    renderFaces();
    renderDisplayPrefs();
    renderTz();
    renderTodos();
    renderTimer();
    renderAlarms();
    renderToday();
    renderMarket();
    renderDevice();
    renderRail();
  }

  function renderStatus() {
    const on = !!S.device_online;
    const txt = on ? t("online") : t("offline");
    const side = $("#sideStatus");
    side.className = "side-status " + (on ? "is-online" : "is-offline");
    side.querySelector(".txt").textContent = txt;

    const pill = $("#statusPill");
    pill.className = "pill pill-live " + (on ? "is-online" : "is-offline");
    pill.querySelector(".txt").textContent = txt;
    $("#revPill").textContent = "rev " + S.rev;
  }

  function renderStats() {
    const dev = S.device || {};
    const items = [
      { k: t("ov_page"), v: pageLabel(S.pages && S.pages.current) },
      { k: t("ov_fw"), v: (dev.fw || "—").replace("tfx1-", "v"), small: true },
      { k: t("ov_signal"), v: dev.rssi ? dev.rssi + " dBm" : "—", small: true },
      { k: t("ov_seen"), v: agoText(dev.last_seen) },
    ];
    $("#stats").innerHTML = items.map((it) => `
      <div class="stat">
        <div class="k">${it.k}</div>
        <div class="v${it.small ? " small" : ""}">${it.v}</div>
      </div>`).join("");
  }

  function pageLabel(key) {
    return consoleLocale.web?.["page_" + key] || key || "—";
  }

  function renderAgent() {
    const seg = $("#agentSeg");
    if (!seg.children.length) {
      seg.innerHTML = STATE_KEYS.map((k) => {
        const label = consoleLocale.web?.["s_" + k] || (k[0].toUpperCase() + k.slice(1));
        return `<button data-state="${k}"><span style="display:inline-block;width:6px;height:6px;border-radius:50%;margin-right:6px;background:${STATE_COLORS[k]}"></span>${escapeHtml(label)}</button>`;
      }).join("");
      seg.addEventListener("click", (e) => {
        const b = e.target.closest("button[data-state]");
        if (!b) return;
        post("/api/v1/admin/agent", {
          state: b.dataset.state,
          title: $("#agentTitle").value,
          detail: $("#agentDetail").value,
        });
      });
    }
    const st = (S.agent && S.agent.state) || "idle";
    $$("#agentSeg button").forEach((b) => b.classList.toggle("on", b.dataset.state === st));

    const ti = $("#agentTitle"), de = $("#agentDetail");
    if (document.activeElement !== ti) ti.value = (S.agent && S.agent.title) || "";
    if (document.activeElement !== de) de.value = (S.agent && S.agent.detail) || "";
  }

  const pushAgent = debounce(() => {
    post("/api/v1/admin/agent", {
      state: (S.agent && S.agent.state) || "idle",
      title: $("#agentTitle").value,
      detail: $("#agentDetail").value,
    });
  }, 600);

  function renderPages() {
    const cur = (S.pages && S.pages.current) || "agent";
    const html = window.Preview.displayOrder(S.pages).map((k) =>
      `<button class="chip${k === cur ? " on" : ""}" data-page="${k}">${pageLabel(k)}</button>`
    ).join("");
    ["#quickPages", "#pageGrid"].forEach((sel) => {
      const box = $(sel);
      if (!box) return;
      box.innerHTML = html;
      box.onclick = (e) => {
        const b = e.target.closest("button[data-page]");
        if (b) post("/api/v1/admin/page", { page: b.dataset.page, force: true });
      };
    });
  }

  function renderFaces() {
    const box = $("#faceGrid");
    if (!box) return;
    const faces = S.faces || [];
    const sig = faces.map((f) => f.id).join("|");
    if (box.dataset.sig !== sig) {
      box.dataset.sig = sig;
      box.innerHTML = faces.map((f) =>
        `<button class="face" data-face="${escapeHtml(f.id)}"><canvas width="240" height="240"></canvas><span>${escapeHtml(faceName(consoleLocale, f.id))}</span></button>`
      ).join("");
      box.onclick = (e) => {
        const b = e.target.closest(".face");
        if (b) post("/api/v1/admin/face", { face: b.dataset.face });
      };
    }
    const base = Object.assign({}, S, {
      local: localParts(),
      pages: Object.assign({}, S.pages, { current: "clock" }),
    });
    $$("#faceGrid .face").forEach((el) => {
      el.classList.toggle("on", el.dataset.face === S.face);
      const cv = el.querySelector("canvas");
      try {
        window.Preview.draw(cv, Object.assign({}, base, { face: el.dataset.face }), deviceLocale);
      } catch (e) { /* ignore */ }
    });
  }

  function renderDisplayPrefs() {
    const s = S.settings || {};
    const b = $("#bright");
    if (document.activeElement !== b) b.value = s.brightness || 60;
    $("#brightVal").textContent = (b.value || 0) + "%";

    $("#nightMode").setAttribute("aria-checked", s.night_mode ? "true" : "false");

    seg("#schemeSeg", [
      { k: "us", label: t("scheme_us") },
      { k: "cn", label: t("scheme_cn") },
    ], s.color_scheme || "us", (v) => post("/api/v1/admin/patch", { settings: { color_scheme: v } }));

    $$("#sideLangs button").forEach((button) => {
      const selected = button.dataset.locale === S.locale;
      button.classList.toggle("on", selected);
      button.setAttribute("aria-pressed", String(selected));
    });
    seg("#langSeg", [
      { k: "zh-CN", label: "Chinese" },
      { k: "en-US", label: "English" },
    ], S.locale, (v) => post("/api/v1/admin/locale", { locale: v }));

    seg("#timeSeg", [
      { k: "24h", label: t("h24") },
      { k: "12h", label: t("h12") },
    ], S.time_format || "24h", (v) => post("/api/v1/admin/patch", { time_format: v }));
  }

  function seg(sel, items, current, onPick) {
    const box = $(sel);
    if (!box) return;
    const sig = items.map((i) => i.k + i.label).join("|");
    if (box.dataset.sig !== sig) {
      box.dataset.sig = sig;
      box.innerHTML = items.map((i) =>
        `<button data-k="${i.k}">${i.label}</button>`).join("");
      box.onclick = (e) => {
        const b = e.target.closest("button[data-k]");
        if (b) onPick(b.dataset.k);
      };
    }
    $$(sel + " button").forEach((b) => b.classList.toggle("on", b.dataset.k === current));
  }

  function renderTz() {
    const loc = S.location || {};
    const off = S.offset_label || "";
    $("#tzLabel").textContent = (loc.city || "—") + (off ? " · " + off : "");
  }

  /* ---------------- To-dos ---------------- */
  function renderTodos() {
    const box = $("#todoList");
    const list = S.todos || [];
    if (!list.length) {
      box.innerHTML = `<div class="list-empty">${t("todo_empty")}</div>`;
      return;
    }
    box.innerHTML = list.map((x, i) => `
      <div class="list-row">
        <button class="check${x.done ? " on" : ""}" data-todo="${i}" aria-label="toggle">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3.4" stroke-linecap="round" stroke-linejoin="round"><path d="M4 12.5l5 5L20 6.5"></path></svg>
        </button>
        <div class="grow"><div class="todo-text${x.done ? " done" : ""}">${escapeHtml(x.text)}</div></div>
        <button class="icon-btn" data-del="${i}" aria-label="delete">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="M4 7h16M9 7V4.5h6V7M6.5 7l1 13h9l1-13"></path></svg>
        </button>
      </div>`).join("");

    box.onclick = (e) => {
      const tg = e.target.closest("[data-todo]");
      if (tg) {
        const i = +tg.dataset.todo;
        const next = (S.todos || []).map((x, k) => (k === i ? Object.assign({}, x, { done: !x.done }) : x));
        post("/api/v1/admin/todos", { todos: next });
        return;
      }
      const del = e.target.closest("[data-del]");
      if (del) {
        const next = (S.todos || []).slice();
        next.splice(+del.dataset.del, 1);
        post("/api/v1/admin/todos", { todos: next });
      }
    };
  }

  function addTodo() {
    const inp = $("#todoInput");
    const v = inp.value.trim();
    if (!v) return;
    const next = (S.todos || []).slice();
    next.push({ id: Date.now() % 100000, text: v, done: false });
    inp.value = "";
    post("/api/v1/admin/todos", { todos: next }).then(() => toast(t("c_added")));
  }

  /* ---------------- Timer ---------------- */
  function renderTimer() {
    const list = S.timers || [];
    const tm = list.length ? list[list.length - 1] : null;
    const remain = tm ? Math.max(0, tm.live_remain != null ? tm.live_remain : tm.remain_sec) : 0;
    const h = Math.floor(remain / 3600);
    const m = Math.floor((remain % 3600) / 60);
    const sec = remain % 60;
    $("#timerValue").textContent = h > 0
      ? `${h}:${String(m).padStart(2, "0")}:${String(sec).padStart(2, "0")}`
      : `${String(m).padStart(2, "0")}:${String(sec).padStart(2, "0")}`;

    const st = $("#timerState");
    let label = t("timer_idle"), cls = "";
    if (tm && tm.running) { label = t("timer_running"); cls = "running"; }
    else if (tm && tm.total_sec) { label = t("timer_paused"); cls = "paused"; }
    st.textContent = label;
    st.className = "timer-state " + cls;

    const box = $("#timerPresets");
    if (!box.children.length) {
      box.innerHTML = [5, 15, 25, 45].map((m2) =>
        `<button class="chip" data-min="${m2}">${m2} ${t("c_min")}</button>`).join("");
      box.onclick = (e) => {
        const b = e.target.closest("[data-min]");
        if (b) startTimer(+b.dataset.min);
      };
    }
    $$("#timerPresets .chip").forEach((b) => {
      b.textContent = b.dataset.min + " " + t("c_min");
    });

    const running = !!(tm && tm.running);
    const paused = !!(tm && tm.total_sec && !tm.running);
    $("#timerPause").hidden = !running;
    $("#timerResume").hidden = !paused;
    $("#timerReset").hidden = !(running || paused);
  }

  function startTimer(min) {
    post("/api/v1/admin/timer", { action: "start", total_sec: Math.round(min * 60), label: "Focus" });
  }

  /* ---------------- Alarms ---------------- */
  function renderAlarms() {
    const box = $("#alarmList");
    const list = S.alarms || [];
    if (!list.length) {
      box.innerHTML = `<div class="list-empty">${t("alarm_empty")}</div>`;
      return;
    }
    box.innerHTML = list.map((a) => {
      const ds = (a.days || []).length === 0 || (a.days || []).length === 7
        ? t("every_day")
        : (a.days || []).map((i) => DAYS[i]).join(" ");
      return `<div class="list-row">
        <div class="grow">
          <div style="font-size:22px;font-weight:300;letter-spacing:-.02em;font-variant-numeric:tabular-nums">${a.time}</div>
          <div style="font-size:11.5px;color:var(--ink-3);margin-top:2px">${escapeHtml(a.label || "")}${a.label ? " · " : ""}${ds}</div>
        </div>
        <button class="switch" data-alarm-toggle="${a.id}" role="switch" aria-checked="${a.enabled ? "true" : "false"}"><span></span></button>
        <button class="icon-btn" data-alarm-del="${a.id}" aria-label="delete">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="M4 7h16M9 7V4.5h6V7M6.5 7l1 13h9l1-13"></path></svg>
        </button>
      </div>`;
    }).join("");

    box.onclick = (e) => {
      const tg = e.target.closest("[data-alarm-toggle]");
      if (tg) {
        const id = +tg.dataset.alarmToggle;
        const cur = (S.alarms || []).find((a) => a.id === id);
        post("/api/v1/admin/alarm", { action: "toggle", id: id, enabled: !(cur && cur.enabled) });
        return;
      }
      const del = e.target.closest("[data-alarm-del]");
      if (del) post("/api/v1/admin/alarm", { action: "delete", id: +del.dataset.alarmDel });
    };
  }

  function openAlarmSheet() {
    const picked = new Set([0, 1, 2, 3, 4]);
    const body = `
      <label class="field">
        <span class="field-label">${t("alarm_time")}</span>
        <input type="time" id="alTime" value="07:30">
      </label>
      <label class="field">
        <span class="field-label">Label</span>
        <input type="text" id="alLabel" placeholder="${t("alarm_label_ph")}">
      </label>
      <div class="field">
        <span class="field-label">${t("alarm_days")}</span>
        <div class="days" id="alDays">
          ${DAYS.map((d, i) => `<button class="day${picked.has(i) ? " on" : ""}" data-d="${i}">${d}</button>`).join("")}
        </div>
      </div>`;
    openSheet(t("alarm_add"), body, `
      <button class="btn btn-quiet" data-close>${t("c_cancel")}</button>
      <button class="btn btn-primary" id="alSave">${t("c_save")}</button>`, () => {
      $("#alDays").onclick = (e) => {
        const b = e.target.closest(".day");
        if (!b) return;
        const i = +b.dataset.d;
        if (picked.has(i)) picked.delete(i); else picked.add(i);
        b.classList.toggle("on");
      };
      $("#alSave").onclick = async () => {
        const time = $("#alTime").value || "07:30";
        const label = $("#alLabel").value.trim();
        await post("/api/v1/admin/alarm", {
          action: "add", time: time, label: label,
          days: Array.from(picked).sort(), enabled: true,
        });
        closeSheet();
        toast(t("c_added"));
      };
    });
  }

  /* ---------------- Markets ---------------- */
  function renderMarket() {
    const mk = S.market || {};
    const syms = mk.symbols || [];
    const scheme = (S.settings && S.settings.color_scheme) || "us";
    const upCls = scheme === "us" ? "up-us" : "up";
    const dnCls = scheme === "us" ? "down-us" : "down";

    seg("#rangeSeg", RANGES.map((r) => ({ k: r, label: r })), S.market_range || "1D",
      (v) => post("/api/v1/admin/market/range", { range: v }));

    const box = $("#mkList");
    if (!syms.length) {
      box.innerHTML = `<div class="list-empty">${t("mkt_empty")}</div>`;
      return;
    }
    box.innerHTML = syms.map((m, i) => {
      const up = (m.pct || 0) >= 0;
      return `<div class="list-row">
        <div class="mk-id"><b>${escapeHtml(m.ticker || m.id)}</b><span>${escapeHtml(m.name || "")}</span></div>
        <canvas class="mk-spark" width="192" height="68" data-spark="${i}"></canvas>
        <div class="mk-spacer"></div>
        <div class="mk-num">
          <b>${priceText(m.price)}</b>
          <span class="${up ? upCls : dnCls}">${up ? "+" : ""}${(m.pct || 0).toFixed(2)}%</span>
        </div>
        <button class="icon-btn" data-mkdel="${i}" aria-label="delete">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="M4 7h16M9 7V4.5h6V7M6.5 7l1 13h9l1-13"></path></svg>
        </button>
      </div>`;
    }).join("");

    const upCol = scheme === "us" ? "#12a150" : "#e5383b";
    const dnCol = scheme === "us" ? "#e5383b" : "#12a150";
    $$("#mkList [data-spark]").forEach((cv) => {
      const m = syms[+cv.dataset.spark];
      drawSpark(cv, m.series || [], m.prev, (m.pct || 0) >= 0 ? upCol : dnCol);
    });

    box.onclick = (e) => {
      const del = e.target.closest("[data-mkdel]");
      if (!del) return;
      const next = (S.market_symbols || []).slice();
      next.splice(+del.dataset.mkdel, 1);
      post("/api/v1/admin/market/watchlist", { symbols: next });
    };
  }

  function drawSpark(cv, ser, prev, color) {
    const ctx = cv.getContext("2d");
    const w = cv.width, h = cv.height;
    ctx.clearRect(0, 0, w, h);
    if (!ser || ser.length < 2) return;
    let mn = Math.min.apply(null, ser), mx = Math.max.apply(null, ser);
    if (prev > 0) { mn = Math.min(mn, prev); mx = Math.max(mx, prev); }
    if (mx - mn < 1e-9) mx = mn + 1;
    const X = (i) => (i * (w - 2)) / (ser.length - 1) + 1;
    const Y = (v) => h - 2 - ((v - mn) / (mx - mn)) * (h - 4);

    if (prev > 0) {
      ctx.save();
      ctx.setLineDash([3, 4]);
      ctx.strokeStyle = "rgba(0,0,0,0.16)";
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(0, Y(prev)); ctx.lineTo(w, Y(prev)); ctx.stroke();
      ctx.restore();
    }

    ctx.beginPath();
    ctx.moveTo(X(0), h);
    ser.forEach((v, i) => ctx.lineTo(X(i), Y(v)));
    ctx.lineTo(X(ser.length - 1), h);
    ctx.closePath();
    ctx.fillStyle = hexA(color, 0.1);
    ctx.fill();

    ctx.beginPath();
    ser.forEach((v, i) => (i ? ctx.lineTo(X(i), Y(v)) : ctx.moveTo(X(i), Y(v))));
    ctx.strokeStyle = color;
    ctx.lineWidth = 1.8;
    ctx.lineJoin = "round";
    ctx.stroke();
  }

  function hexA(hex, a) {
    const n = parseInt(hex.slice(1), 16);
    return "rgba(" + ((n >> 16) & 255) + "," + ((n >> 8) & 255) + "," + (n & 255) + "," + a + ")";
  }

  async function searchSymbols() {
    const q = $("#mkSearch").value.trim();
    const box = $("#mkResults");
    if (!q) { box.innerHTML = ""; return; }
    box.innerHTML = `<div class="list-empty">${t("c_loading")}</div>`;
    try {
      const r = await fetch(deviceUrl("/api/v1/admin/market/search?q=" + encodeURIComponent(q)));
      const d = await r.json();
      const items = (d.items || []).slice(0, 5);
      if (!items.length) { box.innerHTML = `<div class="list-empty">${t("c_none")}</div>`; return; }
      box.innerHTML = items.map((x, i) =>
        `<div class="sr" data-si="${i}"><b>${escapeHtml(x.ticker || x.id)}</b><span>${escapeHtml(x.name || "")}</span><i>${escapeHtml(x.exchange || "")}</i></div>`
      ).join("");
      box.onclick = (e) => {
        const el = e.target.closest("[data-si]");
        if (!el) return;
        const it = items[+el.dataset.si];
        const next = (S.market_symbols || []).slice();
        if (!next.find((x) => x.id === it.id)) {
          next.push({ id: it.id, name: it.name, kind: it.kind });
          if (next.length > 5) next.shift();
        }
        $("#mkSearch").value = "";
        box.innerHTML = "";
        post("/api/v1/admin/market/watchlist", { symbols: next }).then(() => toast(t("c_added")));
      };
    } catch (e) {
      box.innerHTML = `<div class="list-empty">${t("c_failed")}</div>`;
    }
  }

  /* ---------------- Device ---------------- */
  function renderDevice() {
    const dev = S.device || {};
    const backend = S.backend_url || (location.origin + "/api/v1");
    const rows = [
      [t("dev_mac"), dev.mac || "—", true],
      [t("dev_fw"), dev.fw || "—", true],
      [t("dev_backend"), backend, true],
      [t("dev_rssi"), dev.rssi ? dev.rssi + " dBm" : "—", false],
      [t("dev_seen"), agoText(dev.last_seen), false],
    ];
    const dg = dev.diag || {};
    if (dg.sd) {
      rows.push([t("dev_link"),
        t("dg_sync") + " " + (dg.sd || "—") + "ms · " +
        t("dg_render") + " " + (dg.rd || "—") + "ms", false]);
    }
    $("#devRows").innerHTML = rows.map((r) =>
      `<div class="kv-row"><span class="k">${r[0]}</span><span class="v${r[2] ? " mono" : ""}">${escapeHtml(r[1])}</span></div>`
    ).join("");
  }

  /* ---------------- Today ---------------- */
  function renderToday() {
    const box = $("#todayRows");
    if (!box) return;
    const open = (S.todos || []).filter((x) => !x.done).length;
    const list = S.timers || [];
    const tm = list.length ? list[list.length - 1] : null;
    let timerTxt = t("timer_idle");
    if (tm) {
      const r = Math.max(0, tm.live_remain != null ? tm.live_remain : tm.remain_sec);
      timerTxt = String(Math.floor(r / 60)).padStart(2, "0") + ":" + String(r % 60).padStart(2, "0");
      if (tm.running) timerTxt += " · " + t("timer_running");
    }
    const alarms = (S.alarms || []).filter((a) => a.enabled).sort((a, b) => a.time.localeCompare(b.time));
    const next = alarms.length ? alarms[0].time + (alarms[0].label ? " · " + alarms[0].label : "") : "—";

    const rows = [
      [t("ov_todo_n"), open ? String(open) : t("c_none")],
      [t("ov_timer"), timerTxt],
      [t("ov_next_alarm"), next],
    ];
    box.innerHTML = rows.map((r) =>
      `<div class="kv-row"><span class="k">${r[0]}</span><span class="v">${escapeHtml(r[1])}</span></div>`
    ).join("");
  }

  /* ---------------- Preview ---------------- */
  function renderRail() {
    const cv = $("#deviceCanvas");
    const order = window.Preview.displayOrder(S.pages);
    const reported = S.device_online && S.device?.page_layout && S.device.page;
    const current = order.includes(reported) ? reported : S.pages?.current || order[0];
    const st = Object.assign({}, S, { local: localParts(), pages: { ...S.pages, current } });
    try {
      window.Preview.draw(cv, st, deviceLocale);
    } catch (e) { /* ignore */ }
    $("#railPage").textContent = pageLabel(current);
    const face = (S.faces || []).find((f) => f.id === S.face);
    $("#railFace").textContent = face ? faceName(consoleLocale, face.id) : "";
    const on = !!S.device_online;
    const line = $("#railDot").parentElement;
    line.className = "preview-line preview-line-sub " + (on ? "is-online" : "is-offline");
    $("#railOnline").textContent = on ? t("online") : t("offline");
    $("#railFw").textContent = (S.device && S.device.fw) || "—";
  }

  /* ---------------- Dialog ---------------- */
  function openSheet(title, bodyHtml, footHtml, onMount) {
    $("#sheetTitle").textContent = title;
    $("#sheetBody").innerHTML = bodyHtml;
    $("#sheetFoot").innerHTML = footHtml || "";
    $("#sheet").hidden = false;
    $("#sheetScrim").hidden = false;
    if (onMount) onMount();
    const c = $("#sheetFoot [data-close]");
    if (c) c.onclick = closeSheet;
  }

  function closeSheet() {
    $("#sheet").hidden = true;
    $("#sheetScrim").hidden = true;
  }

  /* ---------------- Polling ---------------- */
  async function poll() {
    const requestNumber = ++pollNumber;
    try {
      const r = await fetch(deviceUrl("/api/v1/admin/state"), { cache: "no-store" });
      const d = await r.json();
      if (!r.ok) return;
      const receivedAt = Date.now();
      const [english, localized] = await Promise.all([
        loadLocale("en-US"),
        loadLocale(d.locale || "zh-CN"),
      ]);
      if (requestNumber < appliedPoll) return;
      appliedPoll = requestNumber;
      S = d;
      consoleLocale = english;
      deviceLocale = localized.device;
      serverMs = (d.server_time || Math.floor(receivedAt / 1000)) * 1000;
      syncAt = receivedAt;
      render();
    } catch {
      /* Resume polling when the backend is available. */
    }
  }

  /* ---------------- Events ---------------- */
  function bind() {
    $("#nav").addEventListener("click", (e) => {
      const b = e.target.closest(".nav-item");
      if (b) setView(b.dataset.view);
    });

    $("#sideLangs").addEventListener("click", (e) => {
      const b = e.target.closest("[data-locale]");
      if (b) post("/api/v1/admin/locale", { locale: b.dataset.locale });
    });

    $("#agentTitle").addEventListener("input", pushAgent);
    $("#agentDetail").addEventListener("input", pushAgent);

    const bright = $("#bright");
    bright.addEventListener("input", () => {
      $("#brightVal").textContent = bright.value + "%";
    });
    bright.addEventListener("change", () => {
      post("/api/v1/admin/patch", { settings: { brightness: +bright.value } });
    });

    $("#nightMode").addEventListener("click", () => {
      const on = $("#nightMode").getAttribute("aria-checked") === "true";
      post("/api/v1/admin/patch", { settings: { night_mode: !on } });
    });

    $("#cityApply").addEventListener("click", async () => {
      const v = $("#cityInput").value.trim();
      if (!v) return;
      const d = await post("/api/v1/admin/location", { city: v });
      if (d && d.location) {
        $("#cityInput").value = "";
        toast(d.location.city || v);
      }
    });
    $("#cityInput").addEventListener("keydown", (e) => {
      if (e.key === "Enter") $("#cityApply").click();
    });
    $("#geoDetect").addEventListener("click", async () => {
      const d = await post("/api/v1/admin/geo/detect", {});
      if (d && d.location) toast((d.location.city || "") + " · " + (d.offset_label || ""));
    });

    $("#todoAdd").addEventListener("click", addTodo);
    $("#todoInput").addEventListener("keydown", (e) => {
      if (e.key === "Enter") addTodo();
    });

    $("#timerStart").addEventListener("click", () => {
      const v = parseInt($("#timerCustom").value, 10);
      if (v > 0) startTimer(Math.min(v, 180));
    });
    $("#timerPause").addEventListener("click", () => post("/api/v1/admin/timer", { action: "pause" }));
    $("#timerResume").addEventListener("click", () => post("/api/v1/admin/timer", { action: "resume" }));
    $("#timerReset").addEventListener("click", () => post("/api/v1/admin/timer", { action: "reset" }));

    $("#alarmAdd").addEventListener("click", openAlarmSheet);

    $("#mkAdd").addEventListener("click", searchSymbols);
    $("#mkSearch").addEventListener("keydown", (e) => {
      if (e.key === "Enter") searchSymbols();
    });

    $("#selftest").addEventListener("click", () => {
      post("/api/v1/admin/command", { cmd: "SELFTEST" });
      toast(t("c_applied"));
    });
    $("#reboot").addEventListener("click", () => {
      post("/api/v1/admin/command", { cmd: "REBOOT" });
      toast(t("c_applied"));
    });

    $("#sheetClose").addEventListener("click", closeSheet);
    $("#sheetScrim").addEventListener("click", closeSheet);
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") closeSheet();
    });
  }

  function escapeHtml(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  }

  /* ---------------- Startup ---------------- */
  async function boot() {
    const params = new URLSearchParams(location.search);
    try {
      const response = await fetch("/api/v1/mch/device-options");
      const data = await response.json();
      if (!response.ok) {
        toast(data.error || t("devices_failed"), true);
        return;
      }
      const picker = $("#targetDevice");
      picker.replaceChildren(...data.items.map((d) => new Option(d.name + " · " + d.mac, d.mac)));
      const selected = window.UI.deviceTarget(data.items, params.get("mac"));
      picker.addEventListener("change", () => {
        const url = new URL(location.href);
        url.searchParams.set("mac", picker.value);
        location.href = url.toString();
      });
      if (!selected) {
        const notice = t(data.items.length ? "device_unlisted" : "device_waiting");
        picker.prepend(new Option(notice, ""));
        picker.value = "";
        toast(notice, true);
        return;
      }
      targetMac = selected.mac;
      picker.value = targetMac;
    } catch {
      toast(t("devices_failed"), true);
      return;
    }
    const qs = params.get("view");
    view = qs || localStorage.getItem("tfx1.view") || "overview";
    bind();
    await poll();
    setView(view);
    setInterval(() => {
      if (!S) return;
      renderRail();
    }, 1000);
    setInterval(poll, 2000);
    if (new URLSearchParams(location.search).get("measure")) {
      setTimeout(() => {
        const g = (sel) => { const e = $(sel); if (!e) return null; const r = e.getBoundingClientRect(); return Math.round(r.width); };
        document.body.setAttribute("data-measure", JSON.stringify({
          vw: window.innerWidth, body: document.body.scrollWidth,
          app: g(".app"), main: g(".main"), layout: g(".layout"),
          content: g(".content"), view: g(".view.is-active"), card: g(".card"),
          stats: g(".stats"), stat: g(".stat"), rail: g(".rail"), pcard: g(".preview-card"),
          dev: g(".device"), seg: g(".seg"),
        }));
      }, 900);
    }
    const qsheet = new URLSearchParams(location.search).get("sheet");
    if (qsheet === "alarm") setTimeout(openAlarmSheet, 600);
  }

  document.addEventListener("DOMContentLoaded", boot);
})();
