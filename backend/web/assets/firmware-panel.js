/* 买家设备概览和商家设备列表共用的单台固件更新面板。 */
(function () {
  const posting = new Set();
  const labels = {
    idle: "暂无更新", available: "有新版本", up_to_date: "已是最新版本", unsupported: "暂不支持在线更新",
    offline: "设备离线", queued: "等待设备接收", installing: "正在更新", succeeded: "更新成功", failed: "更新失败",
  };
  const active = (status) => status === "queued" || status === "installing";
  const version = (v) => (v || "—").replace(/^tfx1-/, "v");

  function mount(root, device) {
    const { api } = window.UI;
    const mac = device.mac;
    const url = "/api/v1/admin/firmware?mac=" + encodeURIComponent(mac);
    root.innerHTML = `
      <div class="kv">
        <div class="kv-row"><span class="k">当前版本</span><span class="v mono" data-fw="current"></span></div>
        <div class="kv-row"><span class="k">可用版本</span><span class="v mono" data-fw="latest">—</span></div>
      </div>
      <div class="firmware-status" role="status" aria-live="polite">
        <strong data-fw="status">正在读取版本…</strong>
        <span data-fw="message"></span>
      </div>
      <progress data-fw="progress" max="100" aria-label="设备更新进度" hidden></progress>
      <p class="fine firmware-notice" data-fw="notice" hidden>更新期间请保持供电和网络连接。安装完成后，小屏会自动重启。</p>
      <div class="actions-row">
        <button type="button" class="btn btn-primary" data-fw="update" hidden>更新固件</button>
        <button type="button" class="btn btn-quiet" data-fw="refresh">检查更新</button>
      </div>`;
    const part = (key) => root.querySelector('[data-fw="' + key + '"]');
    const update = part("update"), refresh = part("refresh");
    let firmware, timer, sequence = 0;
    part("current").textContent = version(device.current);
    function say(status, message) {
      if (part("status").textContent !== status) part("status").textContent = status;
      if (part("message").textContent !== message) part("message").textContent = message;
    }
    function paint() {
      const f = firmware;
      const busy = posting.has(mac);
      const running = active(f.status);
      const hasProgress = f.status === "installing" && Number.isInteger(f.progress) && f.progress >= 0 && f.progress <= 100;
      part("current").textContent = version(f.current || device.current);
      part("latest").textContent = version(f.latest);
      const waitingForReceipt = f.status === "installing" && f.delivery_confirmed === false && !hasProgress;
      const status = waitingForReceipt ? "等待设备确认" : labels[f.status] || "更新状态";
      say(status + (hasProgress ? " · " + f.progress + "%" : ""), f.message === status ? "" : (f.message || ""));
      part("progress").hidden = !hasProgress;
      if (hasProgress) part("progress").value = f.progress;
      part("notice").hidden = !(f.can_update || running || busy);
      update.textContent = f.status === "failed" ? "重试更新" : "更新固件";
      update.hidden = !f.can_update && !busy;
      update.disabled = !f.can_update || running || busy;
      refresh.disabled = busy;
    }
    async function request(start = false) {
      if (!root.isConnected) return;
      const current = ++sequence;
      clearTimeout(timer);
      refresh.disabled = true;
      if (start) {
        posting.add(mac);
        update.disabled = true;
        say("正在提交更新…", "");
      }
      let failed = false;
      try {
        const result = await api(url, start ? { method: "POST", body: {} } : { cache: "no-store" });
        if (!result.firmware) throw new Error("未收到固件状态");
        if (root.isConnected && current === sequence) firmware = result.firmware;
      } catch (error) {
        if (root.isConnected && current === sequence) {
          failed = true;
          update.disabled = true;
          say(start ? "未确认更新请求" : "暂时无法读取更新状态", error.message || "请稍后检查更新。");
        }
      } finally {
        if (start) posting.delete(mac);
        if (root.isConnected && current === sequence) {
          if (!failed) paint();
          refresh.disabled = posting.has(mac);
          const delay = failed || !firmware || active(firmware.status) || refresh.disabled ? 3000 : 15000;
          timer = setTimeout(() => request(), delay);
        }
      }
    }
    refresh.addEventListener("click", () => request());
    update.addEventListener("click", () => {
      if (update.disabled || !firmware?.can_update || posting.has(mac)) return;
      const name = device.name ? device.name + "（" + mac + "）" : mac;
      if (window.confirm("将" + name + "更新到 " + version(firmware.latest) + "？安装完成后会自动重启。请保持小屏供电。")) request(true);
    });
    request();
  }
  window.FirmwarePanel = { mount };
})();
