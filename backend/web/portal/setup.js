/* Read-only examples and the first-run device setup guide. */
(function () {
  const screen = { year: 2026, month: 9, day: 24, hour: 9, minute: 41, second: 0, weekday: 3 };
  const examples = {
    device: [
      ["Quick controls", [["Switch to Weather", "Show the latest forecast on your display", "Switch page"],
        ["Screen diagnostics", "Run the built-in display test", "Run screen test"],
        ["Firmware update", "Check the version installed on your display", "Check for updates"]]],
    ],
    display: [
      ["My Display Pages", [["Page order", "Clock · Weather · Calendar", "Save display pages"]]],
      ["Clock Faces", ["Minimal", "Rings", "Flip"].map((face) => [face, "", "Select " + face])],
      ["Screen", [["Brightness", "60%", "Adjust brightness"]]],
    ],
    "agent-lights": [
      ["Windows Relay", [["Agent status", "Idle · Working · Needs you · Turn complete", "Connect Windows relay"]]],
    ],
    content: [
      ["To-dos", [["Review morning notes", "Example to-do", "Add a to-do"]]],
      ["Alarms & timers", [["Morning alarm", "Weekdays at 7:00 AM", "Add an alarm"], ["Focus timer", "25 minutes", "Start timer"]]],
    ],
    markets: [
      ["Watchlist", [["MSFT", "Microsoft · Example symbol", "Edit watchlist"], ["EUR/USD", "Euro / US dollar", "Add a symbol"]]],
      ["Chart style", [["Line chart", "1-day view", "Change chart style"]]],
    ],
    prefs: [
      ["Location", [["Time zone and city", "New York, US · Eastern Time", "Apply city"], ["Weather", "Partly cloudy · 64 °F", "Refresh weather"]]],
      ["Display preferences", [["Display language", "English", "Change language"], ["Time format", "12-hour", "Change time format"]]],
    ],
    chime: [
      ["Chimes", [["Hourly chime", "English voice", "Play on display"]]],
      ["U.S. Weather Alerts", [["Alert region", "New York · Statewide", "Choose alert region"]]],
    ],
  };

  function renderExample(host, view) {
    const { esc } = window.UI;
    const cards = examples[view].map(([title, rows]) =>
      '<section class="card example-card"><div class="card-head"><h2>' + esc(title) + '</h2></div>' +
      rows.map(([label, value, action]) =>
        '<div class="example-row"><div><b>' + esc(label) + '</b>' +
        (value ? '<p>' + esc(value) + '</p>' : '') + '</div>' +
        '<button type="button" class="btn btn-quiet" data-pair-action>' + esc(action) + '</button></div>').join('') +
      '</section>').join('');

    host.innerHTML =
      '<div class="example-banner"><div><strong>Example device</strong><p>Browse the controls and pair a TF-X1 when you’re ready to use them.</p></div>' +
      '<a class="btn btn-primary" href="#pair">Pair your display</a></div>' +
      (view === "device" ?
        '<div class="example-grid"><figure class="example-stage"><div class="example-hardware">' +
        '<canvas width="240" height="240" aria-label="Example TF-X1 clock at 9:41"></canvas></div>' +
        '<figcaption><strong>TF-X1</strong><span>Clock preview</span></figcaption></figure><div>' + cards + '</div></div>'
        : '<div class="example-sections">' + cards + '</div>');
    const canvas = host.querySelector("canvas");
    if (canvas) window.Preview.drawWeb(canvas, {
      face: "rings", local: screen, pages: { current: "clock", display_order: ["clock", "weather", "calendar"] },
      time_format: "12h", settings: {}, location: {},
    });
  }

  const steps = [
    { view: "prefs", anchor: "setupTimezone", field: "city", title: "Set your city and time zone",
      text: "Enter your city and select Apply city. Your clock, calendar, and alarms will use the local time." },
    { view: "prefs", anchor: "setupWeather", field: "refreshWeather", title: "Check the weather",
      text: "The forecast follows the city you saved. Refresh it here. You can choose a separate U.S. alert region in Chimes & Alerts." },
    { view: "display", anchor: "pageLayoutEditor", field: "pageCatalog", title: "Choose your display pages",
      text: "Select the pages you want and save their order. Keep Weather for the forecast and Clock to choose a clock face." },
  ];

  function createGuide(navigate) {
    const { $ } = window.UI;
    let position = -1;
    let focusOnPaint = false;
    let device = "";

    function close(focus = false) {
      const guide = $("#setupCoach");
      const restore = guide?.contains(document.activeElement);
      guide?.remove();
      $(".setup-highlight")?.classList.remove("setup-highlight");
      position = -1;
      device = "";
      if (focus && restore) $("#startSetup")?.focus();
    }

    function move(index) {
      $("#setupCoach")?.remove();
      $(".setup-highlight")?.classList.remove("setup-highlight");
      position = index;
      focusOnPaint = true;
      navigate(steps[index].view);
    }

    function paint(view, mac) {
      if (position < 0) return;
      const step = steps[position];
      if (!mac || mac !== device || view !== step.view) { close(); return; }
      const anchor = $("#" + step.anchor);
      if (!anchor || $("#setupCoach")) return;
      anchor.classList.add("setup-highlight");
      const coach = document.createElement("aside");
      coach.id = "setupCoach";
      coach.className = "setup-coach";
      coach.setAttribute("aria-labelledby", "coachTitle");
      coach.innerHTML = '<div class="coach-top"><span class="coach-count">Step ' + (position + 1) + ' of ' + steps.length +
        '</span><button type="button" class="coach-dismiss" aria-label="Close setup guide" data-coach="close">×</button></div>' +
        '<h3 id="coachTitle" tabindex="-1">' + step.title + '</h3><p>' + step.text + '</p>' +
        '<div class="coach-actions"><button type="button" class="btn btn-quiet" data-coach="back"' + (position ? '' : ' hidden') +
        '>Back</button><button type="button" class="btn btn-quiet" data-coach="setting">Go to setting</button>' +
        '<button type="button" class="btn btn-primary" data-coach="next">' + (position + 1 === steps.length ? "Done" : "Next") + '</button></div>';
      anchor.after(coach);
      coach.addEventListener("click", (event) => {
        switch (event.target.closest("[data-coach]")?.dataset.coach) {
          case "close": close(true); break;
          case "back": move(position - 1); break;
          case "next": if (position + 1 === steps.length) close(true); else move(position + 1); break;
          case "setting": {
            const field = $("#" + step.field);
            const control = field?.matches("input,button") ? field : field?.querySelector("input,button");
            control?.focus();
            break;
          }
        }
      });
      if (focusOnPaint) {
        focusOnPaint = false;
        $("#coachTitle").focus({ preventScroll: true });
        coach.scrollIntoView({ block: "nearest", behavior: "instant" });
      }
    }

    function start(mac, view) {
      if (!mac) return;
      close();
      device = mac;
      position = 0;
      focusOnPaint = true;
      if (view === "prefs") paint(view, mac);
      else navigate("prefs");
    }

    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && $("#setupCoach") && !$("#pairPrompt").open) close(true);
    });
    return { start, paint, close };
  }

  window.PortalSetup = { renderExample, createGuide };
})();
