/* 买家后台 · 逻辑 */
(function () {
  const { $, $$, api, toast, esc, ago, date, dt, num, debounce } = window.UI;

  const TITLES = {
    device: ["设备概览", "屏幕现在显示什么，一目了然。"],
    display: ["显示与表盘", "安排小屏的展示顺序，选择时钟表盘和亮度。"],
    content: ["内容", "待办、闹钟与倒计时。"],
    prefs: ["偏好设置", "语言、时间制、时区与涨跌配色。"],
    chime: ["报时与提醒", "整点报时音色可挑，美国灾害预警在这里看。"],
    profile: ["个人资料", "我们用它联系你，也会出现在发票上。"],
    security: ["安全与登录", "看看谁在用这个账号登录。"],
    plan: ["套餐与用量", "本周期用了多少、还剩多少。"],
    feedback: ["反馈与工单", "遇到问题或想要新功能，直接提。"],
    help: ["帮助中心", "最常见的几个问题。"],
  };

  const state = {
    view: "device",
    accountId: null,
    mac: null,
    me: null,
    dev: null,       // /api/v1/admin/state
    i18n: null,
  };

  function localParts() {
    const d0 = state.dev;
    if (!d0) return { year: 2026, month: 1, day: 1, hour: 0, minute: 0, second: 0, weekday: 0 };
    const off = (d0.location && d0.location.utc_offset) || 0;
    const ms = (d0.server_time || 0) * 1000 + (performance.now() - state.devReceivedAt) + off * 1000;
    const d = new Date(ms);
    return {
      year: d.getUTCFullYear(), month: d.getUTCMonth() + 1, day: d.getUTCDate(),
      hour: d.getUTCHours(), minute: d.getUTCMinutes(), second: d.getUTCSeconds(),
      weekday: (d.getUTCDay() + 6) % 7,
    };
  }

  const pageName = (k) => ((state.i18n && state.i18n.web && state.i18n.web["page_" + k]) || k);
  const PAGE_GROUPS = [
    ["日常", ["clock", "weather", "calendar"]],
    ["效率", ["todo", "timer"]],
    ["专业", ["agent", "market"]],
  ];
  const savedPages = (d) => window.Preview.displayOrder(d?.pages);
  function visiblePage(d) {
    const order = savedPages(d);
    return order.includes(d?.pages?.current) ? d.pages.current : order[0];
  }

  function reportedPage(d) {
    const page = d?.device?.page;
    if (d?.device_online && d.device?.page_layout && savedPages(d).includes(page)) return page;
    return visiblePage(d);
  }

  function updatePageButtons(box, d) {
    if (!box) return;
    const order = savedPages(d);
    const signature = order.map(p => p + ":" + pageName(p)).join(",");
    if (box.dataset.order !== signature) {
      box.dataset.order = signature;
      box.innerHTML = order.map(p => `<button type="button" class="chip" data-p="${p}">${esc(pageName(p))}</button>`).join("");
    }
    const current = visiblePage(d);
    box.querySelectorAll("[data-p]").forEach(b => {
      const active = b.dataset.p === current;
      b.classList.toggle("on", active);
      b.setAttribute("aria-pressed", String(active));
    });
  }


  /* ---------------- 数据 ---------------- */
  function deviceOptionLabel(d) {
    return [d.name, d.placement_note, d.mac].filter(Boolean).join(" · ");
  }

  async function loadAccount(version = routeVersion) {
    const me = await api("/api/v1/portal/me?account=" + state.accountId);
    if (version !== routeVersion) return;
    state.me = me;
    const devices = me.devices || [];
    const requested = new URLSearchParams(location.search).get("mac");
    const selected = window.UI.deviceTarget(devices, state.mac || requested);
    const nextMac = selected ? selected.mac : null;
    if (nextMac !== state.mac) {
      state.dev = null;
      layoutDraft = layoutBase = null;
      layoutNotice = "";
    }
    state.mac = nextMac;
    const picker = $("#targetDevice");
    picker.replaceChildren(...devices.map((d) => new Option(deviceOptionLabel(d), d.mac)));
    if (devices.length && !selected) picker.prepend(new Option("请选择设备", ""));
    picker.value = state.mac || "";
    picker.hidden = devices.length < 2 && !(devices.length && !selected);

    if (me.name) document.title = me.name + " 的屏幕 · 小屏";
  }

  let nextRead = 0, appliedRead = 0;
  async function loadDevice() {
    const read = ++nextRead, mac = state.mac;
    if (!mac) {
      state.dev = null;
      $("#devDot").className = "dot off";
      $("#devText").textContent = state.me?.devices?.length ? "请选择设备" : "尚未绑定";
      return;
    }
    const device = await api("/api/v1/admin/state?mac=" + encodeURIComponent(mac));
    const receivedAt = performance.now();
    const translations = state.i18n && state.dev?.locale === device.locale ? state.i18n :
      await api("/api/v1/i18n?locale=" + encodeURIComponent(device.locale || "zh-CN"));
    if (mac !== state.mac || read < appliedRead) return;
    appliedRead = read;
    state.dev = device;
    state.devReceivedAt = receivedAt;
    state.i18n = translations;
    const on = !!state.dev.device_online;
    $("#devDot").className = "dot " + (on ? "on" : "off");
    $("#devText").textContent = on ? "设备在线" : "设备离线";
    paintOverviewConnection(on);
  }

  async function post(url, body) {
    if (!state.mac) throw new Error("请先选择设备");
    const d = await api(url + "?mac=" + encodeURIComponent(state.mac), { method: "POST", body: body || {} });
    try {
      await loadDevice();
    } catch (e) {
      throw new Error("操作已提交，读取最新状态失败 · " + e.message);
    }
    return d;
  }

  function showError(err) {
    toast(err.message || "操作失败", true);
  }

  /* ---------------- 设备概览 ---------------- */
  function wifiGuide() {
    return `<details class="setup-help"><summary>用手机连接小屏 Wi-Fi</summary>
      <ol><li>用 USB-C 给小屏供电。已配网的设备长按触摸区约 3 秒，可重新进入配网。</li>
        <li>在手机 Wi-Fi 设置里选择小屏显示的热点名，输入屏上的热点密码。</li>
        <li>打开配网页。手机没有自动弹出时，在浏览器访问小屏显示的地址。</li>
        <li>选择家里的 2.4 GHz Wi-Fi，输入家里的 Wi-Fi 密码并保存。小屏重启后可只接电源使用。</li></ol>
    </details>`;
  }

  function renderBind(me) {
    $("#title").textContent = "绑定你的屏幕";
    $("#subtitle").textContent = "输入随设备提供的 6 位绑定码。";
    $("#view").innerHTML = `
      <form id="bindForm" class="card bind-card">
        <label class="field"><span class="field-label">绑定码</span>
          <input type="text" id="bindCode" class="bind-code" placeholder="例如 K7QP2M" maxlength="6"
                 autocomplete="off" autocapitalize="characters" spellcheck="false" pattern="[A-Za-z0-9]{6}" required>
        </label>
        <label class="field" style="margin-top:10px"><span class="field-label">给这块屏起个名字（可选）</span>
          <input type="text" id="bindName" placeholder="例如 前台柜台的屏">
        </label>
        <div class="actions-row" style="margin-top:14px">
          <button type="submit" class="btn btn-primary" id="bindGo">绑定设备</button>
          ${me.devices?.length ? '<button type="button" class="btn btn-quiet" id="bindBack">返回设备概览</button>' : ""}
        </div>
        <p id="bindStatus" class="bind-status" role="status"></p>
        <details class="setup-help"><summary>找不到绑定码？</summary><p>请向商家提供设备标签上的 MAC 地址，领取绑定码。</p></details>
        ${wifiGuide()}
      </form>`;

    const submit = $("#bindGo");
    $("#bindForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      if (submit.disabled) return;
      const code = ($("#bindCode").value || "").trim().toUpperCase();
      $("#bindStatus").textContent = "";
      submit.disabled = true;
      try {
        const result = await api("/api/v1/portal/bind", {
          method: "POST", body: { code, name: $("#bindName").value.trim() },
        });
        toast("绑定成功");
        const url = new URL(location.href);
        url.searchParams.set("mac", result.device.mac);
        url.hash = "device";
        location.href = url.toString();
      } catch (e) {
        const status = $("#bindStatus");
        if (status && submit.isConnected) status.textContent = e.message;
        submit.disabled = false;
      }
    });
    $("#bindCode").addEventListener("input", (e) => { e.target.value = e.target.value.toUpperCase(); });
    $("#bindBack")?.addEventListener("click", route);
  }

  function paintOverviewConnection(online) {
    const label = $("#overviewConnection");
    if (!label) return;
    const text = online ? "在线" : "离线";
    label.textContent = text;
    $("#overviewDot").className = "dot " + (online ? "on" : "off");
    const badge = $("#overviewBadge");
    badge.className = "badge " + (online ? "ok" : "muted");
    badge.textContent = text;
    $("#setupOffline").hidden = online;
  }

  function renderDevice() {
    if (state.view !== "device") return;
    const me = state.me || {};
    if (!(me.devices && me.devices.length)) { renderBind(me); return; }
    const d = state.dev || {};
    const dev = d.device || {};
    const bound = me.devices.find((item) => item.mac === state.mac);
    if (!bound) return;
    const mac = dev.mac || bound.mac || "—";
    const rssi = dev.rssi || bound.rssi || 0;
    const cur = reportedPage(d);
    const face = (d.faces || []).find((f) => f.id === d.face);

    $("#view").innerHTML = `
      <div class="device-grid">
        <div class="stage-card">
          <div class="stage"><canvas id="cv" width="240" height="240"></canvas></div>
          <div class="stage-meta">
            <span class="pg">${esc(pageName(cur))}</span>
            <span class="st"><span id="overviewDot" class="dot"></span><span id="overviewConnection"></span> · <span id="overviewFirmware">${esc((dev.fw || "—").replace("tfx1-", "v"))}</span></span>
          </div>
          <div class="quick" id="quick" role="group" aria-label="快捷切页"></div>
          <a class="btn btn-quiet btn-sm" href="#display">管理展示页</a>
        </div>

        <div>
          <div class="card">
            <div class="card-head"><div><h2>这台设备</h2><p>${esc(dev.name || "我的屏幕")}</p></div>
              <span id="overviewBadge" class="badge"></span>
            </div>
            <p id="setupOffline" class="offline-note" hidden>设备尚未连接后台。请确认小屏已通电，并按下方步骤连接 Wi-Fi。</p>
            <div class="kv">
              <div class="kv-row"><span class="k">设备名称</span><span class="v">${esc(bound.name || "我的屏幕")}</span></div>
              <div class="kv-row"><span class="k">摆放位置</span>${window.UI.placementEditor(bound)}</div>
              <div class="kv-row"><span class="k">MAC</span><span class="v mono">${esc(mac)}</span></div>
              <div class="kv-row"><span class="k">信号</span><span class="v">${rssi ? rssi + " dBm" : "—"}</span></div>
              <div class="kv-row"><span class="k">当前表盘</span><span class="v">${esc(face ? face.name : "—")}</span></div>
            </div>
            <div class="actions-row" style="margin-top:12px">
              <button class="btn btn-quiet btn-sm" id="btnRefresh">刷新画面</button>
              <button class="btn btn-quiet btn-sm" id="btnSelftest">屏幕自检</button>
              <button class="btn btn-quiet btn-sm" id="bindAnother">绑定另一台</button>
              <button class="btn btn-quiet btn-sm" id="btnReboot">重启设备</button>
            </div>
            ${wifiGuide()}
          </div>

          <section class="card">
            <div class="card-head"><h2>固件更新</h2></div>
            <div id="deviceFirmware"></div>
          </section>

          <div class="card">
            <div class="card-head"><div><h2>今天</h2><p>待办、倒计时、下一个闹钟</p></div></div>
            <div class="kv" id="todayKv"></div>
          </div>

          <div class="card">
            <div class="card-head"><div><h2>需要帮忙？</h2><p>常见问题直接看帮助中心，复杂的提工单</p></div></div>
            <div class="actions-row">
              <button class="btn btn-quiet btn-sm" onclick="location.hash='#help'">帮助中心</button>
              <button class="btn btn-quiet btn-sm" onclick="location.hash='#feedback'">提交反馈</button>
              <button class="btn btn-quiet btn-sm" onclick="location.hash='#plan'">查看套餐</button>
            </div>
          </div>
        </div>
      </div>`;

    window.UI.bindPlacement($("#view .placement-editor"), bound, "/api/v1/portal/devices/placement", me.id, () => {
      const option = Array.from($("#targetDevice").options).find(o => o.value === bound.mac);
      if (option) option.textContent = deviceOptionLabel(bound);
    });
    paintOverviewConnection(!!d.device_online);
    window.FirmwarePanel.mount($("#deviceFirmware"), { mac: state.mac, name: bound.name, current: dev.fw || bound.fw });
    drawPreview();
    updatePageButtons($("#quick"), d);
    $("#quick").addEventListener("click", (e) => {
      const b = e.target.closest("[data-p]");
      if (!b) return;
      post("/api/v1/admin/page", { page: b.dataset.p })
        .then(() => { toast("已切到 " + pageName(b.dataset.p)); renderDevice(); })
        .catch((err) => toast("切换失败 · " + err.message, true));
    });
    $("#btnRefresh").addEventListener("click", () => { drawPreview(); toast("已刷新"); });
    $("#btnSelftest").addEventListener("click", () => {
      post("/api/v1/admin/command", { cmd: "SELFTEST" }).then(() => toast("自检已触发，看屏幕 8 秒")).catch(showError);
    });
    $("#bindAnother").addEventListener("click", () => renderBind(me));
    $("#btnReboot").addEventListener("click", () => {
      if (!confirm("重启设备？大约需要 5 秒，设置不会丢。")) return;
      post("/api/v1/admin/command", { cmd: "REBOOT" }).then(() => toast("已下发重启")).catch(showError);
    });

    const todos = (d.todos || []).filter((x) => !x.done).length;
    const timers = d.timers || [];
    const tm = timers.length ? timers[timers.length - 1] : null;
    let timerTxt = "未开始";
    if (tm) {
      const r = Math.max(0, tm.live_remain != null ? tm.live_remain : tm.remain_sec);
      timerTxt = String(Math.floor(r / 60)).padStart(2, "0") + ":" + String(r % 60).padStart(2, "0");
    }
    $("#todayKv").innerHTML = `
      <div class="kv-row"><span class="k">未完成待办</span><span class="v">${todos} 项</span></div>
      <div class="kv-row"><span class="k">倒计时</span><span class="v">${timerTxt}</span></div>
      <div class="kv-row"><span class="k">下一项提醒</span><span class="v" id="nextReminder">${esc(nextDescription(d))}</span></div>`;
  }

  function drawPreview() {
    const cv = $("#cv");
    if (!cv || !state.dev || !state.i18n) return;
    const elapsed = Math.floor((performance.now() - state.devReceivedAt) / 1000);
    const st = Object.assign({}, state.dev, { local: localParts(), server_time: state.dev.server_time + elapsed });
    st.pages = { ...st.pages, current: reportedPage(st) };
    if (st.alert_playback) {
      const age = performance.now() - state.devReceivedAt;
      st.alert_playback = age < 6000 ? { ...st.alert_playback, elapsed_ms: st.alert_playback.elapsed_ms + age } : null;
    }
    try { window.Preview.draw(cv, st, state.i18n.device); } catch (e) { /* ignore */ }
  }

  /* ---------------- 显示与表盘 ---------------- */
  let layoutDraft = null;
  let layoutBase = null;
  let savingLayout = false;
  let layoutNotice = "";

  function paintPageEditor() {
    const editor = $("#pageLayoutEditor");
    if (!editor) return;
    const saved = savedPages(state.dev);
    const order = layoutDraft || saved;
    const dirty = order.join() !== saved.join();
    const supported = state.dev.device?.page_layout === true;
    const signature = [order, saved, savingLayout, supported, layoutNotice].join("|");
    if (editor.dataset.signature === signature) return;
    editor.dataset.signature = signature;
    const focused = editor.contains(document.activeElement) ? document.activeElement.dataset : {};
    const controls = (id, action, name, disabled) =>
      `<button type="button" class="layout-action" data-layout-action="${action}" data-page="${id}"
        aria-label="${esc(name + " " + pageName(id))}" ${disabled || savingLayout ? "disabled" : ""}>${name}</button>`;
    $("#pageOrder").innerHTML = order.map((id, i) => `<li>
      <span class="layout-rank" aria-hidden="true">${i + 1}</span>
      <span class="layout-name">${esc(pageName(id))}${i === 0 ? ' <span class="layout-home">首页</span>' : ""}</span>
      <span class="layout-actions">${controls(id, "up", "上移", i === 0)}${controls(id, "down", "下移", i === order.length - 1)}${controls(id, "remove", "移除", order.length === 1)}</span>
    </li>`).join("");
    $("#pageCatalog").innerHTML = PAGE_GROUPS.map(([name, pages]) => `<fieldset><legend>${name}</legend>
      <div class="layout-options">${pages.map(id => `<label><input type="checkbox" data-layout-action="toggle" data-page="${id}"
        ${order.includes(id) ? "checked" : ""} ${savingLayout || (order.length === 1 && id === order[0]) ? "disabled" : ""}>
        ${esc(pageName(id))}</label>`).join("")}</div></fieldset>`).join("");
    $("#savePages").disabled = !dirty || savingLayout;
    $("#savePages").textContent = savingLayout ? "正在保存…" : "保存展示页";
    $("#reloadPages").hidden = !layoutDraft;
    $("#reloadPages").disabled = savingLayout;
    $("#layoutCapability").hidden = supported;
    const stale = layoutBase && saved.join() !== layoutBase.join();
    $("#layoutStatus").textContent = layoutNotice || (stale ? "其他设备已更新展示页。放弃草稿并重载后可继续编辑。" : dirty ? "有未保存的更改" : "");
    if (focused.layoutAction) {
      editor.querySelector(`[data-layout-action="${focused.layoutAction}"][data-page="${focused.page}"]:enabled`)?.focus();
    }
  }

  function editPageLayout(action, id) {
    if (savingLayout) return;
    const order = [...(layoutDraft || savedPages(state.dev))];
    const index = order.indexOf(id);
    let focusPage = id;
    if (action === "toggle" && index < 0) order.push(id);
    else if (action === "toggle" || action === "remove") {
      if (index < 0 || order.length < 2) return;
      order.splice(index, 1);
      if (action === "remove") focusPage = order[Math.min(index, order.length - 1)];
    } else {
      const target = index + (action === "up" ? -1 : 1);
      if (index < 0 || target < 0 || target >= order.length) return;
      [order[index], order[target]] = [order[target], order[index]];
    }
    const saved = savedPages(state.dev);
    if (!layoutBase) layoutBase = [...saved];
    if (order.join() === layoutBase.join() || order.join() === saved.join()) {
      layoutDraft = layoutBase = null;
    } else {
      layoutDraft = order;
    }
    layoutNotice = "";
    paintPageEditor();
    const editor = $("#pageLayoutEditor");
    const next = editor.querySelector(`[data-page="${focusPage}"][data-layout-action="${action}"]:enabled`) ||
      editor.querySelector(`[data-page="${focusPage}"]:enabled`) || editor.querySelector("#savePages:enabled");
    next?.focus();
  }

  async function savePageLayout() {
    if (!layoutDraft || savingLayout) return;
    const order = [...layoutDraft];
    const mac = state.mac;
    savingLayout = true;
    layoutNotice = "";
    paintPageEditor();
    try {
      const result = await api("/api/v1/admin/pages?mac=" + encodeURIComponent(mac),
        { method: "POST", body: { display_order: order, expected_order: layoutBase } });
      if (state.mac !== mac) return;
      // A poll sent before the save must not overwrite the confirmed configuration.
      appliedRead = ++nextRead;
      state.dev.pages = { ...state.dev.pages, ...result.pages, display_order: result.pages?.display_order || order };
      state.dev.pages.current = visiblePage(state.dev);
      layoutDraft = layoutBase = null;
      layoutNotice = "展示页已保存";
      try { await loadDevice(); }
      catch (_) { layoutNotice = "展示页已保存，等待刷新设备状态"; }
    } catch (e) {
      layoutNotice = "保存失败，草稿已保留 · " + e.message;
    } finally {
      savingLayout = false;
      if (state.view === "display" && state.mac === mac && $("#pageLayoutEditor")) {
        paintPageEditor();
        updatePageButtons($("#pg"), state.dev);
        $("#clockFaces").hidden = !savedPages(state.dev).includes("clock");
      }
    }
  }

  function renderDisplay() {
    if (state.view !== "display") return;
    const d = state.dev || {};
    const s = d.settings || {};
    const faces = d.faces || [];

    $("#view").innerHTML = `
      <section class="card" id="pageLayoutEditor" aria-labelledby="layoutTitle">
        <div class="card-head"><div><h2 id="layoutTitle">我的展示页</h2><p>第一页是首页，轻触小屏按顺序翻页。至少保留一页。</p></div></div>
        <div class="layout-editor">
          <div><h3 class="layout-heading" id="pageOrderTitle">展示顺序</h3>
            <ol class="layout-order" id="pageOrder" aria-labelledby="pageOrderTitle"></ol></div>
          <div><h3 class="layout-heading">选择页面</h3><div id="pageCatalog"></div></div>
        </div>
        <div class="layout-footer"><button id="savePages" type="button" class="btn btn-primary">保存展示页</button>
          <button id="reloadPages" type="button" class="btn btn-quiet" hidden>放弃草稿并重载</button>
          <span id="layoutStatus" role="status" aria-live="polite"></span></div>
        <p id="layoutCapability" class="fine">当前设备尚未报告自定义展示页能力。可以先保存，固件升级并连接后会同步到小屏。</p>
      </section>
      <div class="card">
        <div class="card-head"><div><h2>切换页面</h2><p>立即跳到已保存的展示页</p></div></div>
        <div class="quick" id="pg" role="group" aria-label="切换页面"></div>
      </div>
      <div class="card" id="clockFaces">
        <div class="card-head"><div><h2>时钟表盘</h2><p>选择时钟页的外观</p></div></div>
        <div class="faces-grid" id="faces">
          ${faces.map((f) => `<button class="face-tile ${f.id === d.face ? "on" : ""}" data-f="${f.id}" aria-pressed="${f.id === d.face}">
            <canvas aria-hidden="true" width="240" height="240"></canvas><span>${esc(f.name)}</span></button>`).join("")}
        </div>
      </div>

      <div class="card">
        <div class="pref-row">
          <div><div class="lbl">亮度</div><div class="sub">白天 60% 左右比较舒服</div></div>
          <div style="display:flex;align-items:center;gap:10px">
            <input type="range" id="bright" aria-label="屏幕亮度" min="5" max="100" value="${s.brightness || 60}" style="width:180px">
            <span class="fine mono" id="brightVal" style="width:38px;text-align:right">${s.brightness || 60}%</span>
          </div>
        </div>
        <div class="pref-row">
          <div><div class="lbl">夜间调光</div><div class="sub">22:00 后自动降到 15%，不刺眼</div></div>
          <button class="switch" id="night" aria-label="夜间调光" role="switch" aria-checked="${s.night_mode ? "true" : "false"}"><span></span></button>
        </div>
      </div>`;

    paintPageEditor();
    $("#pageLayoutEditor").addEventListener("click", e => {
      const b = e.target.closest("button[data-layout-action]");
      if (b && !b.disabled) editPageLayout(b.dataset.layoutAction, b.dataset.page);
    });
    $("#pageCatalog").addEventListener("change", e => {
      if (e.target.matches("input[data-page]")) editPageLayout("toggle", e.target.dataset.page);
    });
    $("#savePages").addEventListener("click", savePageLayout);
    $("#reloadPages").addEventListener("click", async () => {
      if (savingLayout) return;
      savingLayout = true;
      layoutNotice = "正在读取最新展示页…";
      paintPageEditor();
      try {
        await loadDevice();
        layoutDraft = layoutBase = null;
        layoutNotice = "已载入最新展示页";
      } catch (e) {
        layoutNotice = "重载失败，草稿已保留 · " + e.message;
      } finally {
        savingLayout = false;
        if (state.view === "display" && $("#pageLayoutEditor")) {
          paintPageEditor();
          updatePageButtons($("#pg"), state.dev);
          $("#clockFaces").hidden = !savedPages(state.dev).includes("clock");
        }
      }
    });
    updatePageButtons($("#pg"), d);
    $("#pg").addEventListener("click", e => {
      const b = e.target.closest("[data-p]");
      if (b) post("/api/v1/admin/page", { page: b.dataset.p }).then(() => updatePageButtons($("#pg"), state.dev)).catch(showError);
    });
    $("#clockFaces").hidden = !savedPages(d).includes("clock");

    // 表盘缩略图
    const base = Object.assign({}, d, { alert_playback: null, alarm: null, alert: null, local: localParts(), pages: Object.assign({}, d.pages, { current: "clock" }) });
    $$("#faces .face-tile").forEach((el) => {
      const cv = el.querySelector("canvas");
      try { window.Preview.draw(cv, Object.assign({}, base, { face: el.dataset.f }), state.i18n.device); } catch (e) { /* ignore */ }
      el.addEventListener("click", () =>
        post("/api/v1/admin/face", { face: el.dataset.f })
          .then(() => { toast("已换表盘"); renderDisplay(); })
          .catch(showError));
    });

    const br = $("#bright");
    br.addEventListener("input", () => { $("#brightVal").textContent = br.value + "%"; });
    br.addEventListener("change", async () => {
      br.disabled = true;
      try {
        await post("/api/v1/admin/patch", { settings: { brightness: +br.value } });
      } catch (err) {
        br.value = state.dev.settings.brightness;
        if ($("#bright") === br) $("#brightVal").textContent = br.value + "%";
        showError(err);
      } finally { br.disabled = false; }
    });
    $("#night").addEventListener("click", () => {
      const on = $("#night").getAttribute("aria-checked") === "true";
      post("/api/v1/admin/patch", { settings: { night_mode: !on } }).then(renderDisplay).catch(showError);
    });

  }

  /* ---------------- 内容 ---------------- */
  const WEEKDAYS = ["一", "二", "三", "四", "五", "六", "日"];

  function deviceTime(utc, d) {
    const shifted = new Date((utc + (d.location?.utc_offset || 0)) * 1000);
    return shifted.toISOString().slice(11, 16);
  }

  function nextDescription(d) {
    const next = d.next_reminder;
    if (!next || !Number.isFinite(next.due)) return "暂无即将到来的提醒";
    const kind = {alarm: "闹钟", timer: "倒计时", focus: "专注"}[next.kind] || "提醒";
    const minutes = Math.max(0, Math.ceil((next.due - d.server_time) / 60));
    const hours = Math.floor(minutes / 60);
    let relative = minutes ? minutes + " 分钟后" : "即将到点";
    if (hours >= 24) relative = Math.floor(hours / 24) + " 天" + (hours % 24 ? " " + hours % 24 + " 小时" : "") + "后";
    else if (hours) relative = hours + " 小时" + (minutes % 60 ? " " + minutes % 60 + " 分钟" : "") + "后";
    return kind + " · " + deviceTime(next.due, d) + " · " + relative;
  }

  function alarmCard(d) {
    const alarms = d.alarms || [];
    return `<section class="card">
      <div class="card-head"><div><h2>闹钟</h2><p>按小屏当地时间响铃</p></div></div>
      <div class="kv">${alarms.map((a, i) => {
        const days = WEEKDAYS.filter((_, n) => (a.days || []).includes(n));
        return `<div class="alarm-row"><div><strong class="mono">${esc(a.time)}</strong> ${esc(a.label || "")}
          <div class="fine">${days.length === 0 || days.length === 7 ? "每天" : "周" + days.join("、")}</div></div>
          <button type="button" class="switch" data-alarm-toggle="${i}" role="switch" aria-label="${esc(a.time)} 闹钟" aria-checked="${!!a.enabled}"><span></span></button>
          <button type="button" class="btn btn-quiet btn-sm" data-alarm-remove="${i}">删除</button></div>`;
      }).join("")}</div>
      <form id="alarmForm">
        <div class="alarm-fields">
          <label class="field"><span class="field-label">时间</span><input id="alarmTime" type="time" required></label>
          <label class="field"><span class="field-label">提醒名称（可选）</span><input id="alarmLabel" maxlength="40" placeholder="例如 午休结束"></label>
        </div>
        <fieldset class="day-picker"><legend class="field-label">重复日期</legend>
          ${WEEKDAYS.map((s, i) => `<label><input type="checkbox" name="day" value="${i}" checked>周${s}</label>`).join("")}
        </fieldset>
        <button class="btn btn-primary btn-sm" type="submit">添加闹钟</button>
      </form>
      ${d.device?.reminders ? `<div class="pref-row"><div><div class="lbl">在小屏隐藏提醒名称</div><div class="sub">日历页仍显示下一项提醒的类型和时间</div></div>
        <button class="switch" id="hideLabels" role="switch" aria-label="在小屏隐藏提醒名称" aria-checked="${d.quiet?.hide_labels !== false}"><span></span></button></div>` : ""}
    </section>`;
  }

  function bindAlarms(d) {
    const form = $("#alarmForm");
    async function change(button, path, body) {
      button.disabled = true;
      try {
        await post("/api/v1/admin/" + path, body);
        if (form.isConnected) renderContent();
      } catch (err) { showError(err); }
      finally { button.disabled = false; }
    }
    form.onsubmit = (e) => {
      e.preventDefault();
      const days = $$("input[name=day]:checked", form).map(el => +el.value);
      if (!days.length) { toast("请选择至少一个重复日期", true); return; }
      change(form.querySelector("button"), "alarm", {action: "add", time: $("#alarmTime").value,
        days, label: $("#alarmLabel").value.trim(), enabled: true});
    };
    $$("[data-alarm-toggle]").forEach(button => button.onclick = () => {
      const a = d.alarms[+button.dataset.alarmToggle];
      change(button, "alarm", {action: "toggle", id: a.id, enabled: !a.enabled});
    });
    $$("[data-alarm-remove]").forEach(button => button.onclick = () => {
      const a = d.alarms[+button.dataset.alarmRemove];
      if (confirm("删除 " + a.time + " 的闹钟？")) change(button, "alarm", {action: "delete", id: a.id});
    });
    const privacy = $("#hideLabels");
    if (privacy) privacy.onclick = () => change(privacy, "quiet", {hide_labels: privacy.getAttribute("aria-checked") !== "true"});
  }

  function renderContent() {
    if (state.view !== "content") return;
    const d = state.dev || {};
    const todos = d.todos || [];
    const timers = d.timers || [];
    const tm = timers.length ? timers[timers.length - 1] : null;

    $("#view").innerHTML = `
      <div class="card">
        <div class="card-head"><div><h2>待办</h2><p>屏幕上最多显示 4 条</p></div></div>
        <div class="kv" id="todos">
          ${todos.length ? todos.map((t, i) => `
            <div class="kv-row">
              <span class="k" style="display:flex;align-items:center;gap:10px">
                <input type="checkbox" data-t="${i}" ${t.done ? "checked" : ""} style="width:16px;height:16px;accent-color:#0071e3">
                <span style="${t.done ? "text-decoration:line-through;color:#86868b" : ""}">${esc(t.text)}</span>
              </span>
            </div>`).join("") : `<div class="empty">还没有待办</div>`}
        </div>
        <div class="inline" style="margin-top:12px">
          <input type="text" id="newTodo" placeholder="加一件事，回车">
          <button class="btn btn-primary" id="addTodo">添加</button>
        </div>
      </div>

      <div class="card">
        <div class="card-head"><div><h2>倒计时</h2><p>${d.device?.reminders ? (d.device.local_reminders ? "已同步到小屏的计时可在断网时提醒。" : "当前由后台发送到点提醒。") + " 在小屏计时页按住约 1 秒再松开，可启动或暂停 25 分钟专注。" : "按设备设置在结束时提醒。"}</p></div></div>
        <div style="display:flex;align-items:baseline;gap:10px;margin-bottom:12px">
          <span class="big-time" id="tmVal">00:00</span>
          <span class="fine">${tm && tm.running ? "进行中" : tm ? "已暂停" : "未开始"}</span>
        </div>
        <div class="quick" id="tmPreset">
          ${[5, 15, 25, 45].map((m) => `<button class="chip" data-m="${m}">${m} 分钟</button>`).join("")}
        </div>
        <div class="actions-row" style="margin-top:12px">
          <button class="btn btn-quiet btn-sm" id="tmPause">暂停</button>
          <button class="btn btn-quiet btn-sm" id="tmResume">继续</button>
          <button class="btn btn-quiet btn-sm" id="tmReset">重置</button>
        </div>
      </div>
      ${alarmCard(d)}`;

    bindAlarms(d);
    $$("#todos [data-t]").forEach((cb) => cb.addEventListener("change", () => {
      const next = todos.map((t, i) => (i === +cb.dataset.t ? Object.assign({}, t, { done: cb.checked }) : t));
      post("/api/v1/admin/todos", { todos: next }).then(renderContent).catch((err) => { cb.checked = !cb.checked; showError(err); });
    }));
    const add = () => {
      const v = $("#newTodo").value.trim();
      if (!v) return;
      const next = todos.concat([{ id: Date.now() % 100000, text: v, done: false }]);
      post("/api/v1/admin/todos", { todos: next }).then(() => { toast("已添加"); renderContent(); }).catch(showError);
    };
    $("#addTodo").addEventListener("click", add);
    $("#newTodo").addEventListener("keydown", (e) => { if (e.key === "Enter") add(); });

    $$("#tmPreset [data-m]").forEach((b) => b.addEventListener("click", () =>
      post("/api/v1/admin/timer", { action: "start", total_sec: +b.dataset.m * 60, label: "专注" })
        .then(() => { toast("开始 " + b.dataset.m + " 分钟"); renderContent(); }).catch(showError)));
    $("#tmPause").addEventListener("click", () => post("/api/v1/admin/timer", { action: "pause" }).then(renderContent).catch(showError));
    $("#tmResume").addEventListener("click", () => post("/api/v1/admin/timer", { action: "resume" }).then(renderContent).catch(showError));
    $("#tmReset").addEventListener("click", () => post("/api/v1/admin/timer", { action: "reset" }).then(renderContent).catch(showError));

    if (tm) {
      const r = Math.max(0, tm.live_remain != null ? tm.live_remain : tm.remain_sec);
      $("#tmVal").textContent = String(Math.floor(r / 60)).padStart(2, "0") + ":" + String(r % 60).padStart(2, "0");
    }
  }

  /* ---------------- 偏好 ---------------- */
  function renderPrefs() {
    if (state.view !== "prefs") return;
    const d = state.dev || {};
    const s = d.settings || {};
    const loc = d.location || {};
    const seg = (id, items, cur) => `<div class="seg" id="${id}">${items.map((i) =>
      `<button data-k="${i[0]}" class="${i[0] === cur ? "on" : ""}">${esc(i[1])}</button>`).join("")}</div>`;

    $("#view").innerHTML = `
      <div class="card">
        <div class="pref-row">
          <div><div class="lbl">小屏语言</div><div class="sub">用于小屏的菜单和内容标签</div></div>
          ${seg("lang", [["zh-CN", "中文"], ["en-US", "English"]], d.locale)}
        </div>
        <div class="pref-row">
          <div><div class="lbl">时间制</div><div class="sub">12 小时制适合美国客户</div></div>
          ${seg("time", [["24h", "24 小时"], ["12h", "12 小时"]], d.time_format || "24h")}
        </div>
        <div class="pref-row">
          <div><div class="lbl">涨跌配色</div><div class="sub">绿涨红跌 / 红涨绿跌</div></div>
          ${seg("scheme", [["us", "绿涨红跌"], ["cn", "红涨绿跌"]], s.color_scheme || "us")}
        </div>
        <div class="pref-row" style="display:block">
          <div class="lbl">时区与城市</div>
          <div class="sub" style="margin:4px 0 8px">当前：${esc(loc.city || "—")} · ${esc(d.offset_label || "")}</div>
          <div class="inline">
            <input type="text" id="city" placeholder="输入城市，如 New York">
            <button class="btn btn-primary" id="cityGo">应用</button>
          </div>
          <p class="fine" style="margin-top:8px">闹钟、日历和行情时间都按这个时区走。</p>
        </div>
      </div>`;

    const bind = (id, fn) => $$("#" + id + " button").forEach((b) => b.addEventListener("click", () => fn(b.dataset.k)));
    bind("lang", (k) => post("/api/v1/admin/locale", { locale: k }).then(renderPrefs).catch(showError));
    bind("time", (k) => post("/api/v1/admin/patch", { time_format: k }).then(renderPrefs).catch(showError));
    bind("scheme", (k) => post("/api/v1/admin/patch", { settings: { color_scheme: k } }).then(renderPrefs).catch(showError));
    $("#cityGo").addEventListener("click", () => {
      const v = $("#city").value.trim();
      if (!v) return;
      post("/api/v1/admin/location", { city: v })
        .then((r) => { toast((r.location && r.location.city) || v); })
        .then(renderPrefs).catch(showError);
    });
  }

  /* ---------------- 个人资料 ---------------- */
  /* ---------------- 报时与提醒 ---------------- */
  const PRESETS = [
    ["westminster", "Westminster", "伦敦大本钟旋律，最经典"],
    ["bigben", "Big Ben", "低音大钟，只听下数"],
    ["school", "School bell", "课间铃，上行四音"],
    ["digital", "Digital", "三连短促提示音，最不扰人"],
    ["marimba", "Marimba", "木琴琶音，适合卧室"],
  ];

  function updateAlertSummary() {
    const el = $("#alertSummary");
    if (!el || !state.dev) return;
    const { alert_region: region, alert_status: status, location: loc, alert } = state.dev;
    if (!region || !status) return;
    const preview = $("#alertPreview");
    if (preview) {
      preview.disabled = preview.dataset.sending === "yes" || !(alert && state.dev.device_online && state.dev.device?.speech);
      const diag = state.dev.device?.diag;
      const feedback = $("#alertPlayback");
      if (feedback && preview.dataset.delivery && diag?.speech_id === preview.dataset.delivery) {
        const messages = { dynamic_ok: "小屏已播完英文预警", dynamic_fallback: "语音下载失败，小屏已播放内置英文提醒", audio_error: "小屏播放失败", muted: "小屏已静音" };
        if (messages[diag.speech_result]) feedback.textContent = messages[diag.speech_result];
      }
    }
    const where = region.mode === "manual" ? [region.name, region.state].filter(Boolean).join(" · ") : [loc.city, loc.cc].filter(Boolean).join(" · ");
    const messages = { outside: "设备城市不在 NWS 覆盖范围，可手动选择美国地区", pending: "等待查询 NWS", error: "NWS 暂时不可用，稍后自动重试", ready: alert ? "有生效预警" : "暂无生效预警" };
    const rows = [["当前关注", where || "尚未定位"], ["状态", messages[status.state] || "等待查询 NWS"]];
    if (status.checked) rows.push(["上次成功查询", dt(status.checked)]);
    if (alert) rows.push([status.state === "error" ? "上次获取的预警" : "最高级别预警", alert.event + " · " + alert.severity + "（共 " + alert.count + " 条）"],
      ["影响地区", alert.area], ["摘要", alert.headline], ["预计结束", alert.ends]);
    const html = rows.filter(([, v]) => v).map(([k, v]) => `<div class="kv-row"><span class="k">${esc(k)}</span><span class="v">${esc(v)}</span></div>`).join("");
    if (html !== el.innerHTML) el.innerHTML = html;
  }

  let alertStates;
  function bindAlertRegion() {
    const pref = state.dev.alert_region || { mode: "auto" };
    const form = $("#alertForm"), mode = $("#alertMode"), area = $("#alertState"), scope = $("#alertScope"), county = $("#alertCounty");
    const note = $("#catalogNote"), retry = $("#retryCatalog"), save = $("#saveAlert"), refresh = $("#refreshAlert");
    const url = "/api/v1/admin/alert/counties?mac=" + encodeURIComponent(state.mac);
    let request = 0;
    mode.value = pref.mode;
    scope.value = pref.county ? "county" : "area";
    async function populate() {
      const seq = ++request;
      const manual = mode.value === "manual", byCounty = manual && scope.value === "county";
      $("#alertManual").hidden = !manual;
      $("#countyField").hidden = !byCounty;
      area.disabled = !manual;
      county.disabled = !byCounty;
      retry.hidden = true;
      note.textContent = "";
      save.disabled = manual;
      if (!manual) return;
      try {
        if (!area.options.length) {
          if (!alertStates) alertStates = (await api(url)).states;
          if (seq !== request || !form.isConnected) return;
          area.replaceChildren(new Option("选择州或特区", ""), ...Object.entries(alertStates).map(([k,v]) => new Option(v + " · " + k, k)));
          area.value = pref.state || "";
        }
        if (byCounty && area.value) {
          const selected = county.dataset.state === area.value ? county.value : area.value === pref.state ? pref.county : "";
          county.replaceChildren();
          note.textContent = "正在读取县目录…";
          const { counties } = await api(url + "&state=" + encodeURIComponent(area.value));
          if (seq !== request || !form.isConnected) return;
          county.dataset.state = area.value;
          county.replaceChildren(new Option("选择县或同级地区", ""), ...Object.entries(counties).map(([k,v]) => new Option(v + " · " + k, k)));
          county.value = selected || "";
          note.textContent = Object.keys(counties).length ? "" : "NWS 暂无该州的县目录，可选择全州。";
        }
        save.disabled = !area.value || (byCounty && !county.value);
      } catch (err) {
        if (seq !== request || !form.isConnected) return;
        note.textContent = err.message;
        retry.hidden = false;
      }
    }
    for (const input of [mode, area, scope]) input.onchange = populate;
    county.onchange = () => { save.disabled = !county.value; };
    retry.onclick = populate;
    form.onsubmit = async (event) => {
      event.preventDefault();
      const prefs = mode.value === "auto" ? { mode: "auto" } : { mode: "manual", state: area.value, county: scope.value === "county" ? county.value : "" };
      save.disabled = true;
      try {
        await post("/api/v1/admin/alert/region", prefs);
        if (form.isConnected) { updateAlertSummary(); toast("预警地区已保存"); }
      } catch (err) { showError(err); }
      finally { if (form.isConnected) save.disabled = false; }
    };
    refresh.onclick = async () => {
      refresh.disabled = true;
      try { await post("/api/v1/admin/alert/refresh", {}); updateAlertSummary(); }
      catch (err) { showError(err); }
      finally { refresh.disabled = false; }
    };
    populate();
  }

  function quietCard(d) {
    const q = d.quiet;
    if (!q) return "";
    const available = !!d.device?.reminders;
    return `<section class="card quiet-card">
      <div class="card-head"><div><h2>免打扰</h2>
        <p>${available ? "在设备当地时间段内静音。主动试听仍可播放。" : "小屏更新到 0.4.0 并重新连接后可设置。"}</p></div></div>
      ${available ? `<form id="quietForm">
        <label class="choice-line"><input type="checkbox" id="quietEnabled" ${q.enabled ? "checked" : ""}>每天定时静音</label>
        <div class="alarm-fields">
          <label class="field"><span class="field-label">开始</span><input id="quietStart" type="time" required value="${esc(q.start)}"></label>
          <label class="field"><span class="field-label">结束</span><input id="quietEnd" type="time" required value="${esc(q.end)}"></label>
        </div>
        <label class="choice-line"><input type="checkbox" id="quietSevere" ${q.allow_severe ? "checked" : ""}>允许严重或极端天气预警出声</label>
        <button type="submit" class="btn btn-primary btn-sm">保存免打扰</button>
      </form>
      <div class="pref-row"><div><div class="lbl">会议静音</div><div id="meetingStatus" class="sub" role="status"></div></div>
        <button class="btn btn-quiet btn-sm" type="button" id="meetingToggle"></button></div>` : ""}
    </section>`;
  }

  function updateMeeting() {
    const button = $("#meetingToggle");
    if (!button) return;
    const d = state.dev;
    const end = d.quiet?.meeting_until || 0;
    const active = end > d.server_time;
    $("#meetingStatus").textContent = active ? "静音至设备当地 " + deviceTime(end, d) : "临时静音 1 小时，到时自动结束";
    button.textContent = active ? "提前结束" : "静音 1 小时";
  }

  function bindQuiet() {
    const form = $("#quietForm");
    if (!form) return;
    const save = form.querySelector("button");
    form.onsubmit = async e => {
      e.preventDefault();
      const enabled = $("#quietEnabled").checked, start = $("#quietStart").value, end = $("#quietEnd").value;
      if (enabled && start === end) { toast("开始和结束时间需要不同", true); return; }
      save.disabled = true;
      try {
        await post("/api/v1/admin/quiet", {enabled, start, end, allow_severe: $("#quietSevere").checked});
        toast("已保存免打扰设置");
      } catch (err) { showError(err); }
      finally { save.disabled = false; }
    };
    const meeting = $("#meetingToggle");
    meeting.onclick = async () => {
      meeting.disabled = true;
      const now = state.dev.server_time + Math.floor((performance.now() - state.devReceivedAt) / 1000);
      const until = state.dev.quiet.meeting_until > now ? 0 : now + 3600;
      try { await post("/api/v1/admin/quiet", {meeting_until: until}); updateMeeting(); }
      catch (err) { showError(err); }
      finally { meeting.disabled = false; }
    };
    updateMeeting();
  }

  function renderChime() {
    if (state.view !== "chime") return;
    const d = state.dev || {};
    const ch = d.chime || { enabled: false, volume: 60, preset: "westminster" };
    const speech = !!d.device?.speech;
    const voiceMode = speech && ch.mode !== "tone";

    $("#view").innerHTML = `
      <div class="card">
        <div class="pref-row">
          <label for="playMode" class="lbl">小屏播放方式</label>
          <select id="playMode" ${speech ? "" : "disabled"} aria-label="小屏播放方式">
            <option value="voice" ${voiceMode ? "selected" : ""}>英文语音</option>
            <option value="tone" ${voiceMode ? "" : "selected"}>钟声与提示音</option>
          </select>
        </div>
        <div class="pref-row">
          <div><div class="lbl">整点报时</div><div class="sub">${voiceMode ? "按设备当地时间，用英文读出当前整点" : "按设备当地时间播放所选钟声"}</div></div>
          <button class="switch" id="chimeOn" aria-label="整点报时" role="switch" aria-checked="${ch.enabled ? "true" : "false"}"><span></span></button>
        </div>
        <div class="pref-row" style="display:${voiceMode ? "none" : "block"}">
          <div class="lbl">钟声音色</div>
          <div class="sub" style="margin:4px 0 10px">挑一个喜欢的，点右下的「试听」立刻听到</div>
          <div class="quick" id="presets" style="flex-wrap:wrap">
            ${PRESETS.map((p) => `<button class="chip ${p[0] === (ch.preset || "westminster") ? "on" : ""}" data-p="${p[0]}" title="${esc(p[2])}">${esc(p[1])}</button>`).join("")}
          </div>
          <p class="fine" style="margin-top:8px" id="presetHint">${esc((PRESETS.find((p) => p[0] === (ch.preset || "westminster")) || PRESETS[0])[2])}</p>
        </div>
        <div class="pref-row">
          <div><div class="lbl">音量</div><div class="sub">整点与预警试听的扬声器音量</div></div>
          <div style="display:flex;align-items:center;gap:10px">
            <input type="range" id="chimeVol" min="0" max="100" value="${ch.volume != null ? ch.volume : 60}" style="width:160px">
            <span class="fine mono" id="chimeVolVal" style="width:38px;text-align:right">${ch.volume != null ? ch.volume : 60}%</span>
          </div>
        </div>
        <div class="pref-row" style="border:0;padding-top:2px">
          <div><div class="sub">先听一下再决定，试听不影响开关</div></div>
          <button class="btn btn-quiet" id="chimeTest">试听</button>
        </div>
      </div>

      ${quietCard(d)}
      <div class="card" style="margin-top:14px">
        <div class="card-head">
          <div><h2>美国灾害预警</h2><p>选择这块屏幕关注的地区。预警来自美国国家气象局（NWS），设备时间和天气仍按设备城市显示。</p></div>
        </div>
        <form id="alertForm">
          <label class="field"><span class="field-label">预警地区</span>
            <select id="alertMode"><option value="auto">跟随设备城市</option><option value="manual">手动选择美国地区</option></select>
          </label>
          <div id="alertManual" hidden>
            <div class="inline" style="flex-wrap:wrap;margin:10px 0">
              <label class="field"><span class="field-label">州或特区</span><select id="alertState" required></select></label>
              <label class="field"><span class="field-label">接收范围</span><select id="alertScope"><option value="area">全州</option><option value="county">指定县</option></select></label>
              <div id="countyField" hidden><label class="field"><span class="field-label">县或同级地区</span><select id="alertCounty" required></select></label></div>
            </div>
            <span class="fine" id="catalogNote" role="status"></span>
            <button type="button" class="btn btn-quiet btn-sm" id="retryCatalog" hidden>重试目录</button>
          </div>
          <div class="actions-row" style="margin:12px 0">
            <button class="btn btn-primary" id="saveAlert">保存地区</button>
            <button type="button" class="btn btn-quiet" id="refreshAlert">刷新当前预警</button>
            <button type="button" class="btn btn-quiet" id="alertPreview" disabled>在小屏试听英文预警</button>
            <span class="fine" role="status" id="alertPlayback"></span>
          </div>
        </form>
        <div class="kv" id="alertSummary"></div>
      </div>`;

    bindQuiet();
    bindAlertRegion();
    updateAlertSummary();
    const playMode = $("#playMode");
    playMode.onchange = async () => {
      playMode.disabled = true;
      try {
        await post("/api/v1/admin/chime", { mode: playMode.value });
        if (playMode.isConnected) renderChime();
      } catch (err) { playMode.value = voiceMode ? "voice" : "tone"; showError(err); }
      finally { if (playMode.isConnected) playMode.disabled = !speech; }
    };
    const preview = $("#alertPreview"), feedback = $("#alertPlayback");
    preview.onclick = async () => {
      preview.dataset.sending = "yes";
      preview.dataset.delivery = "";
      preview.disabled = true;
      feedback.textContent = "正在准备英文语音…";
      try {
        const result = await post("/api/v1/admin/alert/preview", {});
        preview.dataset.delivery = result.id;
        feedback.textContent = "已发送，等待小屏播放";
      } catch (err) { feedback.textContent = err.message; }
      finally { preview.dataset.sending = ""; updateAlertSummary(); }
    };
    $("#chimeOn").addEventListener("click", () => {
      const on = $("#chimeOn").getAttribute("aria-checked") === "true";
      post("/api/v1/admin/chime", { enabled: !on })
        .then(() => toast(on ? "已关闭整点报时" : "已开启整点报时"))
        .then(renderChime).catch(showError);
    });
    $$("#presets .chip").forEach((b) => b.addEventListener("click", () => {
      const id = b.dataset.p;
      const hint = (PRESETS.find((p) => p[0] === id) || PRESETS[0])[2];
      post("/api/v1/admin/chime", { preset: id, test: true })
        .then(() => {
          $("#presetHint").textContent = hint;
          $$("#presets .chip").forEach((x) => x.classList.toggle("on", x === b));
          toast("已切换并试听");
        }).catch(showError);
    }));
    const vol = $("#chimeVol");
    vol.addEventListener("input", () => { $("#chimeVolVal").textContent = vol.value + "%"; });
    vol.addEventListener("change", async () => {
      vol.disabled = true;
      try {
        await post("/api/v1/admin/chime", { volume: +vol.value });
        toast("音量已更新");
      } catch (err) {
        vol.value = (state.dev.chime || ch).volume;
        if ($("#chimeVol") === vol) $("#chimeVolVal").textContent = vol.value + "%";
        showError(err);
      } finally { vol.disabled = false; }
    });
    $("#chimeTest").addEventListener("click", () =>
      post("/api/v1/admin/chime", { test: true }).then(() => toast("已发送试听")).catch(showError));
  }

  function renderProfile() {
    if (state.view !== "profile") return;
    const a = state.me || {};
    $("#view").innerHTML = `
      <div class="card">
        <div class="card-head"><div><h2>基本资料</h2><p>用于账单与售后联系</p></div></div>
        <div class="grid grid-2">
          <label class="field"><span class="field-label">姓名</span><input type="text" id="pName" value="${esc(a.name || "")}"></label>
          <label class="field"><span class="field-label">公司</span><input type="text" id="pCompany" value="${esc(a.company || "")}"></label>
          <label class="field"><span class="field-label">登录邮箱</span><input type="email" id="pEmail" readonly value="${esc(a.email || "")}"></label>
          <label class="field"><span class="field-label">账号 ID</span><input type="text" value="#${esc(a.id || "")}" disabled></label>
        </div>
        <div class="actions-row" style="margin-top:14px">
          <button class="btn btn-primary" id="pSave">保存资料</button>
        </div>
      </div>

      <div class="card">
        <div class="card-head"><div><h2>账单信息</h2><p>套餐与额度在「套餐与用量」里</p></div></div>
        <div class="kv">
          <div class="kv-row"><span class="k">当前套餐</span><span class="v">${esc(a.plan_label || a.plan || "—")}</span></div>
          <div class="kv-row"><span class="k">账号状态</span><span class="v">${esc(a.status === "active" ? "正常" : a.status === "trial" ? "试用中" : a.status || "—")}</span></div>
          <div class="kv-row"><span class="k">注册时间</span><span class="v">${date(a.created_at)}</span></div>
        </div>
      </div>`;

    $("#pSave").addEventListener("click", async () => {
      try {
        await api("/api/v1/portal/profile", {
          method: "POST",
          body: {
            account: state.accountId,
            name: $("#pName").value.trim(),
            company: $("#pCompany").value.trim(),
          },
        });
        await loadAccount();
        toast("资料已保存");
        renderProfile();
      } catch (e) { toast("保存失败 · " + e.message, true); }
    });
  }

  /* ---------------- 安全 ---------------- */
  function renderSecurity() {
    if (state.view !== "security") return;
    const a = state.me || {};
    const ss = a.sessions || [];
    $("#view").innerHTML = `
      <div class="card">
        <div class="card-head"><div><h2>登录记录</h2><p>发现不认识的设备就退出它</p></div></div>
        <div class="kv">
          ${ss.length ? ss.map((s) => `
            <div class="kv-row">
              <span class="k">${esc(s.region || "—")}<br><span class="mono" style="font-size:10.5px">${esc(s.ip)}</span></span>
              <span class="v">${esc(s.ua || "")}<br>
                <span class="fine">${ago(s.last_active)}${s.current ? " · 本次登录" : s.active ? "" : " · 已结束"}</span>
                ${s.current || !s.active ? "" : ` · <span class="link" data-revoke="${s.id}">退出</span>`}
              </span>
            </div>`).join("") : `<div class="empty">暂无记录</div>`}
        </div>
      </div>

      <div class="card">
        <div class="card-head"><div><h2>修改密码</h2><p>保存后其它设备上的登录会自动失效，需要用新密码重新登录</p></div></div>
        <form id="pwForm" style="display:grid;gap:12px;max-width:420px">
          <label class="field"><span class="field-label">当前密码</span>
            <input type="password" id="pwCur" autocomplete="current-password" required></label>
          <label class="field"><span class="field-label">新密码</span>
            <input type="password" id="pwNew" autocomplete="new-password" minlength="8" placeholder="至少 8 位" required></label>
          <label class="field"><span class="field-label">确认新密码</span>
            <input type="password" id="pwNew2" autocomplete="new-password" minlength="8" required></label>
          <div class="actions-row" style="align-items:center">
            <button class="btn btn-primary btn-sm" id="pwSave" type="submit">保存新密码</button>
            <span class="fine" id="pwMsg"></span>
          </div>
        </form>
        <div class="kv" style="margin-top:16px">
          <div class="kv-row"><span class="k">登录方式</span><span class="v">邮箱 + 密码</span></div>
          <div class="kv-row"><span class="k">两步验证</span><span class="v"><span class="badge muted">待实现</span></span></div>
        </div>
      </div>`;

    const pf = $("#pwForm");
    if (pf) pf.addEventListener("submit", async (e) => {
      e.preventDefault();
      const cur = $("#pwCur").value;
      const n1 = $("#pwNew").value;
      const n2 = $("#pwNew2").value;
      const msg = $("#pwMsg");
      const say = (t, bad) => { msg.textContent = t; msg.style.color = bad ? "#d70015" : "#1d7a3d"; };
      if (n1.length < 8) return say("新密码至少 8 位", true);
      if (n1 !== n2) return say("两次输入的新密码不一致", true);
      if (n1 === cur) return say("新密码不能与当前密码相同", true);
      const btn = $("#pwSave");
      btn.disabled = true;
      try {
        await api("/api/v1/auth/password", { method: "POST", body: { current: cur, password: n1 } });
        pf.reset();
        say("已更新，其它设备需重新登录");
        toast("密码已更新");
      } catch (err) {
        say(err.message || "更新失败", true);
      } finally { btn.disabled = false; }
    });

    $$("[data-revoke]").forEach((b) => b.addEventListener("click", async () => {
      try {
        await api("/api/v1/portal/sessions/revoke", {
          method: "POST", body: { account: state.accountId, session_id: +b.dataset.revoke },
        });
        await loadAccount();
        toast("已退出该会话");
        renderSecurity();
      } catch (e) { toast("操作失败", true); }
    }));
  }

  /* ---------------- 套餐 ---------------- */
  function renderPlan() {
    if (state.view !== "plan") return;
    const a = state.me || {};
    const used = a.used_minutes || 0;
    const quota = a.quota_minutes || 1;
    const pct = Math.min(100, Math.round(used / quota * 100));
    const usage = (a.usage || []).slice().reverse();
    const max = Math.max.apply(null, usage.map((u) => u.minutes).concat([1]));

    $("#view").innerHTML = `
      <div class="plan-hero">
        <h2>${esc(a.plan_label || a.plan || "试用")} 套餐</h2>
        <p>每 30 天为一个周期 · 超出后屏幕进入只读模式</p>
        <div class="row">
          <span class="num">${num(used)}<small>/ ${num(quota)} 分钟</small></span>
          <span style="font-size:12.5px;opacity:.7">已用 ${pct}%</span>
        </div>
        <div class="quota"><i style="width:${pct}%"></i></div>
      </div>

      <div class="card">
        <div class="card-head"><div><h2>近 14 天用量</h2><p>屏幕点亮时长</p></div></div>
        <div class="bars" style="height:96px">
          ${usage.map((u) => `<div class="bar" title="${u.day} · ${u.minutes} 分钟"><i style="height:${Math.round(u.minutes / max * 100)}%"></i></div>`).join("")}
        </div>
      </div>

      <div class="card">
        <div class="card-head"><div><h2>我的设备</h2><p>一个账号可绑定多台</p></div></div>
        <div class="kv">
          ${(a.devices || []).map((d) => `
            <div class="kv-row"><span class="k">${esc(d.name)}${d.placement_note ? " · "+esc(d.placement_note) : ""}<br><span class="mono" style="font-size:10.5px">${esc(d.mac)}</span></span>
            <span class="v">${d.status === "online" ? `<span class="badge ok">在线</span>` : `<span class="badge muted">离线</span>`}<br><span class="fine">${esc(d.fw || "")}</span></span></div>`).join("")
            || `<div class="empty">还没有绑定设备</div>`}
        </div>
      </div>`;
  }

  /* ---------------- 反馈 ---------------- */
  function renderFeedback() {
    if (state.view !== "feedback") return;
    const a = state.me || {};
    const list = a.feedback || [];
    const statusMap = { open: ["待处理", "warn"], replied: ["已回复", "ok"], closed: ["已关闭", "muted"] };
    const kindMap = { bug: ["问题", "danger"], feature: ["需求", "info"], other: ["其他", "muted"] };

    $("#view").innerHTML = `
      <div class="card">
        <div class="card-head"><div><h2>提交反馈</h2><p>描述越具体，修得越快；可以附上设备</p></div></div>
        <div class="grid grid-2">
          <label class="field"><span class="field-label">类型</span>
            <select id="fbKind">
              <option value="bug">遇到问题</option>
              <option value="feature">想要新功能</option>
              <option value="other">其他</option>
            </select>
          </label>
          <label class="field"><span class="field-label">关联设备</span>
            <select id="fbDev">
              <option value="">不指定</option>
              ${(a.devices || []).map((d) => `<option value="${d.id}">${esc(d.name)}</option>`).join("")}
            </select>
          </label>
        </div>
        <label class="field" style="margin-top:10px"><span class="field-label">标题</span>
          <input type="text" id="fbTitle" placeholder="一句话说明，例如：换表盘后秒针不走">
        </label>
        <label class="field" style="margin-top:10px"><span class="field-label">详细描述</span>
          <textarea id="fbBody" placeholder="什么时候出现的、做了什么操作、是否重启过"></textarea>
        </label>
        <div class="actions-row" style="margin-top:12px">
          <button class="btn btn-primary" id="fbSend">提交</button>
          <span class="fine">工作日 24 小时内回复</span>
        </div>
      </div>

      <div class="card">
        <div class="card-head"><div><h2>我的反馈</h2><p>${list.length} 条记录</p></div></div>
        ${list.length ? list.map((f) => `
          <div class="ticket">
            <div class="h">
              <span class="badge ${(kindMap[f.kind] || ["", "muted"])[1]}">${esc((kindMap[f.kind] || [f.kind])[0])}</span>
              <b>${esc(f.title)}</b>
              <span class="badge ${(statusMap[f.status] || ["", "muted"])[1]}">${esc((statusMap[f.status] || [f.status])[0])}</span>
              <span class="fine" style="margin-left:auto">${date(f.created_at)}</span>
            </div>
            <div class="body">${esc(f.body || "")}</div>
            ${f.reply ? `<div class="rep"><b>官方回复：</b>${esc(f.reply)}<div class="fine" style="margin-top:4px">${esc(f.replied_by || "")} · ${dt(f.updated_at)}</div></div>` : ""}
          </div>`).join("") : `<div class="empty"><b>还没有提交过反馈</b>有问题直接在上面的表单里写</div>`}
      </div>`;

    $("#fbSend").addEventListener("click", async () => {
      const title = $("#fbTitle").value.trim();
      if (!title) { toast("先写个标题", true); return; }
      try {
        await api("/api/v1/portal/feedback", {
          method: "POST",
          body: {
            account: state.accountId, kind: $("#fbKind").value, title,
            body: $("#fbBody").value.trim(), device_id: $("#fbDev").value || null,
          },
        });
        await loadAccount();
        toast("已提交，我们会尽快回复");
        renderFeedback();
      } catch (e) { toast("提交失败 · " + e.message, true); }
    });
  }

  /* ---------------- 帮助 ---------------- */
  function renderHelp() {
    if (state.view !== "help") return;
    const faqs = [
      ["屏幕突然不亮了怎么办？", "先看设备是否通电；再在「设备概览」点一次「屏幕自检」，如果四角标记能显示，说明屏幕正常，只是亮度太低或进入了夜间调光。"],
      ["换了 Wi-Fi 之后屏幕连不上？", "长按设备背面触摸键 3 秒，屏幕会进入配网热点（名字形如 TF-X1-xxxx），手机连上后打开 192.168.4.1 重新填写 Wi-Fi。"],
      ["为什么行情数据不是实时的？", "数据经本地后台直连公开行情源，个股通常是实时或延迟 15 分钟内。每张卡片上方会显示报价时间，以那个时间为准。"],
      ["表盘能自己加吗？", "目前提供 6 套内置表盘。需要自定义（品牌色、Logo）可以提交「需求」工单，我们按项目评估。"],
      ["套餐用超了会怎样？", "屏幕进入只读模式：不再刷新行情与天气，但时钟和待办仍可用。续费后立即恢复。"],
    ];
    $("#view").innerHTML = `
      <div class="card">
        <div class="card-head"><div><h2>常见问题</h2><p>还没解决就提工单，附上设备名更快</p></div></div>
        ${faqs.map(([q, a]) => `<details class="faq-item"><summary>${esc(q)}</summary><p>${esc(a)}</p></details>`).join("")}
      </div>
      <div class="card">
        <div class="card-head"><div><h2>联系我们</h2><p>工作日 9:00–18:00（美东）</p></div></div>
        <div class="kv">
          <div class="kv-row"><span class="k">支持邮箱</span><span class="v mono">support@tfx1.dev</span></div>
          <div class="kv-row"><span class="k">平均响应</span><span class="v">4 小时</span></div>
        </div>
        <div class="actions-row" style="margin-top:12px">
          <button class="btn btn-quiet btn-sm" onclick="location.hash='#feedback'">去提交工单</button>
        </div>
      </div>`;
  }

  /* ---------------- 路由 ---------------- */
  const RENDER = {
    device: renderDevice, display: renderDisplay, content: renderContent,
    prefs: renderPrefs, chime: renderChime, profile: renderProfile, security: renderSecurity,
    plan: renderPlan, feedback: renderFeedback, help: renderHelp,
  };

  let routeVersion = 0;
  function showLoadFailure(error, retry) {
    $("#view").innerHTML = `<div class="card"><div class="empty"><b>暂时无法加载</b>${esc(error.message)}
      <p><button type="button" class="btn btn-quiet" id="retryLoad">重新加载</button></p></div></div>`;
    $("#retryLoad").addEventListener("click", retry, { once: true });
  }

  async function route() {
    const version = ++routeVersion;
    const v = (location.hash || "#device").slice(1);
    state.view = TITLES[v] ? v : "device";
    $$(".nav-item").forEach((b) => {
      b.classList.toggle("on", b.dataset.view === state.view);
      if (b.dataset.view === state.view) b.setAttribute("aria-current", "page");
      else b.removeAttribute("aria-current");
    });
    $("#title").textContent = TITLES[state.view][0];
    $("#subtitle").textContent = TITLES[state.view][1];
    try {
      await loadAccount();
      if (version !== routeVersion) return;
      if (["device", "display", "content", "prefs", "chime"].includes(state.view)) await loadDevice();
      if (version !== routeVersion) return;
      if (!state.mac && ["device", "display", "content", "prefs", "chime"].includes(state.view)) {
        if (state.me.devices?.length) {
          $("#view").innerHTML = '<div class="card"><div class="empty"><b>当前设备不在账号列表中</b>请在上方选择要查看的设备。</div></div>';
        } else {
          renderBind(state.me);
        }
        return;
      }
      (RENDER[state.view] || renderDevice)();
    } catch (e) {
      if (version !== routeVersion) return;
      showLoadFailure(e, route);
    }
  }

  async function boot() {
    let who;
    try { who = await api("/api/v1/auth/me"); }
    catch (e) { showLoadFailure(e, boot); return; }
    if (!who.authed && !who.demo) { location.href = "/portal/login.html"; return; }
    $("#who").hidden = !who.demo;
    if (who.authed && who.account) {
      $("#logout").hidden = false;
      $("#whoami").hidden = false;
      $("#whoami").textContent = who.account.email;
      $("#logout").addEventListener("click", async (e) => {
        e.preventDefault();
        try {
          await api("/api/v1/auth/logout", { method: "POST" });
          location.href = "/portal/login.html";
        } catch (error) { showError(error); }
      });
    }

    const qs = new URLSearchParams(location.search);
    state.accountId = parseInt(qs.get("account") || localStorage.getItem("portal.account") || "2", 10);
    const menu = $("#mobileMenu");
    function toggleMenu(open) {
      menu.closest(".portal-shell").classList.toggle("menu-open", open);
      menu.setAttribute("aria-expanded", String(open));
    }
    menu.addEventListener("click", () => toggleMenu(menu.getAttribute("aria-expanded") !== "true"));
    menu.closest(".sidebar").addEventListener("keydown", e => {
      if (e.key === "Escape" && menu.getAttribute("aria-expanded") === "true") { toggleMenu(false); menu.focus(); }
    });
    $$(".nav-item").forEach((b) => b.addEventListener("click", () => {
      toggleMenu(false);
      if (menu.getClientRects().length) {
        $("#title").tabIndex = -1;
        $("#title").focus();
      }
      const hash = "#" + b.dataset.view;
      if (location.hash === hash) route();
      else location.hash = hash;
    }));
    window.addEventListener("hashchange", route);

    if (who.demo) try {
      const d = await api("/api/v1/portal/accounts");
      const sel = $("#who");
      sel.innerHTML = d.items.map((a) =>
        `<option value="${a.id}" ${a.id === state.accountId ? "selected" : ""}>${esc(a.name)} · ${esc(a.company || a.email)}</option>`).join("");
      sel.addEventListener("change", () => {
        localStorage.setItem("portal.account", sel.value);
        location.href = "/portal/?account=" + sel.value + location.hash;
      });
    } catch (e) { /* ignore */ }

    $("#targetDevice").addEventListener("change", (e) => {
      const url = new URL(location.href);
      url.searchParams.set("mac", e.target.value);
      location.href = url.toString();
    });
    await route();

    // 秒针走动：设备页/表盘缩略图每秒重画
    let lastPreviewAt = 0;
    setInterval(() => {
      if (state.view !== "device" || document.hidden) return;
      const now = performance.now();
      const playing = state.dev?.alert_playback && now - state.devReceivedAt < 6000;
      if (playing || now - lastPreviewAt >= 1000) {
        drawPreview();
        lastPreviewAt = now;
      }
    }, 100);
    setInterval(async () => {
      try {
        await loadDevice();
        if (state.view === "chime") { updateAlertSummary(); updateMeeting(); }
        if (state.view === "display" && $("#pageLayoutEditor") && state.dev) {
          paintPageEditor();
          updatePageButtons($("#pg"), state.dev);
          $("#clockFaces").hidden = !savedPages(state.dev).includes("clock");
        }
        if (state.dev && state.view === "device") {
          drawPreview();
          const version = $("#overviewFirmware");
          if (version && state.dev.device?.fw) version.textContent = state.dev.device.fw.replace(/^tfx1-/, "v");
          const next = $("#nextReminder");
          if (next) next.textContent = nextDescription(state.dev);
          updatePageButtons($("#quick"), state.dev);
          const title = $(".stage-meta .pg");
          if (title) title.textContent = pageName(reportedPage(state.dev));
        }
      } catch (e) { /* ignore */ }
    }, 3000);
  }

  document.addEventListener("DOMContentLoaded", boot);
})();
