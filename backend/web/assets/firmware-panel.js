/* 买家设备概览和商家设备列表共用的单台固件更新面板。 */
(function () {
  const posting = new Set();
  const labels = {
    idle: "No update available", available: "Update available", up_to_date: "Up to date", unsupported: "Online updates unavailable",
    offline: "Device offline", queued: "Waiting for the device", installing: "Updating", succeeded: "Update complete", failed: "Update failed",
  };
  // Messages already stored with upgrade attempts arrive in their original language.
  const messages = {
    "服务器已发送更新，尚未收到设备确认": "Update sent. Waiting for the display to confirm receipt.",
    "设备已接收更新，等待新版固件上线": "The display accepted the update. Waiting for the new firmware to come online.",
    "设备无法校验更新清单": "The display could not verify the update manifest.",
    "设备的更新分区或可用空间不足": "There is not enough space in the update partition.",
    "写入固件或计算摘要失败": "The display could not write or verify the firmware.",
    "下载中断或超时": "The download was interrupted or timed out.",
    "下载的固件摘要不符": "The firmware checksum did not match.",
    "设备无法保存启动记录或启用新分区": "The display could not save the boot record or activate the new partition.",
    "更新被重启打断或新版本未启动": "A restart interrupted the update, or the new firmware did not boot.",
    "设备已运行更新后的版本": "The display is running the updated firmware.",
    "设备未在时限内确认更新，可在设备在线后重试": "The display did not confirm the update in time. Try again when it is online.",
    "设备当前未报告安全更新能力": "The display does not currently report support for secure updates.",
    "设备报告的版本已变化，请重新检查更新": "The display's version changed. Check for updates again.",
    "已发布的固件发生变化，请重新检查更新": "The published firmware changed. Check for updates again.",
    "更新已排队，正在等待设备领取": "The update is queued. Waiting for the display to connect.",
    "设备持续以旧版本同步，未确认接收更新。可手动重试": "The display is still running the previous version and did not confirm receipt. You can retry.",
    "设备重启并确认已运行新版本": "The display restarted and confirmed that the new firmware is running.",
    "设备报告更新失败": "The display reported an update failure.",
    "设备正在下载和校验固件": "The display is downloading and verifying the firmware.",
    "暂无经过校验的已发布固件": "No verified firmware release is available.",
    "设备离线，连接后可检查更新": "The display is offline. Check again once it reconnects.",
    "设备尚未报告安全更新能力或有效版本": "The display has not reported secure update support or a valid firmware version.",
    "设备已是当前发布版本或更高版本": "The display is running the latest release or a newer version.",
    "有新版本可更新": "A newer firmware version is available.",
    "设备已报告目标版本，等待启动自检和运行分区确认": "The new firmware has started. Waiting for its boot check and partition confirmation.",
  };
  const active = (status) => status === "queued" || status === "installing";
  const version = (v) => (v || "—").replace(/^tfx1-/, "v");

  function mount(root, device) {
    const { api } = window.UI;
    const mac = device.mac;
    const url = "/api/v1/admin/firmware?mac=" + encodeURIComponent(mac);
    root.innerHTML = `
      <div class="kv">
        <div class="kv-row"><span class="k">Current version</span><span class="v mono" data-fw="current"></span></div>
        <div class="kv-row"><span class="k">Available version</span><span class="v mono" data-fw="latest">—</span></div>
      </div>
      <div class="firmware-status" role="status" aria-live="polite">
        <strong data-fw="status">Checking versions…</strong>
        <span data-fw="message"></span>
      </div>
      <progress data-fw="progress" max="100" aria-label="Firmware update progress" hidden></progress>
      <p class="fine firmware-notice" data-fw="notice" hidden>Keep the display plugged in and connected to Wi-Fi. It will restart after installation.</p>
      <div class="actions-row">
        <button type="button" class="btn btn-primary" data-fw="update" hidden>Update firmware</button>
        <button type="button" class="btn btn-quiet" data-fw="refresh">Check for updates</button>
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
      const status = waitingForReceipt ? "Waiting for the device to confirm receipt" : labels[f.status] || "Update status";
      const message = messages[f.message] || f.message || "";
      say(status + (hasProgress ? " · " + f.progress + "%" : ""), message === status ? "" : message);
      part("progress").hidden = !hasProgress;
      if (hasProgress) part("progress").value = f.progress;
      part("notice").hidden = !(f.can_update || running || busy);
      update.textContent = f.status === "failed" ? "Retry update" : "Update firmware";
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
        say("Requesting update…", "");
      }
      let failed = false;
      try {
        const result = await api(url, start ? { method: "POST", body: {} } : { cache: "no-store" });
        if (!result.firmware) throw new Error("The server did not return a firmware status.");
        if (root.isConnected && current === sequence) firmware = result.firmware;
      } catch (error) {
        if (root.isConnected && current === sequence) {
          failed = true;
          update.disabled = true;
          say(start ? "Update request unconfirmed" : "Update status unavailable", error.message || "Check again in a moment.");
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
      const name = device.name ? device.name + " (" + mac + ")" : mac;
      if (window.confirm("Update " + name + " to " + version(firmware.latest) + "? The display will restart after installation. Keep it plugged in.")) request(true);
    });
    request();
  }
  window.FirmwarePanel = { mount };
})();
