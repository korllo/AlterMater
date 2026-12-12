/* Read the authenticated state already selected by the host page. */
window.DisplayReport = (() => {
  const names = {
    agent: "Agent Status Lights", clock: "Clock", calendar: "Calendar",
    weather: "Weather", market: "Markets", todo: "To-dos", timer: "Timer",
  };
  const settings = {
    current: "Up to date", pending: "Sync pending", unknown: "No report", offline: "Offline",
  };
  const special = {
    pairing: "Pairing", weather_alert: "Weather alert", market_clock: "Clock · Market closed",
    stale: "Report expired", unknown: "No report", offline: "Offline",
  };
  const label = key => Object.hasOwn(names, key) ? names[key] : "No report";
  const slot = '<div data-display-report role="status" aria-live="polite" aria-atomic="true" hidden></div>';

  function paint(state, mac) {
    const box = document.querySelector("[data-display-report]");
    if (!box) return;
    const report = state?.display_status;
    if (!mac || !report || state.device?.mac !== mac) {
      box.hidden = true;
      box.replaceChildren();
      delete box.dataset.sync;
      return;
    }
    const { sync, screen, target_page: target, reported_page: reported, rendered_page: drawn } = report;
    const revision = Object.hasOwn(settings, sync) ? sync : "unknown";
    const last = screen === "matches" || screen === "different"
      ? label(drawn) : Object.hasOwn(special, screen) ? special[screen] : "No report";
    const details = document.createElement("dl");
    for (const [title, value] of [
      ["Settings", settings[revision]], ["Requested page", label(target)], ["Last drawn", last],
    ]) {
      const key = document.createElement("dt");
      const data = document.createElement("dd");
      key.textContent = title;
      data.textContent = value;
      details.append(key, data);
    }
    const nodes = [details];
    if (screen === "different" && Object.hasOwn(names, reported) && reported !== drawn) {
      const note = document.createElement("p");
      note.textContent = label(reported) + " selected. Waiting for a screen update.";
      nodes.push(note);
    }
    // Suppress identical live announcements on the Portal's three-second poll.
    if (box.dataset.sync === revision && box.textContent === nodes.map(n => n.textContent).join("")) return;
    box.dataset.sync = revision;
    box.hidden = false;
    box.replaceChildren(...nodes);
  }

  function unavailable() {
    const box = document.querySelector("[data-display-report]");
    if (!box || box.hidden || !box.dataset.sync) return;
    delete box.dataset.sync;
    box.textContent = "Display status unavailable";
  }
  return { slot, paint, unavailable };
})();
