/* Developer console copy and access to the shared device localization catalog. */
(function (global) {
  const TEXT = {
    online: "Online",
    offline: "Offline",
    ov_title: "Overview",
    ov_sub: "One screen, one console. Changes apply instantly.",
    ov_page: "Current page",
    ov_fw: "Firmware",
    ov_signal: "Signal",
    ov_seen: "Last seen",
    ov_todo_n: "Open to-dos",
    ov_timer: "Timer",
    ov_next_alarm: "Next alarm",
    dsp_title: "Display",
    dsp_sub: "Pages, clock faces, and display settings.",
    scheme_us: "Green up",
    scheme_cn: "Red up",
    h24: "24-hour",
    h12: "12-hour",
    cnt_title: "Content",
    cnt_sub: "To-dos, timers and alarms.",
    todo_empty: "Nothing here yet",
    timer_idle: "Not started",
    timer_running: "Running",
    timer_paused: "Paused",
    alarm_add: "Add alarm",
    alarm_empty: "No alarms yet",
    alarm_label_ph: "Label, e.g. Wake up",
    alarm_time: "Time",
    alarm_days: "Repeat",
    every_day: "Every day",
    mkt_title: "Markets",
    mkt_sub: "US stocks, ETFs, indices, and crypto via the local proxy.",
    mkt_empty: "No symbols yet",
    dev_title: "Device",
    dev_sub: "Identity, connectivity and maintenance.",
    dev_mac: "MAC address",
    dev_fw: "Firmware",
    dev_backend: "Backend",
    dev_rssi: "Wi-Fi signal",
    dev_seen: "Last seen",
    dev_link: "Link latency",
    dg_sync: "sync",
    dg_render: "render",
    c_cancel: "Cancel",
    c_save: "Save",
    c_none: "—",
    c_loading: "Loading…",
    c_failed: "Something went wrong",
    c_added: "Added",
    c_applied: "Applied",
    c_min: "min",
    c_days_ago: "min ago",
    device_unlisted: "This device is no longer listed. Choose another device.",
    device_waiting: "Waiting for a device to connect.",
    devices_failed: "Could not load devices. Refresh to try again.",
  };

  const localeRequests = new Map();

  function loadLocale(locale) {
    if (!localeRequests.has(locale)) {
      const request = fetch("/api/v1/i18n?locale=" + encodeURIComponent(locale))
        .then((response) => {
          if (!response.ok) throw new Error("Could not load language data.");
          return response.json();
        })
        .catch((error) => {
          localeRequests.delete(locale);
          throw error;
        });
      localeRequests.set(locale, request);
    }
    return localeRequests.get(locale);
  }

  function faceName(copy, id) {
    return (copy.faces || []).find((face) => face.id === id)?.name || id;
  }

  global.DeveloperUI = {
    text: (key) => TEXT[key] || key,
    loadLocale,
    faceName,
  };
})(window);
