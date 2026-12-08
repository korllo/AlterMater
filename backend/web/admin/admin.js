/* 商家后台 · 逻辑 */
(function () {
  const { $, $$, api, toast, esc, ago, date, dt, num, initials, csv, debounce } = window.UI;

  const TITLES = {
    overview: ["概览", "今天该关心什么：新增、活跃、在线、待处理。"],
    accounts: ["账号列表", "谁注册了、用什么套餐、最近在哪登录。"],
    devices: ["设备绑定", "账号与设备的对应关系、在线状态与固件版本。"],
    sessions: ["会话与 IP", "登录来源、地区与设备，异常可强制下线。"],
    usage: ["使用统计", "活跃时长、页面切换与接口调用趋势。"],
    feedback: ["反馈工单", "待处理、已回复、已关闭；超过 48 小时标红。"],
    audit: ["审计日志", "谁在什么时候改了什么，只增不改。"],
    settings: ["系统设置", "套餐定义、导出与运行参数。"],
  };

  const STATUS = {
    active: ["正常", "ok"], trial: ["试用", "info"],
    suspended: ["已停用", "danger"], expired: ["已过期", "warn"],
  };
  const PLANS = { trial: "试用", starter: "基础", pro: "专业", team: "团队" };
  const KINDS = { bug: ["问题", "danger"], feature: ["需求", "info"], other: ["其他", "muted"] };
  const FB_STATUS = { open: ["待处理", "warn"], replied: ["已回复", "ok"], closed: ["已关闭", "muted"] };

  const state = {
    view: "overview",
    role: null,
    allowedViews: [],
    accounts: { q: "", status: "", plan: "", page: 1 },
    devices: { q: "", status: "", page: 1 },
    sessions: { q: "", page: 1 },
    feedback: { status: "open", kind: "", q: "", page: 1 },
    audit: { page: 1 },
    meta: null,
  };

  const badge = (txt, tone) => `<span class="badge ${tone || ""}">${esc(txt)}</span>`;
  const statusBadge = (s) => badge((STATUS[s] || [s, ""])[0], (STATUS[s] || ["", "muted"])[1]);

  function userCell(r, sub) {
    return `<div class="cell-user">
      <span class="avatar">${esc(initials(r.name))}</span>
      <div style="min-width:0">
        <b>${esc(r.name || r.email)}</b>
        <span>${esc(sub || r.company || r.email || "")}</span>
      </div>
    </div>`;
  }

  function table(cols, rows, onRow) {
    if (!rows.length) {
      return `<div class="empty"><b>没有匹配的数据</b>换个筛选条件，或清空搜索</div>`;
    }
    const head = cols.map((c) => `<th class="${c.cls || ""}">${c.title}</th>`).join("");
    const body = rows.map((r, i) => {
      const tds = cols.map((c) => `<td class="${c.cls || ""}">${c.render ? c.render(r) : esc(r[c.key])}</td>`).join("");
      return `<tr data-i="${i}">${tds}</tr>`;
    }).join("");
    return `<div class="table-wrap"><table class="table">
      <thead><tr>${head}</tr></thead><tbody>${body}</tbody></table></div>`;
  }

  function pager(data, onPage) {
    const pages = Math.max(1, Math.ceil(data.total / data.size));
    const from = data.total ? (data.page - 1) * data.size + 1 : 0;
    const to = Math.min(data.total, data.page * data.size);
    const box = document.createElement("div");
    box.className = "pager";
    box.innerHTML = `<span>共 ${num(data.total)} 条 · 显示 ${from}–${to}</span>
      <span class="btns">
        <button class="btn btn-quiet btn-sm" ${data.page <= 1 ? "disabled" : ""} data-p="-1">上一页</button>
        <button class="btn btn-quiet btn-sm" ${data.page >= pages ? "disabled" : ""} data-p="1">下一页</button>
      </span>`;
    box.addEventListener("click", (e) => {
      const b = e.target.closest("[data-p]");
      if (b) onPage(parseInt(b.dataset.p, 10));
    });
    return box;
  }

  /* ---------------- 路由 ---------------- */
  let viewRequest = 0;
  let drawerRequest = 0;
  function route() {
    closeDrawer();
    const v = (location.hash || "#overview").slice(1);
    state.view = state.allowedViews.includes(v) ? v : "overview";
    $$(".nav-item").forEach((b) => b.classList.toggle("on", b.dataset.view === state.view));
    $("#title").textContent = TITLES[state.view][0];
    $("#subtitle").textContent = TITLES[state.view][1];
    render();
  }

  /* ---------------- 概览 ---------------- */
  async function renderOverview() {
    if (state.view !== "overview") return;
    const request = ++viewRequest;
    const d = await api("/api/v1/mch/overview");
    if (request !== viewRequest) return;
    const k = d.kpi;
    const max = Math.max.apply(null, d.trend.map((t) => t.minutes).concat([1]));

    const bars = d.trend.map((t) => {
      const h = Math.round((t.minutes / (max * 1.15)) * 100);
      return `<div class="bar" title="${t.day} · ${t.minutes} 分钟"><i style="height:${h}%"></i></div>`;
    }).join("");
    const labels = d.trend.map((t, i) =>
      `<span>${i % 2 === 0 ? t.day.slice(5) : ""}</span>`).join("");

    const planTotal = d.plans.reduce((a, b) => a + b.c, 0) || 1;
    const planRows = d.plans.map((p) => `
      <div class="plan-row">
        <span class="pn">${esc(PLANS[p.plan] || p.plan)}</span>
        <span class="pb"><i style="width:${Math.round(p.c / planTotal * 100)}%"></i></span>
        <span class="pv">${p.c}</span>
      </div>`).join("");

    $("#view").innerHTML = `
      <div class="kpi-row">
        <div class="stat"><div class="k">注册账号</div><div class="v">${num(k.accounts)}</div><div class="d up">本周 +${k.new7}</div></div>
        <div class="stat"><div class="k">7 日活跃</div><div class="v">${k.active7}<small>/ ${k.accounts}</small></div><div class="d">${Math.round(k.active7 / Math.max(1, k.accounts) * 100)}% 留存</div></div>
        <div class="stat"><div class="k">在线设备</div><div class="v">${k.online}<small>/ ${k.devices}</small></div><div class="d">${k.devices - k.online} 台离线</div></div>
        <div class="stat"><div class="k">待处理工单</div><div class="v">${k.open_feedback}</div><div class="d ${k.overdue ? "down" : ""}">${k.overdue ? k.overdue + " 个超 48h" : "全部按时"}</div></div>
        <div class="stat"><div class="k">本周活跃时长</div><div class="v">${Math.round(k.minutes7 / 60)}<small>小时</small></div><div class="d">来自 ${k.active7} 个账号</div></div>
      </div>

      <div class="card chart-card" style="margin-top:14px">
        <div class="card-head">
          <div><h2>活跃时长趋势</h2><p>近 14 天，所有账号的屏幕点亮时长合计（分钟）</p></div>
          <span class="badge info">峰值 ${num(max)} 分钟</span>
        </div>
        <div class="bars">${bars}</div>
        <div class="bar-labels">${labels}</div>
      </div>

      <div class="split" style="margin-top:14px">
        <div class="card">
          <div class="card-head">
            <div><h2>最近注册</h2><p>点一行看详情</p></div>
            <button class="btn btn-ghost btn-sm" onclick="location.hash='#accounts'">全部账号</button>
          </div>
          ${table([
            { title: "客户", render: (r) => userCell(r, r.email) },
            { title: "套餐", render: (r) => badge(PLANS[r.plan] || r.plan, "info") },
            { title: "状态", render: (r) => statusBadge(r.status) },
            { title: "地区", cls: "num", render: (r) => esc(r.region || "—") },
            { title: "注册", cls: "num", render: (r) => date(r.created_at) },
          ], d.recent, (r) => openAccount(r.id))}
        </div>

        <div>
          <div class="card">
            <div class="card-head"><div><h2>套餐分布</h2><p>${planTotal} 个账号</p></div></div>
            ${planRows || `<div class="empty">暂无数据</div>`}
          </div>
          <div class="card">
            <div class="card-head">
              <div><h2>需要处理</h2><p>超过 48 小时未回复</p></div>
              <button class="btn btn-ghost btn-sm" onclick="location.hash='#feedback'">工单</button>
            </div>
            ${k.overdue ? `<div class="fb-item" onclick="location.hash='#feedback'">
              <div class="t">${badge(k.overdue + " 个工单超时", "danger")}</div>
              <div class="m">建议今天内回复，避免客户流失</div>
            </div>` : `<div class="empty">没有超时工单</div>`}
          </div>
        </div>
      </div>`;

    // 行点击
    $$("#view tbody tr").forEach((tr, i) => {
      tr.addEventListener("click", () => d.recent[i] && openAccount(d.recent[i].id));
    });

    const fb = $("#navFb");
    fb.hidden = !k.open_feedback;
    fb.textContent = k.open_feedback;
  }

  /* ---------------- 账号列表 ---------------- */
  async function renderAccounts() {
    if (state.view !== "accounts") return;
    const request = ++viewRequest;
    const s = state.accounts;
    const qs = new URLSearchParams({ q: s.q, status: s.status, plan: s.plan, page: s.page, size: 10 });
    const d = await api("/api/v1/mch/accounts?" + qs);
    if (request !== viewRequest) return;

    $("#view").innerHTML = `
      <div class="card">
        <div class="toolbar">
          <span class="search">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="11" cy="11" r="7"></circle><path d="M20 20l-3.5-3.5"></path></svg>
            <input type="text" id="accQ" placeholder="搜索邮箱 / 姓名 / 公司 / IP" value="${esc(s.q)}">
          </span>
          <select id="accStatus" class="select-inline">
            <option value="">全部状态</option>
            ${Object.keys(STATUS).map((k) => `<option value="${k}" ${s.status === k ? "selected" : ""}>${STATUS[k][0]}</option>`).join("")}
          </select>
          <select id="accPlan" class="select-inline">
            <option value="">全部套餐</option>
            ${Object.keys(PLANS).map((k) => `<option value="${k}" ${s.plan === k ? "selected" : ""}>${PLANS[k]}</option>`).join("")}
          </select>
          <span class="spacer"></span>
          <button class="btn btn-quiet btn-sm" id="accExport">导出 CSV</button>
        </div>

        ${table([
          { title: "客户", render: (r) => userCell(r) },
          { title: "套餐", render: (r) => badge(PLANS[r.plan] || r.plan, "info") },
          { title: "状态", render: (r) => statusBadge(r.status) },
          { title: "设备", cls: "num", render: (r) => r.device_count + " 台" },
          { title: "最近活跃", cls: "num", render: (r) => ago(r.last_seen) },
          { title: "登录 IP", cls: "mono", render: (r) => esc(r.ip || "—") },
          { title: "地区", render: (r) => esc([r.country, r.region].filter(Boolean).join(" · ")) },
          { title: "", cls: "actions", render: () => `<span class="link">查看</span>` },
        ], d.items)}
        <div id="accPager"></div>
      </div>`;

    $("#view").querySelectorAll("tbody tr").forEach((tr, i) =>
      tr.addEventListener("click", () => openAccount(d.items[i].id)));
    $("#accPager").appendChild(pager(d, (delta) => {
      state.accounts.page += delta;
      renderAccounts();
    }));

    const search = debounce(() => {
      state.accounts.q = $("#accQ").value.trim();
      state.accounts.page = 1;
      renderAccounts();
    }, 320);
    $("#accQ").addEventListener("input", search);
    $("#accStatus").addEventListener("change", (e) => {
      state.accounts.status = e.target.value; state.accounts.page = 1; renderAccounts();
    });
    $("#accPlan").addEventListener("change", (e) => {
      state.accounts.plan = e.target.value; state.accounts.page = 1; renderAccounts();
    });
    $("#accExport").addEventListener("click", () => {
      csv("accounts.csv", [["id", "邮箱", "姓名", "公司", "套餐", "状态", "设备数", "IP", "地区", "注册时间"]]
        .concat(d.items.map((r) => [r.id, r.email, r.name, r.company, r.plan, r.status, r.device_count, r.ip, r.region, date(r.created_at)])));
      toast("已导出当前筛选结果");
    });
  }

  /* ---------------- 账号抽屉 ---------------- */
  async function openAccount(id) {
    const request = ++drawerRequest;
    let a;
    try { a = await api("/api/v1/mch/accounts/" + id); }
    catch (e) { if (request === drawerRequest) toast(e.message, true); return; }
    if (request !== drawerRequest) return;
    const usage = (a.usage || []).slice().reverse();
    const maxU = Math.max.apply(null, usage.map((u) => u.minutes).concat([1]));
    const quotaPct = Math.min(100, Math.round((a.used_minutes || 0) / (a.quota_minutes || 1) * 100));
    const quotaTone = quotaPct >= 95 ? "danger" : quotaPct >= 80 ? "warn" : "";

    const html = `
      <div class="drawer-head">
        <div>
          <h3>${esc(a.name)}</h3>
          <p>${esc(a.email)} · ${esc(a.company || "—")}</p>
        </div>
        <button class="icon-x" data-close>
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M6 6l12 12M18 6L6 18"></path></svg>
        </button>
      </div>
      <div class="drawer-body">
        <div class="actions-row" style="margin-bottom:12px">
          ${statusBadge(a.status)} ${badge(PLANS[a.plan] || a.plan, "info")}
          ${a.devices.length ? badge(a.devices.length + " 台设备", "muted") : badge("未绑定设备", "muted")}
        </div>

        <div class="section-title">概况</div>
        <div class="kv">
          <div class="kv-row"><span class="k">注册时间</span><span class="v">${date(a.created_at)}</span></div>
          <div class="kv-row"><span class="k">最近活跃</span><span class="v">${ago(a.last_seen)}</span></div>
          <div class="kv-row"><span class="k">登录 IP</span><span class="v mono">${esc(a.ip || "—")}</span></div>
          <div class="kv-row"><span class="k">地区</span><span class="v">${esc([a.country, a.region].filter(Boolean).join(" · ") || "—")}</span></div>
          <div class="kv-row" ${a.usage ? "" : "hidden"}><span class="k">本周期用量</span><span class="v">${num(a.used_minutes)} / ${num(a.quota_minutes)} 分钟</span></div>
        </div>
        <div ${a.usage ? "" : "hidden"}><div class="quota ${quotaTone}" style="margin-top:6px"><i style="width:${quotaPct}%"></i></div>
        <p class="fine" style="margin-top:6px">已用 ${quotaPct}%${quotaPct >= 80 ? "，接近配额，建议联系续费" : ""}</p>

        <div class="section-title">近 14 天用量</div>
        <div class="bars" style="height:64px">
          ${usage.map((u) => `<div class="bar" title="${u.day} · ${u.minutes} 分钟"><i style="height:${Math.round(u.minutes / maxU * 100)}%"></i></div>`).join("") || "<div class='empty'>暂无</div>"}
        </div>

        </div>
        <div class="section-title">设备</div>
        ${a.devices.length ? a.devices.map((d) => `
          <div class="kv-row"><span class="k">${esc(d.name)}<br><span class="mono" style="font-size:10.5px">${esc(d.mac)}</span></span>
          <span class="v">${badge(d.status === "online" ? "在线" : "离线", d.status === "online" ? "ok" : "muted")}<br>
          <span class="fine">${esc(d.fw || "")} · ${esc(d.ip || "")}</span></span></div>`).join("")
          : `<p class="fine">客户还没有绑定设备。</p>`}

        <div class="section-title">最近登录</div>
        ${a.sessions.length ? a.sessions.map((s) => `
          <div class="kv-row"><span class="k">${esc(s.region || "—")}<br><span class="mono" style="font-size:10.5px">${esc(s.ip)}</span></span>
          <span class="v">${ago(s.last_active)}<br><span class="fine">${esc(s.ua || "")}</span></span></div>`).join("")
          : `<p class="fine">暂无登录记录。</p>`}

        <div class="section-title">工单</div>
        ${a.feedback.length ? a.feedback.map((f) => `
          <div class="kv-row"><span class="k">${esc(f.title)}<br><span class="fine">${date(f.created_at)}</span></span>
          <span class="v">${badge((FB_STATUS[f.status] || [f.status])[0], (FB_STATUS[f.status] || ["", "muted"])[1])}</span></div>`).join("")
          : `<p class="fine">没有提交过反馈。</p>`}

        <fieldset ${state.role === "owner" ? "" : "disabled"} style="border:0;padding:0;margin:0"><div class="section-title">运营操作</div>
        <div class="grid grid-2" style="gap:8px">
          <label class="field"><span class="field-label">套餐</span>
            <select id="dPlan">${Object.keys(PLANS).map((k) => `<option value="${k}" ${a.plan === k ? "selected" : ""}>${PLANS[k]}</option>`).join("")}</select>
          </label>
          <label class="field"><span class="field-label">状态</span>
            <select id="dStatus">${Object.keys(STATUS).map((k) => `<option value="${k}" ${a.status === k ? "selected" : ""}>${STATUS[k][0]}</option>`).join("")}</select>
          </label>
        </div>
        <label class="field" style="margin-top:8px"><span class="field-label">内部备注（客户不可见）</span>
          <textarea id="dNotes" style="min-height:64px" placeholder="例如：已电话沟通续费">${esc(a.notes || "")}</textarea>
        </label>
        </fieldset>
      </div>
      <div class="drawer-foot">
        <button class="btn btn-quiet" data-close>关闭</button>
        <button class="btn btn-primary" id="dSave" ${state.role === "owner" ? "" : "hidden"}>保存</button>
      </div>`;

    mountDrawer(html, () => {
      $("#dSave").addEventListener("click", async () => {
        try {
          await api("/api/v1/mch/accounts/update", {
            method: "POST",
            body: {
              id: id, plan: $("#dPlan").value, status: $("#dStatus").value,
              notes: $("#dNotes").value,
            },
          });
          toast("已保存");
          closeDrawer();
          render();
        } catch (e) { toast("保存失败 · " + e.message, true); }
      });
    });
  }

  /* ---------------- 设备 ---------------- */
  async function renderDevices() {
    if (state.view !== "devices") return;
    const request = ++viewRequest;
    const s = state.devices;
    const qs = new URLSearchParams({ q: s.q, status: s.status, page: s.page, size: 12 });
    const d = await api("/api/v1/mch/devices?" + qs);
    if (request !== viewRequest) return;

    $("#view").innerHTML = `
      <div class="card">
        <div class="toolbar">
          <span class="search">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="11" cy="11" r="7"></circle><path d="M20 20l-3.5-3.5"></path></svg>
            <input type="text" id="devQ" placeholder="搜索设备名 / 位置 / MAC / 客户邮箱" value="${esc(s.q)}">
          </span>
          <select id="devStatus" class="select-inline">
            <option value="">全部状态</option>
            <option value="online" ${s.status === "online" ? "selected" : ""}>在线</option>
            <option value="offline" ${s.status === "offline" ? "selected" : ""}>离线</option>
          </select>
        </div>
        ${table([
          { title: "设备", render: (r) => `<div><b class="strong">${esc(r.name)}</b><div class="sub mono">${esc(r.mac)}</div>
            ${state.role === "owner" ? `<button class="btn btn-quiet btn-sm" type="button" data-firmware="${esc(r.mac)}"
              aria-label="查看${esc(r.name || r.mac)}的固件更新">固件更新</button>` : ""}</div>` },
          { title: "归属账号", render: (r) => `<div><b class="strong">${esc(r.owner || "尚未绑定")}</b><div class="sub">${esc(r.email)}</div></div>` },
          { title: "摆放位置", render: (r) => state.role === "owner" ?
            `<div data-placement="${r.id}">${window.UI.placementEditor(r)}</div>` : esc(r.placement_note || "—") },
          { title: "固件", cls: "mono", render: (r) => esc((r.fw || "—").replace("tfx1-", "v")) },
          { title: "状态", render: (r) => badge(r.status === "online" ? "在线" : "离线", r.status === "online" ? "ok" : "muted") },
          { title: "IP", cls: "mono", render: (r) => esc(r.ip || "—") },
          { title: "信号", cls: "num", render: (r) => (r.rssi ? r.rssi + " dBm" : "—") },
          { title: "最后心跳", cls: "num", render: (r) => ago(r.last_seen) },
          ...(state.role === "owner" ? [{ title: "操作", render: (r) =>
            r.account_id ? `<a href="/dev/?mac=${encodeURIComponent(r.mac)}">开发台</a>` :
            `<button class="btn btn-quiet btn-sm" data-pair="${esc(r.mac)}">查看绑定码</button>` }] : []),
        ], d.items)}
        <div id="devPager"></div>
      </div>`;

    $$("[data-placement]").forEach(cell => {
      const device = d.items.find(row => row.id === Number(cell.dataset.placement));
      if (device) window.UI.bindPlacement(cell.firstElementChild, device, "/api/v1/mch/devices/placement", undefined,
        () => { if (s.q) renderDevices().catch(err => toast(err.message, true)); });
    });
    $$("[data-firmware]").forEach((button) => button.addEventListener("click", () => {
      const device = d.items.find((row) => row.mac === button.dataset.firmware);
      if (!device) return;
      mountDrawer(`<div class="drawer-head"><div><h3 id="firmwareTitle">固件更新</h3>
        <p>${esc(device.name)} · ${esc(device.mac)}</p></div>
        <button type="button" class="btn btn-quiet" data-close>关闭</button></div>
        <div class="drawer-body" id="deviceFirmware"></div>`, () => {
        const drawer = $("#drawer");
        firmwareOpener = button;
        $(".shell").inert = true;
        drawer.setAttribute("role", "dialog");
        drawer.setAttribute("aria-modal", "true");
        drawer.setAttribute("aria-labelledby", "firmwareTitle");
        drawer.querySelector("[data-close]").focus();
        window.FirmwarePanel.mount($("#deviceFirmware"), { mac: device.mac, name: device.name, current: device.fw });
      });
    }));
    $$("[data-pair]").forEach((b) => b.addEventListener("click", async () => {
      try {
        const result = await api("/api/v1/device/bindcode?mac=" + encodeURIComponent(b.dataset.pair));
        b.textContent = result.bind.bound ? "已绑定" : result.bind.code;
      } catch (err) { toast(err.message, true); }
    }));
    $("#devPager").appendChild(pager(d, (delta) => {
      state.devices.page += delta;
      renderDevices();
    }));
    const search = debounce(() => {
      state.devices.q = $("#devQ").value.trim();
      state.devices.page = 1;
      renderDevices();
    }, 320);
    $("#devQ").addEventListener("input", search);
    $("#devStatus").addEventListener("change", (e) => {
      state.devices.status = e.target.value;
      state.devices.page = 1;
      renderDevices();
    });
  }

  /* ---------------- 会话 ---------------- */
  async function renderSessions() {
    if (state.view !== "sessions") return;
    const request = ++viewRequest;
    const s = state.sessions;
    const d = await api("/api/v1/mch/sessions?" + new URLSearchParams({ q: s.q, page: s.page, size: 12 }));
    if (request !== viewRequest) return;

    $("#view").innerHTML = `
      <div class="card">
        <div class="toolbar">
          <span class="search">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="11" cy="11" r="7"></circle><path d="M20 20l-3.5-3.5"></path></svg>
            <input type="text" id="sessQ" placeholder="搜索 IP / 邮箱 / 地区" value="${esc(s.q)}">
          </span>
          <span class="spacer"></span>
          <span class="badge muted">只读 · 强制下线需接入会话中心</span>
        </div>
        ${table([
          { title: "账号", render: (r) => `<div><b class="strong">${esc(r.name)}</b><div class="sub">${esc(r.email)}</div></div>` },
          { title: "IP", cls: "mono", render: (r) => esc(r.ip || "—") },
          { title: "地区", render: (r) => esc(r.region || "—") },
          { title: "客户端", render: (r) => `<span class="fine">${esc(r.ua || "—")}</span>` },
          { title: "最近活跃", cls: "num", render: (r) => ago(r.last_active) },
          { title: "状态", render: (r) => r.current ? badge("已登录", "ok") : badge("历史", "muted") },
        ], d.items)}
        <div id="sessPager"></div>
      </div>`;

    $("#sessPager").appendChild(pager(d, (delta) => {
      state.sessions.page += delta;
      renderSessions();
    }));
    const search = debounce(() => {
      state.sessions.q = $("#sessQ").value.trim();
      state.sessions.page = 1;
      renderSessions();
    }, 320);
    $("#sessQ").addEventListener("input", search);
  }

  /* ---------------- 使用统计 ---------------- */
  async function renderUsage() {
    if (state.view !== "usage") return;
    const request = ++viewRequest;
    const d = await api("/api/v1/mch/usage?days=14");
    if (request !== viewRequest) return;
    const max = Math.max.apply(null, d.series.map((x) => x.minutes).concat([1]));
    const totalMin = d.series.reduce((a, b) => a + b.minutes, 0);
    const totalSw = d.series.reduce((a, b) => a + b.switches, 0);
    const totalApi = d.series.reduce((a, b) => a + b.api_calls, 0);
    const maxTop = Math.max.apply(null, d.top.map((x) => x.minutes).concat([1]));

    $("#view").innerHTML = `
      <div class="kpi-row" style="grid-template-columns:repeat(3,minmax(0,1fr))">
        <div class="stat"><div class="k">14 天活跃时长</div><div class="v">${(totalMin / 60).toFixed(1)}<small>小时</small></div></div>
        <div class="stat"><div class="k">页面切换</div><div class="v">${num(totalSw)}</div><div class="d">人均 ${Math.round(totalSw / 12)}</div></div>
        <div class="stat"><div class="k">接口调用</div><div class="v">${num(totalApi)}</div><div class="d">受配额约束</div></div>
      </div>

      <div class="card" style="margin-top:14px">
        <div class="card-head"><div><h2>每日活跃时长</h2><p>柱高=总分钟数，悬停看具体日期</p></div></div>
        <div class="usage-lg">
          ${d.series.map((x) => `<div class="bar" title="${x.day} · ${x.minutes} 分钟 / ${x.active_accounts} 个账号">
            <span>${x.minutes}</span><i style="height:${Math.round(x.minutes / (max * 1.15) * 100)}%"></i></div>`).join("")}
        </div>
        <div class="bar-labels">${d.series.map((x, i) => `<span>${i % 2 === 0 ? x.day.slice(5) : ""}</span>`).join("")}</div>
      </div>

      <div class="card">
        <div class="card-head"><div><h2>用量 Top 6</h2><p>近 14 天累计</p></div></div>
        ${d.top.map((t) => `
          <div class="plan-row">
            <span class="pn" style="width:120px">${esc(t.name)}</span>
            <span class="pb"><i style="width:${Math.round(t.minutes / maxTop * 100)}%"></i></span>
            <span class="pv" style="width:64px">${num(t.minutes)} 分</span>
          </div>`).join("")}
      </div>`;
  }

  /* ---------------- 工单 ---------------- */
  async function renderFeedback() {
    if (state.view !== "feedback") return;
    const request = ++viewRequest;
    const s = state.feedback;
    const qs = new URLSearchParams({ status: s.status, kind: s.kind, q: s.q, page: s.page, size: 10 });
    const d = await api("/api/v1/mch/feedback?" + qs);
    if (request !== viewRequest) return;

    $("#view").innerHTML = `
      <div class="card">
        <div class="toolbar">
          <div class="seg" id="fbStatus">
            ${[["", "全部"], ["open", "待处理"], ["replied", "已回复"], ["closed", "已关闭"]]
              .map(([k, v]) => `<button data-s="${k}" class="${s.status === k ? "on" : ""}">${v}</button>`).join("")}
          </div>
          <select id="fbKind" class="select-inline">
            <option value="">全部类型</option>
            ${Object.keys(KINDS).map((k) => `<option value="${k}" ${s.kind === k ? "selected" : ""}>${KINDS[k][0]}</option>`).join("")}
          </select>
          <span class="search">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="11" cy="11" r="7"></circle><path d="M20 20l-3.5-3.5"></path></svg>
            <input type="text" id="fbQ" placeholder="搜索标题 / 内容 / 邮箱" value="${esc(s.q)}">
          </span>
        </div>

        ${d.items.length ? d.items.map((f, i) => `
          <div class="fb-item" data-fb="${i}">
            <div class="t">
              ${badge((KINDS[f.kind] || [f.kind])[0], (KINDS[f.kind] || ["", "muted"])[1])}
              ${esc(f.title)}
              ${badge((FB_STATUS[f.status] || [f.status])[0], (FB_STATUS[f.status] || ["", "muted"])[1])}
              ${f.overdue ? badge("超时", "danger") : ""}
            </div>
            <div class="m"><span>${esc(f.name || "—")} · ${esc(f.company || "")}</span><span>${ago(f.created_at)}</span><span>#${f.id}</span></div>
            <div class="b">${esc(f.body || "")}</div>
          </div>`).join("") : `<div class="empty"><b>没有工单</b>这个筛选下是空的</div>`}

        <div id="fbPager"></div>
      </div>`;

    $("#fbPager").appendChild(pager(d, (delta) => {
      state.feedback.page += delta;
      renderFeedback();
    }));
    $$("#fbStatus button").forEach((b) => b.addEventListener("click", () => {
      state.feedback.status = b.dataset.s;
      state.feedback.page = 1;
      renderFeedback();
    }));
    $("#fbKind").addEventListener("change", (e) => {
      state.feedback.kind = e.target.value;
      state.feedback.page = 1;
      renderFeedback();
    });
    const search = debounce(() => {
      state.feedback.q = $("#fbQ").value.trim();
      state.feedback.page = 1;
      renderFeedback();
    }, 320);
    $("#fbQ").addEventListener("input", search);

    $$("[data-fb]").forEach((el, i) => el.addEventListener("click", () => openFeedback(d.items[i])));
  }

  function openFeedback(f) {
    const html = `
      <div class="drawer-head">
        <div>
          <h3>${esc(f.title)}</h3>
          <p>${esc(f.name || "")} · ${esc(f.company || "")} · #${f.id}</p>
        </div>
        <button class="icon-x" data-close>
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M6 6l12 12M18 6L6 18"></path></svg>
        </button>
      </div>
      <div class="drawer-body">
        <div class="actions-row" style="margin-bottom:12px">
          ${badge((KINDS[f.kind] || [f.kind])[0], (KINDS[f.kind] || ["", "muted"])[1])}
          ${badge((FB_STATUS[f.status] || [f.status])[0], (FB_STATUS[f.status] || ["", "muted"])[1])}
          ${f.overdue ? badge("超时未回复", "danger") : ""}
          <span class="fine">${dt(f.created_at)}</span>
        </div>

        <div class="fb-card">
          <div class="body">${esc(f.body || "（无描述）")}</div>
        </div>

        ${f.reply ? `<div class="section-title">官方回复</div><div class="fb-card"><div class="body">${esc(f.reply)}</div><p class="fine" style="margin-top:8px">${esc(f.replied_by || "")} · ${dt(f.updated_at)}</p></div>` : ""}

        <fieldset ${state.role === "viewer" ? "hidden disabled" : ""} style="border:0;padding:0;margin:0"><div class="section-title">处理</div>
        <label class="field"><span class="field-label">回复内容（会显示在客户后台）</span>
          <textarea id="fbReply" placeholder="例如：已修复，请在设置里重新选择表盘即可">${esc(f.reply || "")}</textarea>
        </label>
        <label class="field" style="margin-top:8px"><span class="field-label">状态</span>
          <select id="fbState">
            ${Object.keys(FB_STATUS).map((k) => `<option value="${k}" ${f.status === k ? "selected" : ""}>${FB_STATUS[k][0]}</option>`).join("")}
          </select>
        </label>
        </fieldset>
      </div>
      <div class="drawer-foot">
        <button class="btn btn-quiet" data-close>关闭</button>
        <button class="btn btn-primary" id="fbSave" ${state.role === "viewer" ? "hidden" : ""}>回复并保存</button>
      </div>`;

    mountDrawer(html, () => {
      $("#fbSave").addEventListener("click", async () => {
        try {
          await api("/api/v1/mch/feedback/update", {
            method: "POST",
            body: { id: f.id, status: $("#fbState").value, reply: $("#fbReply").value },
          });
          toast("已回复");
          closeDrawer();
          renderFeedback();
        } catch (e) { toast("保存失败 · " + e.message, true); }
      });
    });
  }

  /* ---------------- 审计 ---------------- */
  async function renderAudit() {
    if (state.view !== "audit") return;
    const request = ++viewRequest;
    const d = await api("/api/v1/mch/audit?page=" + state.audit.page + "&size=20");
    if (request !== viewRequest) return;
    $("#view").innerHTML = `
      <div class="card">
        <div class="card-head"><div><h2>操作记录</h2><p>只增不改，按时间倒序</p></div>
          <span class="badge muted">${num(d.total)} 条</span></div>
        ${table([
          { title: "时间", cls: "num", render: (r) => dt(r.ts) },
          { title: "操作人", render: (r) => `<span class="mono">${esc(r.actor)}</span>` },
          { title: "动作", render: (r) => badge(r.action, "info") },
          { title: "对象", render: (r) => esc(r.target) },
          { title: "详情", render: (r) => `<span class="fine">${esc(r.detail || "")}</span>` },
          { title: "IP", cls: "mono", render: (r) => esc(r.ip || "—") },
        ], d.items)}
        <div id="auPager"></div>
      </div>`;
    $("#auPager").appendChild(pager(d, (delta) => {
      state.audit.page += delta;
      renderAudit();
    }));
  }

  /* ---------------- 设置 ---------------- */
  async function renderSettings() {
    if (state.view !== "settings") return;
    const request = ++viewRequest;
    const meta = state.meta || (state.meta = await api("/api/v1/mch/meta"));
    const devices = (await api("/api/v1/mch/device-options")).items;
    const requested = new URLSearchParams(location.search).get("mac");
    const target = window.UI.deviceTarget(devices, requested);
    const st = target ? await api("/api/v1/admin/state?mac=" + encodeURIComponent(target.mac)) : {};
    if (request !== viewRequest) return;

    $("#view").innerHTML = `
      <div class="split">
        <div class="card">
          <div class="card-head"><div><h2>套餐定义</h2><p>额度写入 accounts.quota_minutes，续费时按套餐刷新</p></div></div>
          ${table([
            { title: "套餐", render: (r) => badge(r.name, "info") },
            { title: "标识", cls: "mono", render: (r) => esc(r.key) },
            { title: "月度额度", cls: "num", render: (r) => num(r.quota) + " 分钟" },
          ], Object.keys(meta.plans).map((k) => ({ key: k, name: meta.plans[k].label, quota: meta.plans[k].quota })))}
          <p class="fine" style="margin-top:12px">改套餐只影响后续账单周期；已产生的用量保留。</p>

          <div class="section-title">即将上线</div>
          <div class="kv">
            <div class="kv-row"><span class="k">公告 / 维护模式</span><span class="v"><span class="badge muted">待实现</span></span></div>
            <div class="kv-row"><span class="k">邮件通知（注册 / 工单）</span><span class="v"><span class="badge muted">需 SMTP</span></span></div>
            <div class="kv-row"><span class="k">SSO / 密码登录</span><span class="v"><span class="badge warn">本地模式</span></span></div>
          </div>
        </div>

        <div class="card">
          <div class="card-head"><div><h2>运行参数</h2><p>只读</p></div></div>
          <div class="kv">
            <div class="kv-row"><span class="k">后台地址</span><span class="v mono">${esc(st.backend_url || location.origin + "/api/v1")}</span></div>
            <div class="kv-row"><label class="k" for="settingsDevice">查看设备</label>
              <select id="settingsDevice" class="select-inline">${!target ? `<option value="" selected>${devices.length ? "请选择设备" : "暂无设备"}</option>` : ""}${devices.map((d) => `<option value="${esc(d.mac)}" ${target?.mac === d.mac ? "selected" : ""}>${esc(d.name)} · ${esc(d.mac)}</option>`).join("")}</select></div>
            <div class="kv-row"><span class="k">设备固件</span><span class="v mono">${esc((st.device && st.device.fw) || "—")}</span></div>
            <div class="kv-row"><span class="k">设备在线</span><span class="v">${!target ? "—" : st.device_online ? badge("在线", "ok") : badge("离线", "muted")}</span></div>
            <div class="kv-row"><span class="k">数据存储</span><span class="v mono">data/app.db · state.json</span></div>
          </div>
          <div class="actions-row" style="margin-top:14px">
            <button class="btn btn-quiet btn-sm" id="expAccounts">导出账号</button>
            <button class="btn btn-quiet btn-sm" id="expFeedback">导出工单</button>
            <button class="btn btn-quiet btn-sm" id="expAudit">导出审计</button>
          </div>
          <p class="fine" style="margin-top:10px">导出为当前筛选前 50 条，用于对账与备份。</p>
        </div>
      </div>

      <div class="card">
        <div class="card-head"><div><h2>管理员密码</h2><p>改完其它会话立即失效；建议上线后第一件事就改</p></div></div>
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
      </div>`;

    $("#settingsDevice").addEventListener("change", (e) => {
      const url = new URL(location.href);
      url.searchParams.set("mac", e.target.value);
      location.href = url.toString();
    });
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
        say("已更新，其它会话已失效");
        toast("密码已更新");
      } catch (err) {
        say(err.message || "更新失败", true);
      } finally { btn.disabled = false; }
    });

    const grab = async (url, name, map) => {
      const d = await api(url);
      csv(name, [map.head].concat(d.items.map(map.row)));
      toast("已导出 " + name);
    };
    $("#expAccounts").addEventListener("click", () => grab("/api/v1/mch/accounts?size=50", "accounts.csv", {
      head: ["id", "邮箱", "姓名", "公司", "套餐", "状态", "IP"],
      row: (r) => [r.id, r.email, r.name, r.company, r.plan, r.status, r.ip],
    }));
    $("#expFeedback").addEventListener("click", () => grab("/api/v1/mch/feedback?size=50", "feedback.csv", {
      head: ["id", "类型", "标题", "状态", "账号", "创建时间"],
      row: (r) => [r.id, r.kind, r.title, r.status, r.email, date(r.created_at)],
    }));
    $("#expAudit").addEventListener("click", () => grab("/api/v1/mch/audit?size=50", "audit.csv", {
      head: ["时间", "操作人", "动作", "对象", "详情"],
      row: (r) => [dt(r.ts), r.actor, r.action, r.target, r.detail],
    }));
  }

  /* ---------------- 抽屉容器 ---------------- */
  let firmwareOpener = null;
  function mountDrawer(html, onMount) {
    closeDrawer();
    const scrim = document.createElement("div");
    scrim.className = "scrim";
    scrim.id = "scrim";
    const drawer = document.createElement("div");
    drawer.className = "drawer";
    drawer.id = "drawer";
    drawer.innerHTML = html;
    document.body.appendChild(scrim);
    document.body.appendChild(drawer);
    scrim.addEventListener("click", closeDrawer);
    drawer.querySelectorAll("[data-close]").forEach((b) => b.addEventListener("click", closeDrawer));
    if (onMount) onMount();
  }

  function closeDrawer() {
    drawerRequest++;
    const s = $("#scrim"), d = $("#drawer");
    if (s) s.remove();
    if (d) d.remove();
    if (firmwareOpener) {
      $(".shell").inert = false;
      firmwareOpener.focus();
      firmwareOpener = null;
    }
  }

  /* ---------------- 调度 ---------------- */
  async function render() {
    const request = viewRequest + 1;
    try {
      switch (state.view) {
        case "overview": return await renderOverview();
        case "accounts": return await renderAccounts();
        case "devices": return await renderDevices();
        case "sessions": return await renderSessions();
        case "usage": return await renderUsage();
        case "feedback": return await renderFeedback();
        case "audit": return await renderAudit();
        case "settings": return await renderSettings();
      }
    } catch (e) {
      if (request !== viewRequest) return;
      $("#view").innerHTML = `<div class="card"><div class="empty"><b>加载失败</b>${esc(e.message)}</div></div>`;
      $("#backDot").className = "dot off";
      $("#backText").textContent = "后台连接异常";
    }
  }

  window.addEventListener("hashchange", route);
  window.addEventListener("keydown", (e) => { if (e.key === "Escape") closeDrawer(); });
  document.addEventListener("DOMContentLoaded", async () => {
    const me = await api("/api/v1/auth/me").catch(() => ({ authed: false, demo: false }));
    if (!me.authed && !me.demo) { location.href = "/admin/login.html"; return; }
    if (me.authed && !me.is_admin && !me.demo) { location.href = "/admin/login.html"; return; }
    state.role = me.demo ? "owner" : me.account.role;
    state.allowedViews = me.merchant_views || [];
    $$(".nav-item").forEach((b) => { b.hidden = !state.allowedViews.includes(b.dataset.view); });
    if (me.demo) {
      $("#modePill").innerHTML = '<span class="dot on"></span>演示模式';
    } else if (me.account) {
      $("#adminWho").textContent = me.account.email;
      $("#logout").addEventListener("click", async (e) => {
        e.preventDefault();
        await api("/api/v1/auth/logout", { method: "POST" });
        location.href = "/admin/login.html";
      });
    }
    $$(".nav-item").forEach((b) => b.addEventListener("click", () => { location.hash = "#" + b.dataset.view; }));
    $("#refresh").addEventListener("click", render);
    route();
  });
})();
