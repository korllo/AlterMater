/* Merchant Console */
(function () {
  const { $, $$, api, toast, esc, ago, date, dt, num, initials, csv, debounce } = window.UI;

  const TITLES = {
    overview: ["Overview", "New accounts, recent activity, online devices, and open tickets."],
    accounts: ["Accounts", "Customer registrations, plans, and recent sign-in locations."],
    devices: ["Devices", "Account assignments, connection status, and firmware versions."],
    sessions: ["Sessions & IPs", "Sign-in IP addresses, regions, and clients."],
    usage: ["Usage", "Trends for screen time, page switches, and API calls."],
    feedback: ["Support Tickets", "Open tickets turn red after 48 hours without a reply."],
    audit: ["Audit Log", "A permanent record of who changed what and when."],
    settings: ["Settings", "Plans, data exports, and system information."],
  };

  const STATUS = {
    active: ["Active", "ok"], trial: ["Trial", "info"],
    suspended: ["Suspended", "danger"], expired: ["Expired", "warn"],
  };
  const PLANS = { trial: "Trial", starter: "Starter", pro: "Pro", team: "Team" };
  const KINDS = { bug: ["Bug", "danger"], feature: ["Feature Request", "info"], other: ["Other", "muted"] };
  const FB_STATUS = { open: ["Open", "warn"], replied: ["Replied", "ok"], closed: ["Closed", "muted"] };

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
  const countLabel = (count, word) => `${num(count)} ${word}${count === 1 ? "" : "s"}`;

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
      return `<div class="empty"><b>No results found</b>Change the filters or clear your search.</div>`;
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
    box.innerHTML = `<span>Showing ${num(from)}–${num(to)} of ${num(data.total)}</span>
      <span class="btns">
        <button class="btn btn-quiet btn-sm" ${data.page <= 1 ? "disabled" : ""} data-p="-1">Previous</button>
        <button class="btn btn-quiet btn-sm" ${data.page >= pages ? "disabled" : ""} data-p="1">Next</button>
      </span>`;
    box.addEventListener("click", (e) => {
      const b = e.target.closest("[data-p]");
      if (b) onPage(parseInt(b.dataset.p, 10));
    });
    return box;
  }

  /* Routing */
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

  /* Overview */
  async function renderOverview() {
    if (state.view !== "overview") return;
    const request = ++viewRequest;
    const d = await api("/api/v1/mch/overview");
    if (request !== viewRequest) return;
    const k = d.kpi;
    const max = Math.max.apply(null, d.trend.map((t) => t.minutes).concat([1]));

    const bars = d.trend.map((t) => {
      const h = Math.round((t.minutes / (max * 1.15)) * 100);
      return `<div class="bar" title="${t.day} · ${countLabel(t.minutes, "minute")}"><i style="height:${h}%"></i></div>`;
    }).join("");
    const labels = d.trend.map((t, i) =>
      `<span>${i % 2 === 0 ? t.day.slice(5) : ""}</span>`).join("");

    const planTotal = d.plans.reduce((a, b) => a + b.c, 0);
    const planRows = d.plans.map((p) => `
      <div class="plan-row">
        <span class="pn">${esc(PLANS[p.plan] || p.plan)}</span>
        <span class="pb"><i style="width:${Math.round(p.c / (planTotal || 1) * 100)}%"></i></span>
        <span class="pv">${num(p.c)}</span>
      </div>`).join("");

    $("#view").innerHTML = `
      <div class="kpi-row">
        <div class="stat"><div class="k">Registered Accounts</div><div class="v">${num(k.accounts)}</div><div class="d up">+${num(k.new7)} in 7 days</div></div>
        <div class="stat"><div class="k">Active in 7 Days</div><div class="v">${num(k.active7)}<small>/ ${num(k.accounts)}</small></div><div class="d">${Math.round(k.active7 / Math.max(1, k.accounts) * 100)}% of accounts</div></div>
        <div class="stat"><div class="k">Online Devices</div><div class="v">${num(k.online)}<small>/ ${num(k.devices)}</small></div><div class="d">${num(k.devices - k.online)} offline</div></div>
        <div class="stat"><div class="k">Open Tickets</div><div class="v">${num(k.open_feedback)}</div><div class="d ${k.overdue ? "down" : ""}">${k.overdue ? num(k.overdue) + " overdue" : "None overdue"}</div></div>
        <div class="stat"><div class="k">Screen Time in 7 Days</div><div class="v">${num(Math.round(k.minutes7 / 60))}<small>hr</small></div><div class="d">From ${countLabel(k.active7, "account")}</div></div>
      </div>

      <div class="card chart-card" style="margin-top:14px">
        <div class="card-head">
          <div><h2>Screen Time Trend</h2><p>Total screen time across all accounts over the last 14 days, in minutes.</p></div>
          <span class="badge info">Peak ${num(max)} min</span>
        </div>
        <div class="bars">${bars}</div>
        <div class="bar-labels">${labels}</div>
      </div>

      <div class="split" style="margin-top:14px">
        <div class="card">
          <div class="card-head">
            <div><h2>Recent Registrations</h2><p>Select an account to view its details.</p></div>
            <button class="btn btn-ghost btn-sm" onclick="location.hash='#accounts'">All Accounts</button>
          </div>
          ${table([
            { title: "Customer", render: (r) => userCell(r, r.email) },
            { title: "Plan", render: (r) => badge(PLANS[r.plan] || r.plan, "info") },
            { title: "Status", render: (r) => statusBadge(r.status) },
            { title: "Region", cls: "num", render: (r) => esc(r.region || "—") },
            { title: "Registered", cls: "num", render: (r) => date(r.created_at) },
          ], d.recent, (r) => openAccount(r.id))}
        </div>

        <div>
          <div class="card">
            <div class="card-head"><div><h2>Accounts by Plan</h2><p>${countLabel(planTotal, "account")}</p></div></div>
            ${planRows || `<div class="empty">No data yet</div>`}
          </div>
          <div class="card">
            <div class="card-head">
              <div><h2>Needs Attention</h2><p>Open for more than 48 hours without a reply.</p></div>
              <button class="btn btn-ghost btn-sm" onclick="location.hash='#feedback'">View Tickets</button>
            </div>
            ${k.overdue ? `<div class="fb-item" onclick="location.hash='#feedback'">
              <div class="t">${badge(countLabel(k.overdue, "overdue ticket"), "danger")}</div>
              <div class="m">Reply today to help retain customers.</div>
            </div>` : `<div class="empty">No overdue tickets</div>`}
          </div>
        </div>
      </div>`;

    $$("#view tbody tr").forEach((tr, i) => {
      tr.addEventListener("click", () => d.recent[i] && openAccount(d.recent[i].id));
    });

    const fb = $("#navFb");
    fb.hidden = !k.open_feedback;
    fb.textContent = num(k.open_feedback);
  }

  /* Accounts */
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
            <input type="text" id="accQ" aria-label="Search accounts by email, name, company, or IP" placeholder="Email, name, company, or IP" value="${esc(s.q)}">
          </span>
          <select id="accStatus" class="select-inline" aria-label="Filter accounts by status">
            <option value="">All statuses</option>
            ${Object.keys(STATUS).map((k) => `<option value="${k}" ${s.status === k ? "selected" : ""}>${STATUS[k][0]}</option>`).join("")}
          </select>
          <select id="accPlan" class="select-inline" aria-label="Filter accounts by plan">
            <option value="">All plans</option>
            ${Object.keys(PLANS).map((k) => `<option value="${k}" ${s.plan === k ? "selected" : ""}>${PLANS[k]}</option>`).join("")}
          </select>
          <span class="spacer"></span>
          <button class="btn btn-quiet btn-sm" id="accExport">Export CSV</button>
        </div>

        ${table([
          { title: "Customer", render: (r) => userCell(r) },
          { title: "Plan", render: (r) => badge(PLANS[r.plan] || r.plan, "info") },
          { title: "Status", render: (r) => statusBadge(r.status) },
          { title: "Devices", cls: "num", render: (r) => num(r.device_count) },
          { title: "Last Active", cls: "num", render: (r) => ago(r.last_seen) },
          { title: "Sign-In IP", cls: "mono", render: (r) => esc(r.ip || "—") },
          { title: "Region", render: (r) => esc([r.country, r.region].filter(Boolean).join(" · ")) },
          { title: "", cls: "actions", render: () => `<span class="link">View</span>` },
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
      csv("accounts.csv", [["ID", "Email", "Name", "Company", "Plan", "Status", "Device Count", "IP", "Region", "Registration Date"]]
        .concat(d.items.map((r) => [r.id, r.email, r.name, r.company, r.plan, r.status, r.device_count, r.ip, r.region, date(r.created_at)])));
      toast("Exported the current results.");
    });
  }

  /* Account details */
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
        <button class="icon-x" type="button" aria-label="Close account details" data-close>
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M6 6l12 12M18 6L6 18"></path></svg>
        </button>
      </div>
      <div class="drawer-body">
        <div class="actions-row" style="margin-bottom:12px">
          ${statusBadge(a.status)} ${badge(PLANS[a.plan] || a.plan, "info")}
          ${a.devices.length ? badge(countLabel(a.devices.length, "device"), "muted") : badge("No paired devices", "muted")}
        </div>

        <div class="section-title">Account Summary</div>
        <div class="kv">
          <div class="kv-row"><span class="k">Registration Date</span><span class="v">${date(a.created_at)}</span></div>
          <div class="kv-row"><span class="k">Last Active</span><span class="v">${ago(a.last_seen)}</span></div>
          <div class="kv-row"><span class="k">Sign-In IP</span><span class="v mono">${esc(a.ip || "—")}</span></div>
          <div class="kv-row"><span class="k">Region</span><span class="v">${esc([a.country, a.region].filter(Boolean).join(" · ") || "—")}</span></div>
          <div class="kv-row" ${a.usage ? "" : "hidden"}><span class="k">Current Cycle Usage</span><span class="v">${num(a.used_minutes)} / ${num(a.quota_minutes)} min</span></div>
        </div>
        <div ${a.usage ? "" : "hidden"}><div class="quota ${quotaTone}" style="margin-top:6px"><i style="width:${quotaPct}%"></i></div>
        <p class="fine" style="margin-top:6px">${quotaPct}% of quota used.${quotaPct >= 80 ? " Contact the customer about renewal." : ""}</p>

        <div class="section-title">Usage Over the Last 14 Days</div>
        <div class="bars" style="height:64px">
          ${usage.map((u) => `<div class="bar" title="${u.day} · ${countLabel(u.minutes, "minute")}"><i style="height:${Math.round(u.minutes / maxU * 100)}%"></i></div>`).join("") || "<div class='empty'>No usage data yet</div>"}
        </div>

        </div>
        <div class="section-title">Devices</div>
        ${a.devices.length ? a.devices.map((d) => `
          <div class="kv-row"><span class="k">${esc(d.name)}<br><span class="mono" style="font-size:10.5px">${esc(d.mac)}</span></span>
          <span class="v">${badge(d.status === "online" ? "Online" : "Offline", d.status === "online" ? "ok" : "muted")}<br>
          <span class="fine">${esc(d.fw || "")} · ${esc(d.ip || "")}</span></span></div>`).join("")
          : `<p class="fine">This customer has no paired devices.</p>`}

        <div class="section-title">Recent Sign-Ins</div>
        ${a.sessions.length ? a.sessions.map((s) => `
          <div class="kv-row"><span class="k">${esc(s.region || "—")}<br><span class="mono" style="font-size:10.5px">${esc(s.ip)}</span></span>
          <span class="v">${ago(s.last_active)}<br><span class="fine">${esc(s.ua || "")}</span></span></div>`).join("")
          : `<p class="fine">No sign-ins recorded yet.</p>`}

        <div class="section-title">Support Tickets</div>
        ${a.feedback.length ? a.feedback.map((f) => `
          <div class="kv-row"><span class="k">${esc(f.title)}<br><span class="fine">${date(f.created_at)}</span></span>
          <span class="v">${badge((FB_STATUS[f.status] || [f.status])[0], (FB_STATUS[f.status] || ["", "muted"])[1])}</span></div>`).join("")
          : `<p class="fine">This customer has submitted no tickets.</p>`}

        <fieldset ${state.role === "owner" ? "" : "disabled"} style="border:0;padding:0;margin:0"><div class="section-title">Manage Account</div>
        <div class="grid grid-2" style="gap:8px">
          <label class="field"><span class="field-label">Plan</span>
            <select id="dPlan">${Object.keys(PLANS).map((k) => `<option value="${k}" ${a.plan === k ? "selected" : ""}>${PLANS[k]}</option>`).join("")}</select>
          </label>
          <label class="field"><span class="field-label">Status</span>
            <select id="dStatus">${Object.keys(STATUS).map((k) => `<option value="${k}" ${a.status === k ? "selected" : ""}>${STATUS[k][0]}</option>`).join("")}</select>
          </label>
        </div>
        <label class="field" style="margin-top:8px"><span class="field-label">Internal Notes (Staff Only)</span>
          <textarea id="dNotes" style="min-height:64px" placeholder="Example: Discussed renewal by phone.">${esc(a.notes || "")}</textarea>
        </label>
        </fieldset>
      </div>
      <div class="drawer-foot">
        <button class="btn btn-quiet" data-close>Close</button>
        <button class="btn btn-primary" id="dSave" ${state.role === "owner" ? "" : "hidden"}>Save</button>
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
          toast("Account saved.");
          closeDrawer();
          render();
        } catch (e) { toast("Could not save the account. " + e.message, true); }
      });
    });
  }

  /* Devices */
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
            <input type="text" id="devQ" aria-label="Search devices by name, location, MAC address, or customer email" placeholder="Name, location, MAC, or email" value="${esc(s.q)}">
          </span>
          <select id="devStatus" class="select-inline" aria-label="Filter devices by status">
            <option value="">All statuses</option>
            <option value="online" ${s.status === "online" ? "selected" : ""}>Online</option>
            <option value="offline" ${s.status === "offline" ? "selected" : ""}>Offline</option>
          </select>
        </div>
        ${table([
          { title: "Device", render: (r) => `<div><b class="strong">${esc(r.name)}</b><div class="sub mono">${esc(r.mac)}</div>
            ${state.role === "owner" ? `<button class="btn btn-quiet btn-sm" type="button" data-firmware="${esc(r.mac)}"
              aria-label="Firmware updates for ${esc(r.name || r.mac)}">Firmware Updates</button>` : ""}</div>` },
          { title: "Assigned Account", render: (r) => `<div><b class="strong">${esc(r.owner || "Unpaired")}</b><div class="sub">${esc(r.email)}</div></div>` },
          { title: "Placement", render: (r) => state.role === "owner" ?
            `<div data-placement="${r.id}">${window.UI.placementEditor(r)}</div>` : esc(r.placement_note || "—") },
          { title: "Firmware", cls: "mono", render: (r) => esc((r.fw || "—").replace("tfx1-", "v")) },
          { title: "Status", render: (r) => badge(r.status === "online" ? "Online" : "Offline", r.status === "online" ? "ok" : "muted") },
          { title: "IP", cls: "mono", render: (r) => esc(r.ip || "—") },
          { title: "Signal", cls: "num", render: (r) => (r.rssi ? r.rssi + " dBm" : "—") },
          { title: "Last Check-In", cls: "num", render: (r) => ago(r.last_seen) },
          ...(state.role === "owner" ? [{ title: "Actions", render: (r) =>
            r.account_id ? `<a href="/dev/?mac=${encodeURIComponent(r.mac)}">Developer Console</a>` :
            `<button class="btn btn-quiet btn-sm" data-pair="${esc(r.mac)}">Show Pairing Code</button>` }] : []),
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
      mountDrawer(`<div class="drawer-head"><div><h3 id="firmwareTitle">Firmware Updates</h3>
        <p>${esc(device.name)} · ${esc(device.mac)}</p></div>
        <button type="button" class="btn btn-quiet" data-close>Close</button></div>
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
        b.textContent = result.bind.bound ? "Paired" : (result.bind.code || "Waiting for display");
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

  /* Sessions */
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
            <input type="text" id="sessQ" aria-label="Search sessions by IP, email, or region" placeholder="IP, email, or region" value="${esc(s.q)}">
          </span>
          <span class="spacer"></span>
          <span class="badge muted">Read-only · Sign-out integration required</span>
        </div>
        ${table([
          { title: "Account", render: (r) => `<div><b class="strong">${esc(r.name)}</b><div class="sub">${esc(r.email)}</div></div>` },
          { title: "IP", cls: "mono", render: (r) => esc(r.ip || "—") },
          { title: "Region", render: (r) => esc(r.region || "—") },
          { title: "Client", render: (r) => `<span class="fine">${esc(r.ua || "—")}</span>` },
          { title: "Last Active", cls: "num", render: (r) => ago(r.last_active) },
          { title: "Status", render: (r) => r.current ? badge("Signed In", "ok") : badge("Past Session", "muted") },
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

  /* Usage */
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
        <div class="stat"><div class="k">Screen Time in 14 Days</div><div class="v">${(totalMin / 60).toLocaleString("en-US", { minimumFractionDigits: 1, maximumFractionDigits: 1 })}<small>hr</small></div></div>
        <div class="stat"><div class="k">Page Switches</div><div class="v">${num(totalSw)}</div><div class="d">${num(Math.round(totalSw / 12))} per account on average</div></div>
        <div class="stat"><div class="k">API Calls</div><div class="v">${num(totalApi)}</div><div class="d">Subject to quota</div></div>
      </div>

      <div class="card" style="margin-top:14px">
        <div class="card-head"><div><h2>Daily Screen Time</h2><p>Each bar shows total minutes. Hover over a bar for the date.</p></div></div>
        <div class="usage-lg">
          ${d.series.map((x) => `<div class="bar" title="${x.day} · ${countLabel(x.minutes, "minute")} across ${countLabel(x.active_accounts, "account")}">
            <span>${num(x.minutes)}</span><i style="height:${Math.round(x.minutes / (max * 1.15) * 100)}%"></i></div>`).join("")}
        </div>
        <div class="bar-labels">${d.series.map((x, i) => `<span>${i % 2 === 0 ? x.day.slice(5) : ""}</span>`).join("")}</div>
      </div>

      <div class="card">
        <div class="card-head"><div><h2>Top 6 Accounts by Usage</h2><p>Total usage over the last 14 days.</p></div></div>
        ${d.top.map((t) => `
          <div class="plan-row">
            <span class="pn" style="width:120px">${esc(t.name)}</span>
            <span class="pb"><i style="width:${Math.round(t.minutes / maxTop * 100)}%"></i></span>
            <span class="pv" style="width:64px">${num(t.minutes)} min</span>
          </div>`).join("")}
      </div>`;
  }

  /* Support tickets */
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
          <div class="seg" id="fbStatus" role="group" aria-label="Filter tickets by status">
            ${[["", "All"], ...Object.entries(FB_STATUS).map(([key, [label]]) => [key, label])]
              .map(([k, v]) => `<button data-s="${k}" class="${s.status === k ? "on" : ""}" aria-pressed="${s.status === k}">${v}</button>`).join("")}
          </div>
          <select id="fbKind" class="select-inline" aria-label="Filter tickets by type">
            <option value="">All types</option>
            ${Object.keys(KINDS).map((k) => `<option value="${k}" ${s.kind === k ? "selected" : ""}>${KINDS[k][0]}</option>`).join("")}
          </select>
          <span class="search">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="11" cy="11" r="7"></circle><path d="M20 20l-3.5-3.5"></path></svg>
            <input type="text" id="fbQ" aria-label="Search tickets by title, description, or email" placeholder="Title, description, or email" value="${esc(s.q)}">
          </span>
        </div>

        ${d.items.length ? d.items.map((f, i) => `
          <div class="fb-item" data-fb="${i}">
            <div class="t">
              ${badge((KINDS[f.kind] || [f.kind])[0], (KINDS[f.kind] || ["", "muted"])[1])}
              ${esc(f.title)}
              ${badge((FB_STATUS[f.status] || [f.status])[0], (FB_STATUS[f.status] || ["", "muted"])[1])}
              ${f.overdue ? badge("Overdue", "danger") : ""}
            </div>
            <div class="m"><span>${esc(f.name || "—")} · ${esc(f.company || "")}</span><span>${ago(f.created_at)}</span><span>#${f.id}</span></div>
            <div class="b">${esc(f.body || "")}</div>
          </div>`).join("") : `<div class="empty"><b>No matching tickets</b>Change the filters or clear your search.</div>`}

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
        <button class="icon-x" type="button" aria-label="Close ticket details" data-close>
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M6 6l12 12M18 6L6 18"></path></svg>
        </button>
      </div>
      <div class="drawer-body">
        <div class="actions-row" style="margin-bottom:12px">
          ${badge((KINDS[f.kind] || [f.kind])[0], (KINDS[f.kind] || ["", "muted"])[1])}
          ${badge((FB_STATUS[f.status] || [f.status])[0], (FB_STATUS[f.status] || ["", "muted"])[1])}
          ${f.overdue ? badge("Reply Overdue", "danger") : ""}
          <span class="fine">${dt(f.created_at)}</span>
        </div>

        <div class="fb-card">
          <div class="body">${esc(f.body || "No description provided.")}</div>
        </div>

        ${f.reply ? `<div class="section-title">Support Reply</div><div class="fb-card"><div class="body">${esc(f.reply)}</div><p class="fine" style="margin-top:8px">${esc(f.replied_by || "")} · ${dt(f.updated_at)}</p></div>` : ""}

        <fieldset ${state.role === "viewer" ? "hidden disabled" : ""} style="border:0;padding:0;margin:0"><div class="section-title">Manage Ticket</div>
        <label class="field"><span class="field-label">Reply (Visible in the Customer Portal)</span>
          <textarea id="fbReply" placeholder="Example: We fixed the issue. Select your clock face again in Settings.">${esc(f.reply || "")}</textarea>
        </label>
        <label class="field" style="margin-top:8px"><span class="field-label">Status</span>
          <select id="fbState">
            ${Object.keys(FB_STATUS).map((k) => `<option value="${k}" ${f.status === k ? "selected" : ""}>${FB_STATUS[k][0]}</option>`).join("")}
          </select>
        </label>
        </fieldset>
      </div>
      <div class="drawer-foot">
        <button class="btn btn-quiet" data-close>Close</button>
        <button class="btn btn-primary" id="fbSave" ${state.role === "viewer" ? "hidden" : ""}>Save Reply</button>
      </div>`;

    mountDrawer(html, () => {
      $("#fbSave").addEventListener("click", async () => {
        try {
          await api("/api/v1/mch/feedback/update", {
            method: "POST",
            body: { id: f.id, status: $("#fbState").value, reply: $("#fbReply").value },
          });
          toast("Ticket updated.");
          closeDrawer();
          renderFeedback();
        } catch (e) { toast("Could not save the ticket. " + e.message, true); }
      });
    });
  }

  /* Audit log */
  async function renderAudit() {
    if (state.view !== "audit") return;
    const request = ++viewRequest;
    const d = await api("/api/v1/mch/audit?page=" + state.audit.page + "&size=20");
    if (request !== viewRequest) return;
    $("#view").innerHTML = `
      <div class="card">
        <div class="card-head"><div><h2>Activity Log</h2><p>Permanent entries, newest first.</p></div>
          <span class="badge muted">${num(d.total)} total</span></div>
        ${table([
          { title: "Time", cls: "num", render: (r) => dt(r.ts) },
          { title: "Actor", render: (r) => `<span class="mono">${esc(r.actor)}</span>` },
          { title: "Action", render: (r) => badge(r.action, "info") },
          { title: "Target", render: (r) => esc(r.target) },
          { title: "Details", render: (r) => `<span class="fine">${esc(r.detail || "")}</span>` },
          { title: "IP", cls: "mono", render: (r) => esc(r.ip || "—") },
        ], d.items)}
        <div id="auPager"></div>
      </div>`;
    $("#auPager").appendChild(pager(d, (delta) => {
      state.audit.page += delta;
      renderAudit();
    }));
  }

  /* Settings */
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
          <div class="card-head"><div><h2>Plan Definitions</h2><p>Each account's quota updates to its plan allowance at renewal.</p></div></div>
          ${table([
            { title: "Plan", render: (r) => badge(PLANS[r.key] || r.name, "info") },
            { title: "Plan ID", cls: "mono", render: (r) => esc(r.key) },
            { title: "Monthly Quota", cls: "num", render: (r) => countLabel(r.quota, "minute") },
          ], Object.keys(meta.plans).map((k) => ({ key: k, name: meta.plans[k].label, quota: meta.plans[k].quota })))}
          <p class="fine" style="margin-top:12px">Plan changes apply to future billing cycles. Existing usage records are retained.</p>

          <div class="section-title">Coming Soon</div>
          <div class="kv">
            <div class="kv-row"><span class="k">Announcements and Maintenance Mode</span><span class="v"><span class="badge muted">Planned</span></span></div>
            <div class="kv-row"><span class="k">Registration and Ticket Emails</span><span class="v"><span class="badge muted">Requires SMTP</span></span></div>
            <div class="kv-row"><span class="k">SSO and Password Sign-In</span><span class="v"><span class="badge warn">Local Only</span></span></div>
          </div>
        </div>

        <div class="card">
          <div class="card-head"><div><h2>System Information</h2><p>Read-only</p></div></div>
          <div class="kv">
            <div class="kv-row"><span class="k">Backend URL</span><span class="v mono">${esc(st.backend_url || location.origin + "/api/v1")}</span></div>
            <div class="kv-row"><label class="k" for="settingsDevice">Device</label>
              <select id="settingsDevice" class="select-inline">${!target ? `<option value="" selected>${devices.length ? "Select a device" : "No devices available"}</option>` : ""}${devices.map((d) => `<option value="${esc(d.mac)}" ${target?.mac === d.mac ? "selected" : ""}>${esc(d.name)} · ${esc(d.mac)}</option>`).join("")}</select></div>
            <div class="kv-row"><span class="k">Device Firmware</span><span class="v mono">${esc((st.device && st.device.fw) || "—")}</span></div>
            <div class="kv-row"><span class="k">Device Status</span><span class="v">${!target ? "—" : st.device_online ? badge("Online", "ok") : badge("Offline", "muted")}</span></div>
            <div class="kv-row"><span class="k">Data Storage</span><span class="v mono">data/app.db · state.json</span></div>
          </div>
          <div class="actions-row" style="margin-top:14px">
            <button class="btn btn-quiet btn-sm" id="expAccounts">Export Accounts</button>
            <button class="btn btn-quiet btn-sm" id="expFeedback">Export Tickets</button>
            <button class="btn btn-quiet btn-sm" id="expAudit">Export Audit Log</button>
          </div>
          <p class="fine" style="margin-top:10px">Each export includes up to 50 records for reconciliation or backup.</p>
        </div>
      </div>

      <div class="card">
        <div class="card-head"><div><h2>Administrator Password</h2><p>Changing your password immediately signs out all other sessions.</p></div></div>
        <form id="pwForm" style="display:grid;gap:12px;max-width:420px">
          <label class="field"><span class="field-label">Current Password</span>
            <input type="password" id="pwCur" autocomplete="current-password" required></label>
          <label class="field"><span class="field-label">New Password</span>
            <input type="password" id="pwNew" autocomplete="new-password" minlength="8" placeholder="At least 8 characters" required></label>
          <label class="field"><span class="field-label">Confirm New Password</span>
            <input type="password" id="pwNew2" autocomplete="new-password" minlength="8" required></label>
          <div class="actions-row" style="align-items:center">
            <button class="btn btn-primary btn-sm" id="pwSave" type="submit">Save New Password</button>
            <span class="fine" id="pwMsg" role="status"></span>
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
      if (n1.length < 8) return say("The new password must be at least 8 characters.", true);
      if (n1 !== n2) return say("The new passwords do not match.", true);
      if (n1 === cur) return say("Choose a password different from your current one.", true);
      const btn = $("#pwSave");
      btn.disabled = true;
      try {
        await api("/api/v1/auth/password", { method: "POST", body: { current: cur, password: n1 } });
        pf.reset();
        say("Password updated. All other sessions have been signed out.");
        toast("Password updated.");
      } catch (err) {
        say(err.message || "Could not update the password.", true);
      } finally { btn.disabled = false; }
    });

    const grab = async (url, name, map) => {
      const d = await api(url);
      csv(name, [map.head].concat(d.items.map(map.row)));
      toast("Exported " + name);
    };
    $("#expAccounts").addEventListener("click", () => grab("/api/v1/mch/accounts?size=50", "accounts.csv", {
      head: ["ID", "Email", "Name", "Company", "Plan", "Status", "IP"],
      row: (r) => [r.id, r.email, r.name, r.company, r.plan, r.status, r.ip],
    }));
    $("#expFeedback").addEventListener("click", () => grab("/api/v1/mch/feedback?size=50", "feedback.csv", {
      head: ["ID", "Type", "Title", "Status", "Account", "Created"],
      row: (r) => [r.id, r.kind, r.title, r.status, r.email, date(r.created_at)],
    }));
    $("#expAudit").addEventListener("click", () => grab("/api/v1/mch/audit?size=50", "audit.csv", {
      head: ["Time", "Actor", "Action", "Target", "Details"],
      row: (r) => [dt(r.ts), r.actor, r.action, r.target, r.detail],
    }));
  }

  /* Drawers */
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

  /* Rendering */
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
      $("#view").innerHTML = `<div class="card"><div class="empty"><b>Could not load this page</b>${esc(e.message)}</div></div>`;
      $("#backDot").className = "dot off";
      $("#backText").textContent = "Backend connection issue";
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
      $("#modePill").innerHTML = '<span class="dot on"></span>Demo Mode';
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
