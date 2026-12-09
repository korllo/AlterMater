/* 三端共用的小工具：请求、提示、格式化、导出 */
(function (g) {
  const $ = (s, r) => (r || document).querySelector(s);
  const $$ = (s, r) => Array.prototype.slice.call((r || document).querySelectorAll(s));

  async function api(path, opts) {
    const o = Object.assign({ headers: {} }, opts || {});
    if (o.body && typeof o.body !== "string") {
      o.headers["Content-Type"] = "application/json";
      o.body = JSON.stringify(o.body);
    }
    const r = await fetch(path, o);
    const txt = await r.text();
    let d = {};
    try { d = JSON.parse(txt); } catch (e) { /* html/空 */ }
    if (!r.ok || d.ok === false) throw new Error(d.error || ("HTTP " + r.status));
    return d;
  }

  function toast(msg, err) {
    let box = $("#toasts");
    if (!box) {
      box = document.createElement("div");
      box.id = "toasts";
      box.className = "toasts";
      document.body.appendChild(box);
    }
    const el = document.createElement("div");
    el.className = "toast" + (err ? " err" : "");
    el.textContent = msg;
    box.appendChild(el);
    setTimeout(() => {
      el.style.transition = "opacity .22s, transform .22s";
      el.style.opacity = "0";
      el.style.transform = "translateY(6px)";
      setTimeout(() => el.remove(), 240);
    }, 1900);
  }

  function esc(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  }

  const relativeTime = new Intl.RelativeTimeFormat("en-US", { numeric: "auto", style: "short" });
  function ago(ts) {
    if (!ts) return "—";
    const s = Math.max(0, Math.floor(Date.now() / 1000 - ts));
    if (s < 60) return relativeTime.format(-s, "second");
    if (s < 3600) return relativeTime.format(-Math.floor(s / 60), "minute");
    if (s < 86400) return relativeTime.format(-Math.floor(s / 3600), "hour");
    return relativeTime.format(-Math.floor(s / 86400), "day");
  }

  function date(ts) {
    if (!ts) return "—";
    const d = new Date(ts * 1000);
    const p = (n) => String(n).padStart(2, "0");
    return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
  }

  function dt(ts) {
    if (!ts) return "—";
    const d = new Date(ts * 1000);
    const p = (n) => String(n).padStart(2, "0");
    return `${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
  }

  function num(n) {
    if (n == null) return "—";
    return Number(n).toLocaleString("en-US");
  }

  function initials(name) {
    const s = String(name || "?").trim();
    const parts = s.split(/\s+/);
    return (parts[0][0] + (parts[1] ? parts[1][0] : "")).toUpperCase();
  }

  function csv(filename, rows) {
    const body = rows.map((r) => r.map((c) => {
      const v = c == null ? "" : String(c);
      return /[",\n]/.test(v) ? '"' + v.replace(/"/g, '""') + '"' : v;
    }).join(",")).join("\n");
    const blob = new Blob(["\ufeff" + body], { type: "text/csv;charset=utf-8" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = filename;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  }

  function debounce(fn, ms) {
    let h;
    return function () {
      const args = arguments;
      clearTimeout(h);
      h = setTimeout(() => fn.apply(null, args), ms || 300);
    };
  }

  function deviceTarget(devices, requested) {
    if (requested == null || requested === "") return devices[0];
    return devices.find(d => d.mac.toUpperCase() === requested.toUpperCase());
  }

  const hasHan = value => /\p{Script=Han}/u.test(String(value || ""));
  const regionNames = new Intl.DisplayNames(["en-US"], { type: "region", fallback: "none" });
  const placeNames = new Map(Object.entries({
    "上海": "Shanghai", "北京": "Beijing", "天津": "Tianjin", "重庆": "Chongqing",
    "广州": "Guangzhou", "深圳": "Shenzhen", "杭州": "Hangzhou", "南京": "Nanjing",
    "苏州": "Suzhou", "成都": "Chengdu", "武汉": "Wuhan", "西安": "Xi'an",
    "长沙": "Changsha", "郑州": "Zhengzhou", "青岛": "Qingdao", "济南": "Jinan",
    "宁波": "Ningbo", "厦门": "Xiamen", "福州": "Fuzhou", "香港": "Hong Kong",
    "澳门": "Macao", "台北": "Taipei", "纽约": "New York", "洛杉矶": "Los Angeles",
    "旧金山": "San Francisco", "芝加哥": "Chicago", "西雅图": "Seattle",
    "休斯敦": "Houston", "休斯顿": "Houston", "波士顿": "Boston",
    "伦敦": "London", "东京": "Tokyo", "首尔": "Seoul", "新加坡": "Singapore",
  }));
  function locationName(location = {}, city = location.city) {
    if (!city || !hasHan(city)) return city || "";
    const known = placeNames.get(String(city).trim().replace(/(?:特别行政区|市)$/, ""));
    if (known) return known;
    const code = String(location.cc || "").toUpperCase();
    return (/^[A-Z]{2}$/.test(code) && regionNames.of(code)) || "Configured location";
  }

  function timerLabel(label) {
    if (label === "专注") return "Focus";
    if (label === "倒计时") return "Timer";
    return label || "";
  }

  function placementEditor(device) {
    return `<details class="placement-editor"><summary aria-label="Edit placement note">${esc(device.placement_note || "Add placement note")}</summary>
      <form><label>Placement note<input type="text" name="placement" maxlength="80" placeholder="e.g. Home office"
        value="${esc(device.placement_note || "")}"></label><button class="btn btn-primary btn-sm">Save placement</button></form></details>`;
  }

  function bindPlacement(editor, device, endpoint, account, saved) {
    const form = editor.querySelector("form"), input = form.elements.placement;
    form.addEventListener("submit", async e => {
      e.preventDefault();
      if (input.disabled) return;
      const note = input.value.trim();
      input.disabled = form.querySelector("button").disabled = true;
      try {
        const result = await api(endpoint, { method: "POST", body: { account, device_id: device.id,
          placement_note: note, expected_note: device.placement_note || "" } });
        device.placement_note = input.value = result.placement_note;
        editor.querySelector("summary").textContent = result.placement_note || "Add placement note";
        editor.open = false;
        if (editor.isConnected) {
          if (saved) saved();
          editor.querySelector("summary").focus();
          toast(note ? "Placement note saved." : "Placement note cleared.");
        }
      } catch (err) { if (editor.isConnected) toast(err.message, true); }
      finally { input.disabled = form.querySelector("button").disabled = false; }
    });
  }

  g.UI = { $, $$, api, toast, esc, ago, date, dt, num, initials, csv, debounce, deviceTarget,
    placementEditor, bindPlacement, hasHan, locationName, timerLabel };
})(window);
