/* Customer portal */
(function () {
  const { $, $$, api, toast, esc, ago, date, dt, num, debounce } = window.UI;

  const TITLES = {
    pair: ["Pair your display", "Connect your display to Wi-Fi to get its pairing code."],
    device: ["Device Overview", "See what’s on your display right now."],
    display: ["Display & Clock Faces", "Choose which pages appear, set the clock face, and adjust brightness."],
    "agent-lights": ["Agent Status Lights", "Connect Claude Code or Codex to displays on the same Wi-Fi."],
    content: ["Content", "Manage to-dos, alarms, and timers."],
    markets: ["Markets", "Track prices and choose what your display shows."],
    prefs: ["Preferences", "Set your time zone, weather city, display language, and time format."],
    chime: ["Chimes & Alerts", "Customize hourly chimes and view U.S. weather alerts."],
    profile: ["Profile", "Manage your contact and billing details."],
    security: ["Security & Sign-in", "Manage your password and active sessions."],
    plan: ["Plan & Usage", "See how much you’ve used in this billing period."],
    feedback: ["Feedback & Tickets", "Report a problem or request a feature."],
    help: ["Help Center", "Find answers to common questions."],
  };

  const state = {
    view: "device",
    accountId: null,
    mac: null,
    me: null,
    dev: null,       // /api/v1/admin/state
    webLabels: null,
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

  const AGENT_PAGE_NAME = "Agent Status Lights";
  const pageName = (key) => key === "agent" ? AGENT_PAGE_NAME : state.webLabels?.web?.["page_" + key] || key;
  const faceName = (id) => state.webLabels?.faces?.find((face) => face.id === id)?.name || id;
  const translationRequests = new Map();

  function loadTranslations(locale) {
    if (!translationRequests.has(locale)) {
      const request = api("/api/v1/i18n?locale=" + encodeURIComponent(locale)).catch((error) => {
        translationRequests.delete(locale);
        throw error;
      });
      translationRequests.set(locale, request);
    }
    return translationRequests.get(locale);
  }

  const PAGE_GROUPS = [
    ["Everyday", ["clock", "weather", "calendar"]],
    ["Productivity", ["todo", "timer"]],
    ["Agent", ["agent"]],
    ["Advanced", ["market"]],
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


  /* ---------------- Data ---------------- */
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
    if (!nextMac) {
      $("#devDot").className = "dot neutral";
      $("#devText").textContent = devices.length ? "Select a device" : "No device paired";
    }
    const picker = $("#targetDevice");
    picker.replaceChildren(...devices.map((d) => new Option(deviceOptionLabel(d), d.mac)));
    if (devices.length && !selected) picker.prepend(new Option("Select a device", ""));
    picker.value = state.mac || "";
    picker.hidden = devices.length < 2 && !(devices.length && !selected);

    if (me.name) document.title = me.name + " · TF-X1";
  }

  let nextRead = 0, appliedRead = 0;
  async function loadDevice() {
    const read = ++nextRead, mac = state.mac;
    if (!mac) return;
    const device = await api("/api/v1/admin/state?mac=" + encodeURIComponent(mac));
    const receivedAt = performance.now();
    const webLabels = await loadTranslations("en-US");
    if (mac !== state.mac || read < appliedRead) return;
    appliedRead = read;
    state.dev = device;
    state.devReceivedAt = receivedAt;
    state.webLabels = webLabels;
    const on = !!state.dev.device_online;
    $("#devDot").className = "dot " + (on ? "on" : "off");
    $("#devText").textContent = on ? "Device online" : "Device offline";
    paintOverviewConnection(on);
  }

  async function post(url, body) {
    if (!state.mac) throw new Error("Select a device first.");
    const d = await api(url + "?mac=" + encodeURIComponent(state.mac), { method: "POST", body: body || {} });
    try {
      await loadDevice();
    } catch (e) {
      throw new Error("Request sent. We couldn’t refresh the device status. " + e.message);
    }
    return d;
  }

  function showError(err) {
    toast(err.message || "The action couldn’t be completed.", true);
  }

  /* ---------------- Device Overview ---------------- */
  function wifiGuide() {
    return `<details class="setup-help"><summary>Connect your display to Wi-Fi with your phone</summary>
      <ol><li>Power the display via USB-C. If it’s already set up, hold the touch area for about 3 seconds to reopen Wi-Fi setup.</li>
        <li>In your phone’s Wi-Fi settings, select the hotspot shown on the display and enter the password it shows.</li>
        <li>Open the setup page. If it doesn’t open automatically, enter the address shown on the display in your phone’s browser.</li>
        <li>Select your 2.4 GHz Wi-Fi network, enter its password, and save. After the display restarts, it only needs power.</li></ol>
    </details>`;
  }

  function renderBind(me, nearbyMac = "") {
    setupGuide.close();
    $("#startSetup").hidden = true;
    $("#title").textContent = "Pair your display";
    $("#subtitle").textContent = nearbyMac
      ? "Nearby display " + nearbyMac + " · Confirm ownership with its pairing code."
      : "Connect your display to Wi-Fi, then enter the pairing code shown on its screen.";
    $("#view").innerHTML = `
      <form id="bindForm" class="card bind-card">
        <label class="field"><span class="field-label">Pairing code</span>
          <input type="text" id="bindCode" class="bind-code" placeholder="e.g., KQ7M9P" maxlength="6"
                 autocomplete="off" autocapitalize="characters" spellcheck="false" pattern="(?:[A-Za-z]{4}|[A-Za-z0-9]{6})" required>
        </label>
        <label class="field" style="margin-top:10px"><span class="field-label">Device name (optional)</span>
          <input type="text" id="bindName" placeholder="e.g., Front desk display">
        </label>
        <div class="actions-row" style="margin-top:14px">
          <button type="submit" class="btn btn-primary" id="bindGo">Pair Device</button>
          ${me.devices?.length && state.view !== "pair"
            ? '<button type="button" class="btn btn-quiet" id="bindBack">Back to settings</button>'
            : '<a class="btn btn-quiet" href="#device">Back to overview</a>'}
        </div>
        <p id="bindStatus" class="bind-status" role="status"></p>
        <details class="setup-help"><summary>Can’t find your pairing code?</summary><p>Hold the bottom touch area for about three seconds to see the pairing code in Wi-Fi setup. Connect the display to Wi-Fi before pairing. Codes supplied with older displays still work.</p></details>
        ${wifiGuide()}
        <a class="nearby-link" href="#agent-lights?discover=1">Find a display on Wi-Fi with Windows</a>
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
          method: "POST", body: { code, name: $("#bindName").value.trim(), ...(nearbyMac ? { mac: nearbyMac } : {}) },
        });
        toast("Device paired.");
        const url = new URL(location.href);
        url.searchParams.set("mac", result.device.mac);
        url.hash = "prefs?setup=1";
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
    const text = online ? "Online" : "Offline";
    label.textContent = text;
    $("#overviewDot").className = "dot " + (online ? "on" : "off");
    const badge = $("#overviewBadge");
    badge.className = "badge " + (online ? "ok" : "muted");
    badge.textContent = text;
    $("#setupOffline").hidden = online;
  }

  function bindDeviceName(editor, device) {
    const form = $("form", editor), field = $("input", form), submit = $("button", form);
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      if (submit.disabled) return;
      submit.disabled = true;
      try {
        const updated = await api("/api/v1/portal/devices/name", { method: "POST", body: {
          device_id: device.id, name: field.value, expected_name: device.name || "",
        } });
        if (!editor.isConnected) return;
        device.name = updated.name;
        field.value = $("summary", editor).textContent = updated.name;
        $("#deviceOverviewName").textContent = updated.name;
        const option = Array.from($("#targetDevice").options).find(row => row.value === device.mac);
        if (option) option.textContent = deviceOptionLabel(device);
        editor.open = false;
        toast(state.dev?.device_online ? "Device name saved." : "Name saved. It will sync when the display is online.");
      } catch (error) {
        if (editor.isConnected) showError(error);
      } finally { submit.disabled = false; }
    });
  }

  function bindAgentLink(root, mac) {
    const endpoint = "/api/v1/portal/agent-link?mac=" + encodeURIComponent(mac);
    const create = $("[data-link-create]", root), revoke = $("[data-link-revoke]", root);
    const status = $("[data-link-info]", root), secret = $("[data-link-secret]", root);
    let paired = false, busy = false;
    async function update(action) {
      if (busy) return;
      busy = create.disabled = revoke.disabled = true;
      status.textContent = "Checking pairing…";
      try {
        const info = await api(endpoint, action ? { method: "POST", body: { action } } : undefined);
        if (!root.isConnected) return;
        paired = info.linked;
        secret.hidden = !info.token;
        $("input", secret).value = info.token || "";
        create.textContent = paired ? "Replace pairing token" : "Create pairing token";
        status.textContent = info.token ? "Copy this token into the desktop relay. It is shown once."
          : paired ? "Desktop relay paired." : "No desktop relay paired.";
      } catch (error) {
        status.textContent = error.message;
      } finally {
        create.disabled = busy = false;
        revoke.disabled = !paired;
      }
    }
    root.addEventListener("toggle", () => {
      if (root.open && !status.textContent) update();
    });
    create.addEventListener("click", () => update("create"));
    revoke.addEventListener("click", () => update("revoke"));
    $("input", secret).addEventListener("focus", (e) => e.target.select());
  }

  const DESKTOP_AGENT = "/api/v1/portal/desktop-agent";
  const AGENT_LABELS = { working: "Working", waiting: "Needs you", done: "Turn complete", idle: "Idle" };
  const AGENT_DEVICE_STATES = { thinking: "working", confirm: "waiting", done: "done" };

  function agentLight(target, status, fallback = "Idle") {
    const value = Object.hasOwn(AGENT_LABELS, status) ? status : "idle";
    target.dataset.agentState = value;
    $("span:last-child", target).textContent = value === "idle" ? fallback : AGENT_LABELS[value];
  }

  function overviewAgentLight() {
    const light = $("#overviewAgentLight");
    if (!light) return;
    const value = state.dev?.device_online && state.dev?.agent?.slot === "Hook"
      ? AGENT_DEVICE_STATES[state.dev.agent.state] : "idle";
    agentLight(light, value, "Agent idle");
  }

  function agentRequest() {
    return new URLSearchParams(location.hash.split("?")[1] || "").get("request") || "";
  }

  async function refreshAgentLights(root = $("#desktopAgentPage")) {
    if (!root?.isConnected || root.dataset.busy) return;
    root.dataset.busy = "true";
    const request = agentRequest();
    try {
      let info = await api(DESKTOP_AGENT + (request ? "?request=" + encodeURIComponent(request) : ""));
      if (!root.isConnected) return;
      const status = $("[data-desktop-status]", root);
      if (request) {
        $("[data-desktop-approve]", root).hidden = info.request_state !== "pending";
        status.textContent = info.request_state === "pending" ? "Confirm pairing for the computer you just opened."
          : info.request_state === "approved" ? "Approved. Waiting for the Windows relay to connect…" : "Computer paired.";
        if (info.request_state !== "paired") return;
        history.replaceState(null, "", state.me.devices?.length ? "#agent-lights" : "#agent-lights?discover=1");
        info = await api(DESKTOP_AGENT);
        if (!root.isConnected) return;
      }
      status.textContent = info.online ? "Desktop relay connected."
        : info.linked ? "Desktop relay offline. Open it on your Windows computer." : "No computer paired yet.";
      $("[data-desktop-disconnect]", root).hidden = !info.linked;
      agentLight($("[data-desktop-light]", root), info.state, info.online ? "Idle" : "Offline");
      const agentHelp = $("[data-desktop-hook-help]", root);
      agentHelp.hidden = !info.linked || info.has_recent_events === true;
      $("[data-desktop-no-events]", agentHelp).hidden = !info.online || info.has_recent_events !== false;
      const displays = $("[data-desktop-displays]", root);
      const devices = [...(info.displays || []), ...(info.unbound || []).map(row => ({ ...row, unbound: true }))];
      const signature = JSON.stringify(devices);
      if (signature !== displays.dataset.signature) {
        displays.dataset.signature = signature;
        displays.innerHTML = devices.map(device => `
          <li><div><strong>${esc(device.name || "Nearby TF-X1")}</strong><small>${esc(device.mac)}</small></div>
          ${device.unbound ? `<button type="button" class="btn btn-quiet btn-sm" data-bind-nearby="${esc(device.mac)}">Bind display</button>`
            : `<span class="badge ${device.nearby ? "ok" : "muted"}">${device.nearby ? "On this Wi-Fi" : "Not discovered"}</span>`}</li>`).join("");
      }
      $("[data-desktop-empty]", root).hidden = devices.length > 0;
    } catch (error) {
      if (root.isConnected) $("[data-desktop-status]", root).textContent = error.message;
    } finally { delete root.dataset.busy; }
  }

  function renderAgentLights() {
    $("#view").innerHTML = `
      <section id="desktopAgentPage" class="card">
        <div class="card-head">
          <div><h2>Windows relay</h2><p>Keep the relay open while your Agents are running.</p></div>
          <div class="agent-relay-connection" role="status" data-desktop-status>Checking relay…</div>
        </div>
        <div class="actions-row agent-relay-actions">
          <button class="btn btn-primary btn-sm" data-desktop-approve type="button" hidden>Pair this computer</button>
          <a class="btn btn-primary btn-sm" href="tfx1-agent://connect">Open Windows relay</a>
          <a class="btn btn-quiet btn-sm" href="/downloads/TFX1-Agent-Lights.bat" download>Download Windows relay</a>
          <button class="btn btn-quiet btn-sm" data-desktop-disconnect type="button" hidden>Disconnect computer</button>
        </div>
        <p class="fine agent-relay-help">First time? Download and run the Windows relay once, then confirm pairing here.
          <a href="#display">Add the status page to your display</a>.</p>
        <p class="fine agent-relay-help" data-desktop-hook-help hidden>
          <span data-desktop-no-events hidden>No recent status events from your Agents. </span>
          In Codex, open <strong>Settings → Hooks</strong> and review and trust the TF-X1 hooks before starting a new turn.
        </p>
        <div class="agent-lights-row">
          <div class="agent-current"><strong>Current status</strong>
            <span class="agent-light" data-desktop-light data-agent-state="idle"><span class="agent-light-dot" aria-hidden="true"></span><span>Offline</span></span>
          </div>
          <div class="agent-light-key" role="group" aria-label="Light colors">
            <span class="agent-light" data-agent-state="working"><span class="agent-light-dot" aria-hidden="true"></span><span>Working</span></span>
            <span class="agent-light" data-agent-state="waiting"><span class="agent-light-dot" aria-hidden="true"></span><span>Needs you</span></span>
            <span class="agent-light" data-agent-state="done"><span class="agent-light-dot" aria-hidden="true"></span><span>Turn complete</span></span>
          </div>
        </div>
        <div class="agent-displays">
          <h3>Displays</h3>
          <p class="fine">Keep your computer and displays on the same Wi-Fi. Nearby discovery requires firmware 0.4.11 or later.</p>
          <ul class="agent-display-list" data-desktop-displays></ul>
          <p class="fine" data-desktop-empty>No displays found yet.</p>
        </div>
      </section>
      ${state.mac ? `<details class="card" id="agentLink"><summary>Manual pairing for an older relay</summary>
        <div class="actions-row">
          <button class="btn btn-quiet btn-sm" type="button" data-link-create disabled>Create pairing token</button>
          <button class="btn btn-quiet btn-sm" type="button" data-link-revoke disabled>Disconnect relay</button>
        </div>
        <label class="field" data-link-secret hidden><span class="field-label">Desktop relay token</span>
          <input type="text" readonly autocomplete="off" spellcheck="false">
        </label>
        <p class="fine" role="status" data-link-info></p>
      </details>` : ""}`;
    const root = $("#desktopAgentPage");
    if (state.mac) bindAgentLink($("#agentLink"), state.mac);
    async function action(button, body) {
      button.disabled = true;
      try {
        await api(DESKTOP_AGENT, { method: "POST", body });
        await refreshAgentLights(root);
      } catch (error) { showError(error); }
      finally { button.disabled = false; }
    }
    $("[data-desktop-approve]", root).addEventListener("click", (event) => {
      action(event.currentTarget, { action: "approve", request: agentRequest() });
    });
    $("[data-desktop-disconnect]", root).addEventListener("click", (event) => {
      action(event.currentTarget, { action: "disconnect" });
    });
    $("[data-desktop-displays]", root).addEventListener("click", (event) => {
      const button = event.target.closest("[data-bind-nearby]");
      if (button) renderBind(state.me, button.dataset.bindNearby);
    });
    refreshAgentLights(root);
  }

  function renderDevice() {
    if (state.view !== "device") return;
    const me = state.me || {};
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
          <div class="quick" id="quick" role="group" aria-label="Quick page switching"></div>
          <div class="stage-actions">
            <a class="btn btn-quiet btn-sm" href="#display">Manage display pages</a>
            <a class="agent-light" id="overviewAgentLight" href="#agent-lights" data-agent-state="idle"><span class="agent-light-dot" aria-hidden="true"></span><span>Agent idle</span></a>
          </div>
        </div>

        <div>
          <div class="card">
            <div class="card-head"><div><h2>This Device</h2><p id="deviceOverviewName">${esc(bound.name || "My Display")}</p></div>
              <span id="overviewBadge" class="badge"></span>
            </div>
            <p id="setupOffline" class="offline-note" hidden>The display is offline. Check that it has power, then follow the Wi-Fi steps below.</p>
            <div class="kv">
              <div class="kv-row"><span class="k">Device name</span>
                <details class="device-name-editor" id="deviceNameEditor"><summary>${esc(bound.name || "My Display")}</summary>
                  <form><label class="field"><span class="field-label">Name shown on the display</span>
                    <input type="text" maxlength="32" required value="${esc(bound.name || "")}"></label>
                    <button class="btn btn-primary btn-sm" type="submit">Save name</button>
                    <p class="fine" role="status">Shown on the Status page with firmware 0.4.10 or later.</p>
                  </form>
                </details>
              </div>
              <div class="kv-row"><span class="k">Placement</span>${window.UI.placementEditor(bound)}</div>
              <div class="kv-row"><span class="k">MAC</span><span class="v mono">${esc(mac)}</span></div>
              <div class="kv-row"><span class="k">Signal</span><span class="v">${rssi ? rssi + " dBm" : "—"}</span></div>
              <div class="kv-row"><span class="k">Current clock face</span><span class="v">${esc(face ? faceName(face.id) : "—")}</span></div>
            </div>
            <div class="actions-row" style="margin-top:12px">
              <button class="btn btn-quiet btn-sm" id="btnRefresh">Refresh Preview</button>
              <button class="btn btn-quiet btn-sm" id="btnSelftest">Run Screen Test</button>
              <button class="btn btn-quiet btn-sm" id="bindAnother">Pair Another Device</button>
              <button class="btn btn-quiet btn-sm" id="btnReboot">Restart Device</button>
            </div>
            ${wifiGuide()}
          </div>

          <section class="card">
            <div class="card-head"><h2>Firmware Update</h2></div>
            <div id="deviceFirmware"></div>
          </section>

          <div class="card">
            <div class="card-head"><div><h2>Today</h2><p>To-dos, timer, and next alarm</p></div></div>
            <div class="kv" id="todayKv"></div>
          </div>

          <div class="card">
            <div class="card-head"><div><h2>Need Help?</h2><p>Browse common questions or open a support ticket.</p></div></div>
            <div class="actions-row">
              <button class="btn btn-quiet btn-sm" onclick="location.hash='#help'">Help Center</button>
              <button class="btn btn-quiet btn-sm" onclick="location.hash='#feedback'">Send Feedback</button>
              <button class="btn btn-quiet btn-sm" onclick="location.hash='#plan'">View Plan</button>
            </div>
          </div>
        </div>
      </div>`;

    window.UI.bindPlacement($("#view .placement-editor"), bound, "/api/v1/portal/devices/placement", me.id, () => {
      const option = Array.from($("#targetDevice").options).find(o => o.value === bound.mac);
      if (option) option.textContent = deviceOptionLabel(bound);
    });
    bindDeviceName($("#deviceNameEditor"), bound);
    overviewAgentLight();
    paintOverviewConnection(!!d.device_online);
    window.FirmwarePanel.mount($("#deviceFirmware"), { mac: state.mac, name: bound.name, current: dev.fw || bound.fw });
    drawPreview();
    updatePageButtons($("#quick"), d);
    $("#quick").addEventListener("click", (e) => {
      const b = e.target.closest("[data-p]");
      if (!b) return;
      post("/api/v1/admin/page", { page: b.dataset.p })
        .then(() => { toast("Switched to " + pageName(b.dataset.p)); renderDevice(); })
        .catch((err) => toast("Couldn’t switch pages. " + err.message, true));
    });
    $("#btnRefresh").addEventListener("click", () => { drawPreview(); toast("Preview refreshed."); });
    $("#btnSelftest").addEventListener("click", () => {
      post("/api/v1/admin/command", { cmd: "SELFTEST" }).then(() => toast("Screen test started. Watch the display for 8 seconds.")).catch(showError);
    });
    $("#bindAnother").addEventListener("click", () => renderBind(me));
    $("#btnReboot").addEventListener("click", () => {
      if (!confirm("Restart the device? It takes about 5 seconds and keeps your settings.")) return;
      post("/api/v1/admin/command", { cmd: "REBOOT" }).then(() => toast("Restart requested.")).catch(showError);
    });

    const todos = (d.todos || []).filter((x) => !x.done).length;
    const timers = d.timers || [];
    const tm = timers.length ? timers[timers.length - 1] : null;
    let timerTxt = "Not started";
    if (tm) {
      const r = Math.max(0, tm.live_remain != null ? tm.live_remain : tm.remain_sec);
      timerTxt = String(Math.floor(r / 60)).padStart(2, "0") + ":" + String(r % 60).padStart(2, "0");
    }
    $("#todayKv").innerHTML = `
      <div class="kv-row"><span class="k">Open to-dos</span><span class="v">${todos}</span></div>
      <div class="kv-row"><span class="k">Timer</span><span class="v">${timerTxt}</span></div>
      <div class="kv-row"><span class="k">Next reminder</span><span class="v" id="nextReminder">${esc(nextDescription(d))}</span></div>`;
  }

  function drawPreview() {
    const cv = $("#cv");
    if (!cv || !state.dev || !state.webLabels) return;
    const elapsed = Math.floor((performance.now() - state.devReceivedAt) / 1000);
    const st = Object.assign({}, state.dev, { local: localParts(), server_time: state.dev.server_time + elapsed });
    st.pages = { ...st.pages, current: reportedPage(st) };
    if (st.alert_playback) {
      const age = performance.now() - state.devReceivedAt;
      st.alert_playback = age < 6000 ? { ...st.alert_playback, elapsed_ms: st.alert_playback.elapsed_ms + age } : null;
    }
    window.Preview.drawWeb(cv, st, state.webLabels.device);
  }

  /* ---------------- Display & Clock Faces ---------------- */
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
    const controls = (id, action, name, icon, disabled) =>
      `<button type="button" class="layout-action" data-layout-action="${action}" data-page="${id}"
        aria-label="${esc(name + " " + pageName(id))}" ${disabled || savingLayout ? "disabled" : ""}>
        <span class="layout-action-label">${name}</span><span class="layout-action-icon" aria-hidden="true">${icon}</span></button>`;
    $("#pageOrder").innerHTML = order.map((id, i) => `<li>
      <span class="layout-rank" aria-hidden="true">${i + 1}</span>
      <span class="layout-name">${esc(pageName(id))}${i === 0 ? ' <span class="layout-home">Home</span>' : ""}</span>
      <span class="layout-actions">${controls(id, "up", "Move up", "↑", i === 0)}${controls(id, "down", "Move down", "↓", i === order.length - 1)}${controls(id, "remove", "Remove", "×", order.length === 1)}</span>
    </li>`).join("");
    $("#pageCatalog").innerHTML = PAGE_GROUPS.map(([name, pages]) => `<fieldset><legend>${name}</legend>
      <div class="layout-options">${pages.map(id => `<label><input type="checkbox" data-layout-action="toggle" data-page="${id}"
        ${id === "agent" ? 'aria-describedby="agentPageHint"' : ""}
        ${order.includes(id) ? "checked" : ""} ${savingLayout || (order.length === 1 && id === order[0]) ? "disabled" : ""}>
        ${esc(pageName(id))}</label>`).join("")}</div>
        ${pages.includes("agent") ? '<p class="fine layout-option-hint" id="agentPageHint">A full screen for Working, Needs you, and Turn complete.</p>' : ""}
        </fieldset>`).join("");
    $("#savePages").disabled = !dirty || savingLayout;
    $("#savePages").textContent = savingLayout ? "Saving…" : "Save Display Pages";
    $("#reloadPages").hidden = !layoutDraft;
    $("#reloadPages").disabled = savingLayout;
    $("#layoutCapability").hidden = supported;
    const stale = layoutBase && saved.join() !== layoutBase.join();
    $("#layoutStatus").textContent = layoutNotice || (stale ? "Display pages changed in another session. Discard your draft and reload to continue." : dirty ? "Unsaved changes" : "");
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
      layoutNotice = "Display pages saved.";
      try { await loadDevice(); }
      catch (_) { layoutNotice = "Display pages saved. Waiting for the device status to refresh."; }
    } catch (e) {
      layoutNotice = "Couldn’t save. Your draft is still available. " + e.message;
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
        <div class="card-head"><div><h2 id="layoutTitle">My Display Pages</h2><p>The first page is Home. Tap the display to cycle through pages in order. Keep at least one page.</p></div></div>
        <div class="layout-editor">
          <div><h3 class="layout-heading" id="pageOrderTitle">Page Order</h3>
            <ol class="layout-order" id="pageOrder" aria-labelledby="pageOrderTitle"></ol></div>
          <div><h3 class="layout-heading">Choose Pages</h3><div id="pageCatalog"></div></div>
        </div>
        <div class="layout-footer"><button id="savePages" type="button" class="btn btn-primary">Save Display Pages</button>
          <button id="reloadPages" type="button" class="btn btn-quiet" hidden>Discard Draft and Reload</button>
          <span id="layoutStatus" role="status" aria-live="polite"></span></div>
        <p id="layoutCapability" class="fine">You can save your page order now. It will sync once the display reconnects with firmware that supports custom pages.</p>
      </section>
      <div class="card">
        <div class="card-head"><div><h2>Switch Pages</h2><p>Jump to a saved display page.</p></div></div>
        <div class="quick" id="pg" role="group" aria-label="Switch Pages"></div>
      </div>
      <div class="card" id="clockFaces">
        <div class="card-head"><div><h2>Clock Faces</h2><p>Choose a style for your clock page.</p></div></div>
        <div class="faces-grid" id="faces">
          ${faces.map((f) => `<button class="face-tile ${f.id === d.face ? "on" : ""}" data-f="${f.id}" aria-pressed="${f.id === d.face}">
            <canvas aria-hidden="true" width="240" height="240"></canvas><span>${esc(faceName(f.id))}</span></button>`).join("")}
        </div>
      </div>

      <div class="card">
        <div class="pref-row">
          <div><div class="lbl">Brightness</div><div class="sub">About 60% works well in daylight.</div></div>
          <div style="display:flex;align-items:center;gap:10px">
            <input type="range" id="bright" aria-label="Screen brightness" min="5" max="100" value="${s.brightness || 60}" style="width:180px">
            <span class="fine mono" id="brightVal" style="width:38px;text-align:right">${s.brightness || 60}%</span>
          </div>
        </div>
        <div class="pref-row">
          <div><div class="lbl">Night Dimming</div><div class="sub">Automatically dims to 15% after 10:00 PM.</div></div>
          <button class="switch" id="night" aria-label="Night Dimming" role="switch" aria-checked="${s.night_mode ? "true" : "false"}"><span></span></button>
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
      layoutNotice = "Loading the latest display pages…";
      paintPageEditor();
      try {
        await loadDevice();
        layoutDraft = layoutBase = null;
        layoutNotice = "Display pages reloaded.";
      } catch (e) {
        layoutNotice = "Couldn’t reload. Your draft is still available. " + e.message;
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

    // Clock face thumbnails
    const base = Object.assign({}, d, { alert_playback: null, alarm: null, alert: null, local: localParts(), pages: Object.assign({}, d.pages, { current: "clock" }) });
    $$("#faces .face-tile").forEach((el) => {
      const cv = el.querySelector("canvas");
      window.Preview.drawWeb(cv, { ...base, face: el.dataset.f }, state.webLabels?.device);
      el.addEventListener("click", () =>
        post("/api/v1/admin/face", { face: el.dataset.f })
          .then(() => { toast("Clock face updated."); renderDisplay(); })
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
    setupGuide.paint(state.view, state.mac);
  }

  /* ---------------- Content ---------------- */
  const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
  const minuteLabel = (minutes) => minutes + (minutes === 1 ? " minute" : " minutes");
  const hourLabel = (hours) => hours + (hours === 1 ? " hour" : " hours");

  function deviceTime(utc, d) {
    const shifted = new Date((utc + (d.location?.utc_offset || 0)) * 1000);
    return shifted.toISOString().slice(11, 16);
  }

  function nextDescription(d) {
    const next = d.next_reminder;
    if (!next || !Number.isFinite(next.due)) return "No upcoming reminders";
    const kind = {alarm: "Alarm", timer: "Timer", focus: "Focus"}[next.kind] || "Reminder";
    const minutes = Math.max(0, Math.ceil((next.due - d.server_time) / 60));
    const hours = Math.floor(minutes / 60);
    const days = Math.floor(hours / 24);
    let relative = minutes ? "In " + minuteLabel(minutes) : "Due now";
    if (days) relative = "In " + days + (days === 1 ? " day" : " days") + (hours % 24 ? " " + hourLabel(hours % 24) : "");
    else if (hours) relative = "In " + hourLabel(hours) + (minutes % 60 ? " " + minuteLabel(minutes % 60) : "");
    return kind + " · " + deviceTime(next.due, d) + " · " + relative;
  }

  function alarmCard(d) {
    const alarms = d.alarms || [];
    return `<section class="card">
      <div class="card-head"><div><h2>Alarms</h2><p>Alarms follow the display’s local time.</p></div></div>
      <div class="kv">${alarms.map((a, i) => {
        const days = WEEKDAYS.filter((_, n) => (a.days || []).includes(n));
        return `<div class="alarm-row"><div><strong class="mono">${esc(a.time)}</strong> ${esc(a.label || "")}
          <div class="fine">${days.length === 0 || days.length === 7 ? "Daily" : days.join(", ")}</div></div>
          <button type="button" class="switch" data-alarm-toggle="${i}" role="switch" aria-label="${esc(a.time)} Alarm" aria-checked="${!!a.enabled}"><span></span></button>
          <button type="button" class="btn btn-quiet btn-sm" data-alarm-remove="${i}">Delete</button></div>`;
      }).join("")}</div>
      <form id="alarmForm">
        <div class="alarm-fields">
          <label class="field"><span class="field-label">Time</span><input id="alarmTime" type="time" required></label>
          <label class="field"><span class="field-label">Reminder name (optional)</span><input id="alarmLabel" maxlength="40" placeholder="e.g., End of lunch break"></label>
        </div>
        <fieldset class="day-picker"><legend class="field-label">Repeat on</legend>
          ${WEEKDAYS.map((s, i) => `<label><input type="checkbox" name="day" value="${i}" checked>${s}</label>`).join("")}
        </fieldset>
        <button class="btn btn-primary btn-sm" type="submit">Add Alarm</button>
      </form>
      ${d.device?.reminders ? `<div class="pref-row"><div><div class="lbl">Hide reminder names on the display</div><div class="sub">The calendar page still shows the type and time of the next reminder.</div></div>
        <button class="switch" id="hideLabels" role="switch" aria-label="Hide reminder names on the display" aria-checked="${d.quiet?.hide_labels !== false}"><span></span></button></div>` : ""}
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
      if (!days.length) { toast("Select at least one day.", true); return; }
      change(form.querySelector("button"), "alarm", {action: "add", time: $("#alarmTime").value,
        days, label: $("#alarmLabel").value.trim(), enabled: true});
    };
    $$("[data-alarm-toggle]").forEach(button => button.onclick = () => {
      const a = d.alarms[+button.dataset.alarmToggle];
      change(button, "alarm", {action: "toggle", id: a.id, enabled: !a.enabled});
    });
    $$("[data-alarm-remove]").forEach(button => button.onclick = () => {
      const a = d.alarms[+button.dataset.alarmRemove];
      if (confirm("Delete the " + a.time + " alarm?")) change(button, "alarm", {action: "delete", id: a.id});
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
        <div class="card-head"><div><h2>To-dos</h2><p>The display shows up to 4 items.</p></div></div>
        <div class="kv" id="todos">
          ${todos.length ? todos.map((t, i) => `
            <div class="kv-row">
              <span class="k" style="display:flex;align-items:center;gap:10px">
                <input type="checkbox" data-t="${i}" ${t.done ? "checked" : ""} style="width:16px;height:16px;accent-color:#0071e3">
                <span style="${t.done ? "text-decoration:line-through;color:#86868b" : ""}">${esc(t.text)}</span>
              </span>
            </div>`).join("") : `<div class="empty">No to-dos yet</div>`}
        </div>
        <div class="inline" style="margin-top:12px">
          <input type="text" id="newTodo" placeholder="Add a to-do and press Enter">
          <button class="btn btn-primary" id="addTodo">Add</button>
        </div>
      </div>

      <div class="card">
        <div class="card-head"><div><h2>Timer</h2><p>${d.device?.reminders ? (d.device.local_reminders ? "Timers synced to the display can alert you while it’s offline." : "The display receives timer reminders from the server.") + " On the display’s timer page, press and hold for about one second, then release to start or pause a 25-minute focus session." : "Alerts when the timer ends according to your device settings."}</p></div></div>
        <div style="display:flex;align-items:baseline;gap:10px;margin-bottom:12px">
          <span class="big-time" id="tmVal">00:00</span>
          <span class="fine">${tm && tm.running ? "Running" : tm ? "Paused" : "Not started"}</span>
        </div>
        <div class="quick" id="tmPreset">
          ${[5, 15, 25, 45].map((m) => `<button class="chip" data-m="${m}">${minuteLabel(m)}</button>`).join("")}
        </div>
        <div class="actions-row" style="margin-top:12px">
          <button class="btn btn-quiet btn-sm" id="tmPause">Pause</button>
          <button class="btn btn-quiet btn-sm" id="tmResume">Resume</button>
          <button class="btn btn-quiet btn-sm" id="tmReset">Reset</button>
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
      post("/api/v1/admin/todos", { todos: next }).then(() => { toast("To-do added."); renderContent(); }).catch(showError);
    };
    $("#addTodo").addEventListener("click", add);
    $("#newTodo").addEventListener("keydown", (e) => { if (e.key === "Enter") add(); });

    $$("#tmPreset [data-m]").forEach((b) => b.addEventListener("click", () =>
      post("/api/v1/admin/timer", { action: "start", total_sec: +b.dataset.m * 60, label: "Focus" })
        .then(() => { toast(minuteLabel(+b.dataset.m) + " timer started."); renderContent(); }).catch(showError)));
    $("#tmPause").addEventListener("click", () => post("/api/v1/admin/timer", { action: "pause" }).then(renderContent).catch(showError));
    $("#tmResume").addEventListener("click", () => post("/api/v1/admin/timer", { action: "resume" }).then(renderContent).catch(showError));
    $("#tmReset").addEventListener("click", () => post("/api/v1/admin/timer", { action: "reset" }).then(renderContent).catch(showError));

    if (tm) {
      const r = Math.max(0, tm.live_remain != null ? tm.live_remain : tm.remain_sec);
      $("#tmVal").textContent = String(Math.floor(r / 60)).padStart(2, "0") + ":" + String(r % 60).padStart(2, "0");
    }
  }

  /* ---------------- Preferences ---------------- */
  function renderPrefs() {
    if (state.view !== "prefs") return;
    const d = state.dev || {};
    const s = d.settings || {};
    const loc = d.location || {};
    const seg = (id, items, cur) => `<div class="seg" id="${id}">${items.map((i) =>
      `<button data-k="${i[0]}" class="${i[0] === cur ? "on" : ""}">${esc(i[1])}</button>`).join("")}</div>`;

    const city = window.UI.locationName(loc);
    const weather = d.weather || {};
    const freshCity = weather.city && weather.city === loc.city && weather.updated >= (loc.updated || 0);
    const observed = freshCity && typeof weather.temp === "number";

    $("#view").innerHTML = `
      ${d.device_online ? "" : '<p class="offline-note">Your display is offline. Saved settings sync when it reconnects.</p>'}
      <div class="prefs-locations">
        <div>
          <section class="card" id="setupTimezone" aria-labelledby="timeZoneTitle">
            <div class="card-head"><div><h2 id="timeZoneTitle">Time zone and city</h2><p>Local time is used for the clock, calendar, and alarms.</p></div></div>
            <p class="location-current">${esc(city || "No city set")}${d.offset_label ? " · " + esc(d.offset_label) : ""}</p>
            <form id="cityForm">
              <label class="field" for="city"><span class="field-label">City</span>
                <input type="text" id="city" name="city" placeholder="e.g., New York" autocomplete="off" maxlength="128" required>
              </label>
              <button class="btn btn-primary" id="cityGo" type="submit">Apply city</button>
            </form>
          </section>
        </div>
        <div>
          <section class="card" id="setupWeather" aria-labelledby="weatherSettingsTitle">
            <div class="card-head"><div><h2 id="weatherSettingsTitle">Weather</h2><p>The forecast uses your saved city.</p></div></div>
            <p class="location-current">${observed ? esc(city) + " · " + esc(weather.temp) + " °" + (weather.unit === "F" ? "F" : "C")
              : city ? "Waiting for weather in " + esc(city) : "Set a city to get a forecast"}</p>
            <button class="btn btn-quiet" id="refreshWeather" type="button">Refresh weather</button>
          </section>
        </div>
      </div>
      <section class="card" aria-labelledby="otherPrefsTitle">
        <div class="card-head"><h2 id="otherPrefsTitle">Display preferences</h2></div>
        <div class="pref-row">
          <div><div class="lbl">Display language</div><div class="sub">Changes the menus and labels on the display.</div></div>
          ${seg("lang", [["zh-CN", "Chinese (Simplified)"], ["en-US", "English"]], d.locale)}
        </div>
        <div class="pref-row">
          <div><div class="lbl">Time format</div><div class="sub">Choose how the display shows time.</div></div>
          ${seg("time", [["24h", "24-hour"], ["12h", "12-hour"]], d.time_format || "24h")}
        </div>
        <div class="pref-row">
          <div><div class="lbl">Market colors</div><div class="sub">Choose how the display colors price movements.</div></div>
          ${seg("scheme", [["us", "Green up, red down"], ["cn", "Red up, green down"]], s.color_scheme || "us")}
        </div>
      </section>`;

    const bind = (id, fn) => $$("#" + id + " button").forEach((b) => b.addEventListener("click", () => fn(b.dataset.k)));
    bind("lang", (k) => post("/api/v1/admin/locale", { locale: k }).then(renderPrefs).catch(showError));
    bind("time", (k) => post("/api/v1/admin/patch", { time_format: k }).then(renderPrefs).catch(showError));
    bind("scheme", (k) => post("/api/v1/admin/patch", { settings: { color_scheme: k } }).then(renderPrefs).catch(showError));
    $("#cityForm").addEventListener("submit", async (event) => {
      event.preventDefault();
      const button = $("#cityGo");
      const input = $("#city");
      const value = input.value.trim();
      if (!value || button.disabled) return;
      button.disabled = true;
      try {
        const result = await post("/api/v1/admin/location", { city: value });
        toast((window.UI.locationName(result.location) || "Location") + " saved.");
        if (button.isConnected) { renderPrefs(); $("#cityGo").focus(); }
      } catch (error) {
        showError(error.message === "not found" ? new Error("City not found. Check the spelling and try again.") : error);
        if (input.isConnected) input.focus();
      } finally { button.disabled = false; }
    });
    $("#refreshWeather").addEventListener("click", async (event) => {
      const button = event.currentTarget;
      if (!loc.city && !loc.city_code) { $("#city").focus(); toast("Save a city to refresh the weather."); return; }
      button.disabled = true;
      try {
        await post("/api/v1/admin/weather/refresh");
        toast("Weather refreshed.");
        if (button.isConnected) { renderPrefs(); $("#refreshWeather").focus(); }
      } catch (error) { showError(error); }
      finally { button.disabled = false; }
    });
    setupGuide.paint(state.view, state.mac);
  }

  /* ---------------- Chimes & Alerts ---------------- */
  const PRESETS = [
    ["westminster", "Westminster", "The classic Westminster melody"],
    ["bigben", "Big Ben", "A deep bell that strikes the hour"],
    ["school", "School bell", "Four ascending notes, like a school bell"],
    ["digital", "Digital", "Three short beeps"],
    ["marimba", "Marimba", "A soft marimba arpeggio"],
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
        const messages = { dynamic_ok: "The display finished playing the English alert.", dynamic_fallback: "The display couldn’t download speech and played its built-in English alert.", audio_error: "The display couldn’t play the alert.", muted: "The display is muted." };
        if (messages[diag.speech_result]) feedback.textContent = messages[diag.speech_result];
      }
    }
    const where = region.mode === "manual" ? [region.name, region.state].filter(Boolean).join(" · ") : [window.UI.locationName(loc), loc.cc].filter(Boolean).join(" · ");
    const messages = { outside: "The device city is outside NWS coverage. Choose a U.S. region manually.", pending: "Waiting to check the NWS", error: "The NWS is temporarily unavailable. The next check will retry automatically.", ready: alert ? "Active alerts" : "No active alerts" };
    const rows = [["Monitored region", where || "Location unavailable"], ["Status", messages[status.state] || "Waiting to check the NWS"]];
    if (status.checked) rows.push(["Last successful check", dt(status.checked)]);
    if (alert) rows.push([status.state === "error" ? "Last known alert" : "Highest priority alert", alert.event + " · " + alert.severity + " (" + alert.count + (alert.count === 1 ? " alert)" : " alerts)")],
      ["Affected area", alert.area], ["Summary", alert.headline], ["Estimated end", alert.ends]);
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
          area.replaceChildren(new Option("Select a state or territory", ""), ...Object.entries(alertStates).map(([k,v]) => new Option(v + " · " + k, k)));
          area.value = pref.state || "";
        }
        if (byCounty && area.value) {
          const selected = county.dataset.state === area.value ? county.value : area.value === pref.state ? pref.county : "";
          county.replaceChildren();
          note.textContent = "Loading counties…";
          const { counties } = await api(url + "&state=" + encodeURIComponent(area.value));
          if (seq !== request || !form.isConnected) return;
          county.dataset.state = area.value;
          county.replaceChildren(new Option("Select a county or equivalent", ""), ...Object.entries(counties).map(([k,v]) => new Option(v + " · " + k, k)));
          county.value = selected || "";
          note.textContent = Object.keys(counties).length ? "" : "The NWS has no county list for this region. You can select the entire state or territory.";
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
        if (form.isConnected) { updateAlertSummary(); toast("Alert region saved."); }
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
      <div class="card-head"><div><h2>Do Not Disturb</h2>
        <p>${available ? "Mute sounds during a set period in the device’s local time. Manual previews still play." : "Update the display to 0.4.0 and reconnect it to use these settings."}</p></div></div>
      ${available ? `<form id="quietForm">
        <label class="choice-line"><input type="checkbox" id="quietEnabled" ${q.enabled ? "checked" : ""}>Mute on a daily schedule</label>
        <div class="alarm-fields">
          <label class="field"><span class="field-label">Start</span><input id="quietStart" type="time" required value="${esc(q.start)}"></label>
          <label class="field"><span class="field-label">End</span><input id="quietEnd" type="time" required value="${esc(q.end)}"></label>
        </div>
        <label class="choice-line"><input type="checkbox" id="quietSevere" ${q.allow_severe ? "checked" : ""}>Play sounds for severe or extreme weather alerts</label>
        <button type="submit" class="btn btn-primary btn-sm">Save Do Not Disturb</button>
      </form>
      <div class="pref-row"><div><div class="lbl">Meeting Mute</div><div id="meetingStatus" class="sub" role="status"></div></div>
        <button class="btn btn-quiet btn-sm" type="button" id="meetingToggle"></button></div>` : ""}
    </section>`;
  }

  function updateMeeting() {
    const button = $("#meetingToggle");
    if (!button) return;
    const d = state.dev;
    const end = d.quiet?.meeting_until || 0;
    const active = end > d.server_time;
    $("#meetingStatus").textContent = active ? "Muted until " + deviceTime(end, d) : "Mute the display temporarily for one hour.";
    button.textContent = active ? "Unmute Now" : "Mute for 1 Hour";
  }

  function bindQuiet() {
    const form = $("#quietForm");
    if (!form) return;
    const save = form.querySelector("button");
    form.onsubmit = async e => {
      e.preventDefault();
      const enabled = $("#quietEnabled").checked, start = $("#quietStart").value, end = $("#quietEnd").value;
      if (enabled && start === end) { toast("Choose different start and end times.", true); return; }
      save.disabled = true;
      try {
        await post("/api/v1/admin/quiet", {enabled, start, end, allow_severe: $("#quietSevere").checked});
        toast("Do Not Disturb settings saved.");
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
          <label for="playMode" class="lbl">Display audio mode</label>
          <select id="playMode" ${speech ? "" : "disabled"} aria-label="Display audio mode">
            <option value="voice" ${voiceMode ? "selected" : ""}>English speech</option>
            <option value="tone" ${voiceMode ? "" : "selected"}>Chimes and tones</option>
          </select>
        </div>
        <div class="pref-row">
          <div><div class="lbl">Hourly chime</div><div class="sub">${voiceMode ? "Announces the hour in English using the device’s local time." : "Plays the selected chime on the hour in the device’s local time."}</div></div>
          <button class="switch" id="chimeOn" aria-label="Hourly chime" role="switch" aria-checked="${ch.enabled ? "true" : "false"}"><span></span></button>
        </div>
        <div class="pref-row" style="display:${voiceMode ? "none" : "block"}">
          <div class="lbl">Chime sound</div>
          <div class="sub" style="margin:4px 0 10px">Choose a sound or use Preview to hear it on your display.</div>
          <div class="quick" id="presets" style="flex-wrap:wrap">
            ${PRESETS.map((p) => `<button class="chip ${p[0] === (ch.preset || "westminster") ? "on" : ""}" data-p="${p[0]}" title="${esc(p[2])}">${esc(p[1])}</button>`).join("")}
          </div>
          <p class="fine" style="margin-top:8px" id="presetHint">${esc((PRESETS.find((p) => p[0] === (ch.preset || "westminster")) || PRESETS[0])[2])}</p>
        </div>
        <div class="pref-row">
          <div><div class="lbl">Volume</div><div class="sub">Speaker volume for hourly chimes and alert previews.</div></div>
          <div style="display:flex;align-items:center;gap:10px">
            <input type="range" id="chimeVol" aria-label="Volume" min="0" max="100" value="${ch.volume != null ? ch.volume : 60}" style="width:160px">
            <span class="fine mono" id="chimeVolVal" style="width:38px;text-align:right">${ch.volume != null ? ch.volume : 60}%</span>
          </div>
        </div>
        <div class="pref-row" style="border:0;padding-top:2px">
          <div><div class="sub">Preview the sound on your display at any time.</div></div>
          <button class="btn btn-quiet" id="chimeTest">Preview</button>
        </div>
      </div>

      ${quietCard(d)}
      <div class="card" style="margin-top:14px">
        <div class="card-head">
          <div><h2>U.S. Weather Alerts</h2><p>Choose a region for National Weather Service (NWS) alerts. The display uses its configured city for local time and forecasts.</p></div>
        </div>
        <form id="alertForm">
          <label class="field"><span class="field-label">Alert region</span>
            <select id="alertMode"><option value="auto">Use the device city</option><option value="manual">Choose a U.S. region manually</option></select>
          </label>
          <div id="alertManual" hidden>
            <div class="inline" style="flex-wrap:wrap;margin:10px 0">
              <label class="field"><span class="field-label">State or territory</span><select id="alertState" required></select></label>
              <label class="field"><span class="field-label">Coverage</span><select id="alertScope"><option value="area">Entire state or territory</option><option value="county">Specific county</option></select></label>
              <div id="countyField" hidden><label class="field"><span class="field-label">County or equivalent</span><select id="alertCounty" required></select></label></div>
            </div>
            <span class="fine" id="catalogNote" role="status"></span>
            <button type="button" class="btn btn-quiet btn-sm" id="retryCatalog" hidden>Retry Loading Regions</button>
          </div>
          <div class="actions-row" style="margin:12px 0">
            <button class="btn btn-primary" id="saveAlert">Save Region</button>
            <button type="button" class="btn btn-quiet" id="refreshAlert">Refresh Alerts</button>
            <button type="button" class="btn btn-quiet" id="alertPreview" disabled>Preview English Alert on Display</button>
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
      feedback.textContent = "Preparing English speech…";
      try {
        const result = await post("/api/v1/admin/alert/preview", {});
        preview.dataset.delivery = result.id;
        feedback.textContent = "Preview sent. Waiting for the display to play it.";
      } catch (err) { feedback.textContent = err.message; }
      finally { preview.dataset.sending = ""; updateAlertSummary(); }
    };
    $("#chimeOn").addEventListener("click", () => {
      const on = $("#chimeOn").getAttribute("aria-checked") === "true";
      post("/api/v1/admin/chime", { enabled: !on })
        .then(() => toast(on ? "Hourly chime turned off." : "Hourly chime turned on."))
        .then(renderChime).catch(showError);
    });
    $$("#presets .chip").forEach((b) => b.addEventListener("click", () => {
      const id = b.dataset.p;
      const hint = (PRESETS.find((p) => p[0] === id) || PRESETS[0])[2];
      post("/api/v1/admin/chime", { preset: id, test: true })
        .then(() => {
          $("#presetHint").textContent = hint;
          $$("#presets .chip").forEach((x) => x.classList.toggle("on", x === b));
          toast("Sound updated and preview sent.");
        }).catch(showError);
    }));
    const vol = $("#chimeVol");
    vol.addEventListener("input", () => { $("#chimeVolVal").textContent = vol.value + "%"; });
    vol.addEventListener("change", async () => {
      vol.disabled = true;
      try {
        await post("/api/v1/admin/chime", { volume: +vol.value });
        toast("Volume updated.");
      } catch (err) {
        vol.value = (state.dev.chime || ch).volume;
        if ($("#chimeVol") === vol) $("#chimeVolVal").textContent = vol.value + "%";
        showError(err);
      } finally { vol.disabled = false; }
    });
    $("#chimeTest").addEventListener("click", () =>
      post("/api/v1/admin/chime", { test: true }).then(() => toast("Preview sent to the display.")).catch(showError));
  }

  /* ---------------- Profile ---------------- */
  function renderProfile() {
    if (state.view !== "profile") return;
    const a = state.me || {};
    const statuses = { active: "Active", trial: "Trial", expired: "Expired", suspended: "Suspended" };
    $("#view").innerHTML = `
      <div class="card">
        <div class="card-head"><div><h2>Contact Details</h2><p>Used for billing and customer support.</p></div></div>
        <div class="grid grid-2">
          <label class="field"><span class="field-label">Name</span><input type="text" id="pName" value="${esc(a.name || "")}"></label>
          <label class="field"><span class="field-label">Company</span><input type="text" id="pCompany" value="${esc(a.company || "")}"></label>
          <label class="field"><span class="field-label">Sign-in email</span><input type="email" id="pEmail" readonly value="${esc(a.email || "")}"></label>
          <label class="field"><span class="field-label">Account ID</span><input type="text" value="#${esc(a.id || "")}" disabled></label>
        </div>
        <div class="actions-row" style="margin-top:14px">
          <button class="btn btn-primary" id="pSave">Save Profile</button>
        </div>
      </div>

      <div class="card">
        <div class="card-head"><div><h2>Billing Details</h2><p>See Plan & Usage for your limits and usage.</p></div></div>
        <div class="kv">
          <div class="kv-row"><span class="k">Current plan</span><span class="v">${esc(a.plan_label || a.plan || "—")}</span></div>
          <div class="kv-row"><span class="k">Account status</span><span class="v">${esc(statuses[a.status] || a.status || "—")}</span></div>
          <div class="kv-row"><span class="k">Member since</span><span class="v">${date(a.created_at)}</span></div>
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
        toast("Profile saved.");
        renderProfile();
      } catch (e) { toast("Couldn’t save. " + e.message, true); }
    });
  }

  /* ---------------- Security ---------------- */
  function renderSecurity() {
    if (state.view !== "security") return;
    const a = state.me || {};
    const ss = a.sessions || [];
    $("#view").innerHTML = `
      <div class="card">
        <div class="card-head"><div><h2>Sign-in Activity</h2><p>Sign out any device you don’t recognize.</p></div></div>
        <div class="kv">
          ${ss.length ? ss.map((s) => `
            <div class="kv-row">
              <span class="k">${esc(s.region || "—")}<br><span class="mono" style="font-size:10.5px">${esc(s.ip)}</span></span>
              <span class="v">${esc(s.ua || "")}<br>
                <span class="fine">${ago(s.last_active)}${s.current ? " · Current session" : s.active ? "" : " · Signed out"}</span>
                ${s.current || !s.active ? "" : ` · <span class="link" data-revoke="${s.id}">Sign out</span>`}
              </span>
            </div>`).join("") : `<div class="empty">No sign-in activity yet</div>`}
        </div>
      </div>

      <div class="card">
        <div class="card-head"><div><h2>Change Password</h2><p>After you change your password, sign in again on your other devices.</p></div></div>
        <form id="pwForm" style="display:grid;gap:12px;max-width:420px">
          <label class="field"><span class="field-label">Current password</span>
            <input type="password" id="pwCur" autocomplete="current-password" required></label>
          <label class="field"><span class="field-label">New password</span>
            <input type="password" id="pwNew" autocomplete="new-password" minlength="8" placeholder="At least 8 characters" required></label>
          <label class="field"><span class="field-label">Confirm new password</span>
            <input type="password" id="pwNew2" autocomplete="new-password" minlength="8" required></label>
          <div class="actions-row" style="align-items:center">
            <button class="btn btn-primary btn-sm" id="pwSave" type="submit">Save New Password</button>
            <span class="fine" id="pwMsg"></span>
          </div>
        </form>
        <div class="kv" style="margin-top:16px">
          <div class="kv-row"><span class="k">Sign-in method</span><span class="v">Email and password</span></div>
          <div class="kv-row"><span class="k">Two-step verification</span><span class="v"><span class="badge muted">Unavailable</span></span></div>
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
      if (n1.length < 8) return say("Enter at least 8 characters for the new password.", true);
      if (n1 !== n2) return say("The new passwords don’t match.", true);
      if (n1 === cur) return say("Choose a password different from your current one.", true);
      const btn = $("#pwSave");
      btn.disabled = true;
      try {
        await api("/api/v1/auth/password", { method: "POST", body: { current: cur, password: n1 } });
        pf.reset();
        say("Password updated. Sign in again on your other devices.");
        toast("Password updated.");
      } catch (err) {
        say(err.message || "Couldn’t update your password.", true);
      } finally { btn.disabled = false; }
    });

    $$("[data-revoke]").forEach((b) => b.addEventListener("click", async () => {
      try {
        await api("/api/v1/portal/sessions/revoke", {
          method: "POST", body: { account: state.accountId, session_id: +b.dataset.revoke },
        });
        await loadAccount();
        toast("Session signed out.");
        renderSecurity();
      } catch (e) { toast("The action couldn’t be completed.", true); }
    }));
  }

  /* ---------------- Plan ---------------- */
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
        <h2>${esc(a.plan_label || a.plan || "Trial")} Plan</h2>
        <p>Your allowance resets every 30 days. The display enters read-only mode when you reach your limit.</p>
        <div class="row">
          <span class="num">${num(used)}<small>/ ${num(quota)} minutes</small></span>
          <span style="font-size:12.5px;opacity:.7">${pct}% used</span>
        </div>
        <div class="quota"><i style="width:${pct}%"></i></div>
      </div>

      <div class="card">
        <div class="card-head"><div><h2>Usage Over the Past 14 Days</h2><p>Time the display was on</p></div></div>
        <div class="bars" style="height:96px">
          ${usage.map((u) => `<div class="bar" title="${esc(u.day)} · ${minuteLabel(u.minutes)}"><i style="height:${Math.round(u.minutes / max * 100)}%"></i></div>`).join("")}
        </div>
      </div>

      <div class="card">
        <div class="card-head"><div><h2>My Devices</h2><p>Pair multiple displays with one account.</p></div></div>
        <div class="kv">
          ${(a.devices || []).map((d) => `
            <div class="kv-row"><span class="k">${esc(d.name)}${d.placement_note ? " · "+esc(d.placement_note) : ""}<br><span class="mono" style="font-size:10.5px">${esc(d.mac)}</span></span>
            <span class="v">${d.status === "online" ? `<span class="badge ok">Online</span>` : `<span class="badge muted">Offline</span>`}<br><span class="fine">${esc(d.fw || "")}</span></span></div>`).join("")
            || `<div class="empty">No devices paired yet</div>`}
        </div>
      </div>`;
  }

  /* ---------------- Feedback ---------------- */
  function renderFeedback() {
    if (state.view !== "feedback") return;
    const a = state.me || {};
    const list = a.feedback || [];
    const statusMap = { open: ["Open", "warn"], replied: ["Replied", "ok"], closed: ["Closed", "muted"] };
    const kindMap = { bug: ["Issue", "danger"], feature: ["Feature request", "info"], other: ["Other", "muted"] };

    $("#view").innerHTML = `
      <div class="card">
        <div class="card-head"><div><h2>Send Feedback</h2><p>Include what happened and select the affected device if applicable.</p></div></div>
        <div class="grid grid-2">
          <label class="field"><span class="field-label">Type</span>
            <select id="fbKind">
              <option value="bug">Report an issue</option>
              <option value="feature">Request a feature</option>
              <option value="other">Other</option>
            </select>
          </label>
          <label class="field"><span class="field-label">Affected device</span>
            <select id="fbDev">
              <option value="">None selected</option>
              ${(a.devices || []).map((d) => `<option value="${d.id}">${esc(d.name)}</option>`).join("")}
            </select>
          </label>
        </div>
        <label class="field" style="margin-top:10px"><span class="field-label">Subject</span>
          <input type="text" id="fbTitle" placeholder="e.g., The second hand stopped after I changed the clock face">
        </label>
        <label class="field" style="margin-top:10px"><span class="field-label">Description</span>
          <textarea id="fbBody" placeholder="When did it happen? What were you doing? Did you restart the display?"></textarea>
        </label>
        <div class="actions-row" style="margin-top:12px">
          <button class="btn btn-primary" id="fbSend">Submit</button>
          <span class="fine">We reply within 24 hours on business days.</span>
        </div>
      </div>

      <div class="card">
        <div class="card-head"><div><h2>My Tickets</h2><p>${list.length} ${list.length === 1 ? "ticket" : "tickets"}</p></div></div>
        ${list.length ? list.map((f) => `
          <div class="ticket">
            <div class="h">
              <span class="badge ${(kindMap[f.kind] || ["", "muted"])[1]}">${esc((kindMap[f.kind] || [f.kind])[0])}</span>
              <b>${esc(f.title)}</b>
              <span class="badge ${(statusMap[f.status] || ["", "muted"])[1]}">${esc((statusMap[f.status] || [f.status])[0])}</span>
              <span class="fine" style="margin-left:auto">${date(f.created_at)}</span>
            </div>
            <div class="body">${esc(f.body || "")}</div>
            ${f.reply ? `<div class="rep"><b>Support reply: </b>${esc(f.reply)}<div class="fine" style="margin-top:4px">${esc(f.replied_by || "")} · ${dt(f.updated_at)}</div></div>` : ""}
          </div>`).join("") : `<div class="empty"><b>No tickets yet</b>Use the form above to contact support.</div>`}
      </div>`;

    $("#fbSend").addEventListener("click", async () => {
      const title = $("#fbTitle").value.trim();
      if (!title) { toast("Enter a subject.", true); return; }
      try {
        await api("/api/v1/portal/feedback", {
          method: "POST",
          body: {
            account: state.accountId, kind: $("#fbKind").value, title,
            body: $("#fbBody").value.trim(), device_id: $("#fbDev").value || null,
          },
        });
        await loadAccount();
        toast("Ticket submitted. We’ll get back to you soon.");
        renderFeedback();
      } catch (e) { toast("Couldn’t submit your ticket. " + e.message, true); }
    });
  }

  /* ---------------- Help ---------------- */
  function renderHelp() {
    if (state.view !== "help") return;
    const faqs = [
      ["What should I do if my display goes dark?", "Check that the display has power. In Device Overview, select Run Screen Test. If markers appear in all four corners, check the brightness and Night Dimming settings."],
      ["How do I reconnect after changing my Wi-Fi?", "Hold the touch button on the back for 3 seconds to start setup. Connect your phone to the display’s hotspot (such as TF-X1-xxxx), then open 192.168.4.1 to enter your new Wi-Fi settings."],
      ["Why are market quotes delayed?", "The local server uses public market data sources. Stock quotes are usually real-time or delayed by up to 15 minutes. Check the timestamp at the top of each card."],
      ["Can I add a custom clock face?", "The display includes six built-in faces. Submit a feature request for a custom face with your brand colors or logo, and we’ll review it."],
      ["What happens when I reach my plan limit?", "The display enters read-only mode. The clock and to-dos still work, and market and weather updates resume when you renew."],
    ];
    $("#view").innerHTML = `
      <div class="card">
        <div class="card-head"><div><h2>Frequently Asked Questions</h2><p>If you need more help, open a ticket and include the device name.</p></div></div>
        ${faqs.map(([q, a]) => `<details class="faq-item"><summary>${esc(q)}</summary><p>${esc(a)}</p></details>`).join("")}
      </div>
      <div class="card">
        <div class="card-head"><div><h2>Contact Us</h2><p>Weekdays, 9:00 AM–6:00 PM ET</p></div></div>
        <div class="kv">
          <div class="kv-row"><span class="k">Support email</span><span class="v mono">support@tfx1.dev</span></div>
          <div class="kv-row"><span class="k">Average response time</span><span class="v">4 hours</span></div>
        </div>
        <div class="actions-row" style="margin-top:12px">
          <button class="btn btn-quiet btn-sm" onclick="location.hash='#feedback'">Open a Ticket</button>
        </div>
      </div>`;
  }

  /* ---------------- Navigation ---------------- */
  let closeMarkets;
  function renderMarkets() {
    const version = routeVersion;
    const mac = state.mac;
    closeMarkets = window.PortalMarkets.mount($("#view"), {
      mac,
      scheme: state.dev?.settings?.color_scheme,
      active: () => version === routeVersion && state.mac === mac && location.hash === "#markets",
    });
  }

  const DEVICE_VIEWS = ["device", "display", "content", "markets", "prefs", "chime"];
  const setupGuide = window.PortalSetup.createGuide((view) => {
    if (location.hash === "#" + view && state.view === view) setupGuide.paint(view, state.mac);
    else location.hash = view;
  });
  const RENDER = {
    device: renderDevice, "agent-lights": renderAgentLights, display: renderDisplay, content: renderContent, markets: renderMarkets,
    prefs: renderPrefs, chime: renderChime, profile: renderProfile, security: renderSecurity,
    plan: renderPlan, feedback: renderFeedback, help: renderHelp,
  };

  let routeVersion = 0;
  function showLoadFailure(error, retry) {
    $("#view").innerHTML = `<div class="card"><div class="empty"><b>Temporarily unavailable</b>${esc(error.message)}
      <p><button type="button" class="btn btn-quiet" id="retryLoad">Retry</button></p></div></div>`;
    $("#retryLoad").addEventListener("click", retry, { once: true });
  }

  async function route() {
    const version = ++routeVersion;
    if ($("#pairPrompt").open) $("#pairPrompt").close();
    closeMarkets?.();
    closeMarkets = null;
    const hash = (location.hash || "#device").slice(1);
    const [v, query] = hash.split("?");
    const params = new URLSearchParams(query);
    const startAfterPair = v === "prefs" && params.get("setup") === "1";
    const discover = v === "agent-lights" && (params.get("discover") === "1" || agentRequest());
    state.view = Object.hasOwn(TITLES, v) ? v : "device";
    $$(".nav-item").forEach((b) => {
      b.classList.toggle("on", b.dataset.view === state.view);
      if (b.dataset.view === state.view) b.setAttribute("aria-current", "page");
      else b.removeAttribute("aria-current");
    });
    $("#title").textContent = TITLES[state.view][0];
    $("#subtitle").textContent = TITLES[state.view][1];
    if (state.view === "markets" || $("#marketsPanel")) {
      $("#view").innerHTML = '<div class="card"><p class="empty" role="status">Loading…</p></div>';
    }
    try {
      await loadAccount(version);
      if (version !== routeVersion) return;
      if (DEVICE_VIEWS.includes(state.view)) await loadDevice();
      if (version !== routeVersion) return;
      const hasDevices = !!state.me.devices?.length;
      const deviceView = DEVICE_VIEWS.includes(state.view) || state.view === "agent-lights";
      $("#startSetup").hidden = !state.mac || !deviceView;
      if (state.view === "pair") { renderBind(state.me); return; }
      if (discover && !hasDevices) {
        setupGuide.close();
        $("#title").textContent = "Find your display";
        $("#subtitle").textContent = "Use the Windows relay to find a TF-X1 on your Wi-Fi network.";
        renderAgentLights();
        return;
      }
      if (!state.mac && deviceView) {
        setupGuide.close();
        if (hasDevices) {
          $("#view").innerHTML = '<div class="card"><div class="empty"><b>This device isn’t on your account</b>Select a device above to view it.</div></div>';
        } else {
          if (state.view === "device") $("#subtitle").textContent = "Explore what you can do with a TF-X1.";
          window.PortalSetup.renderExample($("#view"), state.view);
        }
        return;
      }
      if (state.view !== "prefs" && state.view !== "display") setupGuide.close();
      (RENDER[state.view] || renderDevice)();
      if (startAfterPair && state.mac) {
        history.replaceState(null, "", "#prefs");
        setupGuide.start(state.mac, state.view);
      }
    } catch (e) {
      if (version !== routeVersion) return;
      showLoadFailure(e, route);
    }
  }

  async function boot() {
    let who;
    try { who = await api("/api/v1/auth/me"); }
    catch (e) { showLoadFailure(e, boot); return; }
    const qs = new URLSearchParams(location.search);
    if (!who.authed && !who.demo) {
      const login = new URL("/portal/login.html", location.origin);
      const mac = qs.get("mac");
      if (mac) login.searchParams.set("mac", mac);
      login.hash = location.hash;
      location.href = login.toString();
      return;
    }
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
    $(".portal-skip").addEventListener("click", (event) => {
      event.preventDefault();
      $("#mainContent").focus();
    });
    $("#startSetup").addEventListener("click", () => setupGuide.start(state.mac, state.view));
    const pairPrompt = $("#pairPrompt");
    $("#view").addEventListener("click", (event) => {
      if (event.target.closest("[data-pair-action]") && !state.me?.devices?.length && !pairPrompt.open) {
        pairPrompt.showModal();
      }
    });
    $("#promptPair").addEventListener("click", () => pairPrompt.close());

    if (who.demo) try {
      const d = await api("/api/v1/portal/accounts");
      const sel = $("#who");
      sel.innerHTML = d.items.map((a) =>
        `<option value="${a.id}" ${a.id === state.accountId ? "selected" : ""}>${esc(a.name)} · ${esc(a.company || a.email)}</option>`).join("");
      sel.addEventListener("change", () => {
        localStorage.setItem("portal.account", sel.value);
        location.href = "/?account=" + encodeURIComponent(sel.value) + location.hash;
      });
    } catch (e) { /* ignore */ }

    $("#targetDevice").addEventListener("change", (e) => {
      const url = new URL(location.href);
      url.searchParams.set("mac", e.target.value);
      location.href = url.toString();
    });
    await route();

    // Update the preview every second so the second hand keeps moving.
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
        if (state.view === "agent-lights") { await refreshAgentLights(); return; }
        await loadDevice();
        if (state.view === "chime") { updateAlertSummary(); updateMeeting(); }
        if (state.view === "display" && $("#pageLayoutEditor") && state.dev) {
          paintPageEditor();
          updatePageButtons($("#pg"), state.dev);
          $("#clockFaces").hidden = !savedPages(state.dev).includes("clock");
        }
        if (state.dev && state.view === "device") {
          drawPreview();
          overviewAgentLight();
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
