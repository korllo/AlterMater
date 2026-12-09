/* Customer portal markets */
(function () {
  "use strict";

  const { $, $$, api, esc, toast } = window.UI;
  const ENDPOINT = "/api/v1/admin/market/";
  const MAX_WATCHLIST = 5;
  const RANGES = ["1D", "5D", "30D", "1M", "6M", "1Y"];
  const CHARTS = { line: "Line", area: "Area", candles: "Candles" };
  const LAYOUTS = { list: "List", detail: "Detail" };
  const SOURCES = { yahoo: "Yahoo Finance", coinbase: "Coinbase", kraken: "Kraken", massive: "Massive",
    twelvedata: "Twelve Data", gold_api: "Gold API" };
  const QUALITIES = { realtime: "Real-time", delayed: "Delayed", eod: "End of day", unknown: "Unknown" };
  const SESSIONS = { PRE: "Pre-market", REGULAR: "Open", POST: "After hours", OVERNIGHT: "Overnight", CLOSED: "Closed", "24H": "Open 24 hours" };
  const KINDS = {
    equity: ["stocks", "Stock"],
    etf: ["etfs", "ETF"],
    index: ["indices", "Index"],
    cryptocurrency: ["crypto", "Crypto"],
    currency: ["forex", "Forex"],
    forex: ["forex", "Forex"],
    mutualfund: ["funds", "Mutual fund"],
    commodity: ["commodities", "Commodity"],
    future: ["commodities", "Futures"],
  };
  const CATEGORIES = {
    all: "All", stocks: "Stocks", etfs: "ETFs", indices: "Indices",
    crypto: "Crypto", forex: "Forex", commodities: "Commodities", funds: "Funds",
  };
  const CATALOG = [
    ["AAPL", "AAPL", "Apple", "equity"],
    ["MSFT", "MSFT", "Microsoft", "equity"],
    ["NVDA", "NVDA", "NVIDIA", "equity"],
    ["SPY", "SPY", "SPDR S&P 500 ETF", "etf"],
    ["QQQ", "QQQ", "Invesco QQQ", "etf"],
    ["^GSPC", "SPX", "S&P 500", "index"],
    ["^IXIC", "IXIC", "Nasdaq Composite", "index"],
    ["BTC-USD", "BTC", "Bitcoin", "cryptocurrency"],
    ["ETH-USD", "ETH", "Ethereum", "cryptocurrency"],
    ["EURUSD=X", "EUR/USD", "Euro / U.S. dollar", "currency"],
    ["GBPUSD=X", "GBP/USD", "British pound / U.S. dollar", "currency"],
    ["JPY=X", "USD/JPY", "U.S. dollar / Japanese yen", "currency"],
    ["XAU/USD", "XAU/USD", "Gold Spot / U.S. dollar", "commodity"],
    ["VFIAX", "VFIAX", "Vanguard 500 Index Fund", "mutualfund"],
  ].map(([id, ticker, name, kind]) => ({ id, ticker, name, kind }));
  const DATE_TIME = new Intl.DateTimeFormat("en-US", {
    month: "short", day: "numeric", year: "numeric",
    hour: "numeric", minute: "2-digit", timeZone: "UTC", timeZoneName: "short",
  });
  const CHART_TIME = new Intl.DateTimeFormat("en-US", {
    hour: "numeric", minute: "2-digit", timeZone: "UTC",
  });
  const CHART_DATE = new Intl.DateTimeFormat("en-US", {
    month: "short", day: "numeric", year: "numeric", timeZone: "UTC",
  });
  const SEARCH_ICON = '<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><circle cx="10.5" cy="10.5" r="5.5"></circle><path d="m15 15 4 4"></path></svg>';
  const ACTION_ICONS = {
    up: '<path d="m7 14 5-5 5 5"></path>',
    down: '<path d="m7 10 5 5 5-5"></path>',
    remove: '<path d="M7 12h10"></path>',
  };

  function priceText(value) {
    if (!Number.isFinite(value)) return "—";
    return value.toLocaleString("en-US", {
      minimumFractionDigits: 2, maximumFractionDigits: Math.abs(value) < 5 ? 6 : 2,
    });
  }

  function symbolText(item) {
    return (item.ticker !== item.id && item.ticker) || CATALOG.find(symbol => symbol.id === item.id)?.ticker || item.id;
  }

  function quoteTime(epoch) {
    if (!Number.isFinite(epoch) || epoch <= 0) return "Unavailable";
    const time = new Date(epoch * 1000);
    return `<time datetime="${time.toISOString()}">${DATE_TIME.format(time)}</time>`;
  }

  function changeText(value) {
    if (!Number.isFinite(value)) return "";
    return `<span class="market-change ${value > 0 ? "rising" : value < 0 ? "falling" : ""}">${value > 0 ? "+" : ""}${value.toFixed(2)}%</span>`;
  }

  function pressedButtons(items, current, attribute) {
    return Object.entries(items).map(([value, title]) =>
      `<button type="button" ${attribute}="${value}" aria-pressed="${value === current}">${title}</button>`).join("");
  }

  function chartMarkup(quote, chart, range) {
    const closes = (quote.candles || []).filter(row => Array.isArray(row) && row.length >= 5 &&
      Number.isFinite(row[0]) && row[0] > 0 && Number.isFinite(row[4])).sort((a, b) => a[0] - b[0]);
    const candles = closes.filter(row => row.slice(1, 4).every(Number.isFinite) &&
      row[2] >= Math.max(row[1], row[4]) && row[3] <= Math.min(row[1], row[4]));
    const series = (quote.series || []).filter(Number.isFinite);
    const timed = chart === "candles" ? candles : closes.length >= series.length ? closes : [];
    const prices = timed.length ? timed.map(row => row[4]) : chart === "candles" ? [] : series;
    if (prices.length < (chart === "candles" ? 1 : 2)) {
      return `<div class="market-chart-empty">${chart === "candles" ? "No OHLC history available." : "No price history available."}</div>`;
    }

    const bounds = chart === "candles" ? candles.flatMap(row => [row[2], row[3]]) : prices;
    const low = Math.min(...bounds);
    const high = Math.max(...bounds);
    const padding = (high - low) * 0.08 || Math.max(Math.abs(high) * 0.005, 0.01);
    const ceiling = high + padding;
    const floor = low - padding;
    const plotLeft = 9, plotRight = 700, plotTop = 17, plotBottom = 183;
    const plotWidth = plotRight - plotLeft;
    const step = plotWidth / prices.length;
    const x = i => chart === "candles" ? plotLeft + (i + 0.5) * step :
      plotLeft + i * plotWidth / (prices.length - 1);
    const y = n => plotTop + (ceiling - n) * (plotBottom - plotTop) / (ceiling - floor);
    const mid = (high + low) / 2;
    const ticks = high === low ? [high] : [high, mid, low];
    const axis = ticks.map(value => `<div class="market-axis-tick" style="top:${y(value) / 2}%">${priceText(value)}</div>`).join("");
    const axisWidth = Math.max(...ticks.map(value => priceText(value).length));
    const grid = ticks.map(value =>
      `<line class="market-gridline" x1="${plotLeft}" y1="${y(value)}" x2="${plotRight}" y2="${y(value)}"></line>`).join("");
    const direction = prices.at(-1) >= prices[0] ? "rising" : "falling";
    let marks = "";
    if (chart === "candles") {
      const width = Math.min(28, Math.max(2, step * 0.62));
      marks = candles.map(([epoch, open, high, low, close], i) => {
        const center = x(i);
        const body = Math.min(y(open), y(close));
        const height = Math.max(1.5, Math.abs(y(close) - y(open)));
        const description = `${DATE_TIME.format(epoch * 1000)}. Open ${priceText(open)}, high ${priceText(high)}, low ${priceText(low)}, close ${priceText(close)}.`;
        return `<g class="market-candle ${close >= open ? "rising" : "falling"}" data-market-candle>
          <title>${description}</title>
          <line x1="${center}" y1="${y(high)}" x2="${center}" y2="${y(low)}"></line>
          <rect x="${center - width / 2}" y="${body}" width="${width}" height="${height}"></rect>
        </g>`;
      }).join("");
    } else {
      const line = prices.map((value, i) => `${i === 0 ? "M" : "L"}${x(i)},${y(value)}`).join(" ");
      if (chart === "area") {
        marks = `<path class="market-area ${direction}" d="${line} L${plotRight},${plotBottom} H${plotLeft} Z"></path>`;
      }
      marks += `<path class="market-line ${direction}" d="${line}"></path>`;
    }

    const dates = timed.length >= 2 ? [timed[0][0], timed.at(-1)[0]] : [];
    const dateFmt = range === "1D" && dates.length &&
      Math.floor(dates[0] / 86400) === Math.floor(dates[1] / 86400) ? CHART_TIME : CHART_DATE;
    const dateAxis = dates.length ? `<div class="market-date-axis" aria-hidden="true">
      <span>${dateFmt.format(dates[0] * 1000)}</span><span>${dateFmt.format(dates[1] * 1000)} UTC</span></div>` : "";
    const description = `${symbolText(quote)} ${range} ${CHARTS[chart].toLowerCase()} chart. ${prices.length} data points. Low ${priceText(low)} and high ${priceText(high)}.`;
    return `<figure class="market-plot" role="img" aria-label="${esc(description)}" data-chart="${chart}">
      <div class="market-plot-grid" aria-hidden="true">
        <svg viewBox="0 0 710 200" preserveAspectRatio="none" focusable="false">${grid}${marks}</svg>
        <div class="market-price-axis" style="width:${axisWidth}ch">${axis}</div>
        ${dateAxis}
      </div>
    </figure>`;
  }

  function mount(host, { mac, scheme, active }) {
    const url = `${ENDPOINT}preferences?mac=${encodeURIComponent(mac)}`;
    let config;
    let selected = "";
    let category = "all";
    let query = "";
    let searchItems = [];
    let searchMessage = "";
    let searchTimer;
    let searchRequest;
    let readRequest;
    let saving = false;
    let closed = false;
    const isActive = () => !closed && active();
    const root = document.createElement("div");
    root.id = "marketsPanel";
    root.dataset.scheme = scheme || "us";
    root.innerHTML = `<section class="card market-loading"><div class="empty" role="status">Loading markets…</div></section>`;
    host.replaceChildren(root);

    function quoteFor(item) {
      return config.market.symbols.find(quote => quote.id === item.id) || item;
    }

    function paintQuote() {
      const activeItem = config.watchlist.find(item => item.id === selected) || config.watchlist[0];
      selected = activeItem?.id || "";
      const card = $("#marketQuote", root);
      if (!activeItem) {
        card.innerHTML = `<div class="market-quote-empty"><h2>Add your first instrument</h2><p>Search or browse categories to start your watchlist.</p></div>`;
        return;
      }
      const quote = quoteFor(activeItem);
      const hasPrice = Number.isFinite(quote.price);
      const title = symbolText(quote);
      const quality = QUALITIES[quote.quality] || QUALITIES.unknown;
      const session = SESSIONS[quote.state] || "Unknown";
      const cached = hasPrice && quote.stale;
      const source = SOURCES[quote.source] || quote.source || "Unavailable";
      card.innerHTML = `
        <div class="market-quote-top">
          <div>
            <h2>${esc(title)}</h2>
            ${quote.name && quote.name !== title ? `<div class="market-quote-name">${esc(quote.name)}</div>` : ""}
          </div>
          <span class="market-session" data-state="${cached ? "cached" : esc(quote.state || "unknown")}">
            <span class="market-sr-only">Trading state: </span>${cached && session !== "Unknown" ? `${session} · Last known` : session}
          </span>
        </div>
        <div class="market-quote-value">${hasPrice ?
          `<strong>${priceText(quote.price)}</strong>${quote.currency ? `<span>${esc(quote.currency)}</span>` : ""}${changeText(quote.pct)}` :
          '<span class="market-quote-unavailable">No quote available</span>'}</div>
        ${chartMarkup(quote, config.settings.chart, config.range)}
        <dl class="market-quote-meta">
          <div><dt>Source</dt><dd>${esc(source)}</dd></div>
          <div><dt>Quote time</dt><dd>${quoteTime(quote.quote_ts)}</dd></div>
          <div><dt>Data quality</dt><dd>${quality}${cached ? ' <span class="market-stale">Cached</span>' : ""}</dd></div>
        </dl>`;
    }

    function actionButton(item, action, bounds) {
      const label = action === "remove" ? `Remove ${symbolText(item)}` : `Move ${symbolText(item)} ${action}`;
      const attr = action === "remove" ? `data-market-remove="${esc(item.id)}"` :
        `data-market-move="${action}" data-market-id="${esc(item.id)}"`;
      return `<button type="button" class="market-icon-action" aria-label="${esc(label)}" title="${esc(label)}"
        ${attr} data-market-focus="${esc(action + ":" + item.id)}" data-market-write ${bounds ? "disabled" : ""}>
        <svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">${ACTION_ICONS[action]}</svg>
      </button>`;
    }

    function paintWatchlist() {
      const list = $("#marketWatchlist", root);
      const items = config.watchlist;
      $("#marketCapacity", root).textContent = `${items.length} / ${MAX_WATCHLIST}`;
      list.innerHTML = items.map((item, i) => {
        const quote = quoteFor(item);
        const title = symbolText(quote);
        return `<li>
          <button type="button" class="market-watch-symbol" data-market-symbol="${esc(item.id)}"
            data-market-focus="${esc("watch:" + item.id)}" aria-pressed="${item.id === selected}">
            <span class="market-watch-name"><b>${esc(title)}</b>${quote.name && quote.name !== title ? `<small>${esc(quote.name)}</small>` : ""}</span>
            <span class="market-watch-price"><b>${priceText(quote.price)}</b>${changeText(quote.pct)}</span>
          </button>
          <div class="market-watch-actions">
            ${actionButton(item, "up", i === 0)}
            ${actionButton(item, "down", i === items.length - 1)}
            ${actionButton(item, "remove", false)}
          </div>
        </li>`;
      }).join("");
      $("#marketWatchEmpty", root).hidden = !!items.length;
    }

    function paintSettings() {
      const settings = config.settings;
      for (const [name, value] of Object.entries({ range: config.range, chart: settings.chart, layout: settings.layout })) {
        $$(`[data-market-${name}]`, root).forEach(button =>
          button.setAttribute("aria-pressed", String(button.getAttribute(`data-market-${name}`) === value)));
      }
      const primary = $("#marketPrimary", root);
      const automatic = config.watchlist[0] ? "Use first on watchlist" : "No instruments on watchlist";
      primary.replaceChildren(new Option(automatic, ""), ...config.watchlist.map(item =>
        new Option(symbolText(quoteFor(item)), item.id)));
      primary.value = settings.primary_symbol || "";
      primary.disabled = config.watchlist.length === 0;
      $("#marketClockOnClose", root).checked = !!settings.clock_on_close;
      paintDisplayOrder();
    }

    function paintDisplayOrder() {
      const order = config.watchlist.slice(0, config.settings.layout === "detail" ? 1 : 3);
      $("#marketDisplayOrder", root).innerHTML = config.clock_active ?
        '<p class="market-display-clock">Clock face · Primary market closed</p>' :
        order.length ? `<ol>${order.map(item =>
          `<li data-market-on-display="${esc(item.id)}">${esc(symbolText(quoteFor(item)))}</li>`).join("")}</ol>` :
        '<p>No instruments on the display.</p>';
    }

    function paintDiscovery(restore) {
      const focused = restore && document.activeElement?.dataset.marketFocus;
      const source = query ? searchItems : CATALOG;
      const matches = source.filter(item => category === "all" || KINDS[item.kind]?.[0] === category);
      const message = searchMessage || (matches.length ? "" : "No instruments found in this category.");
      $("#marketFindStatus", root).textContent = message;
      $("#marketCategories", root).querySelectorAll("button").forEach(button =>
        button.setAttribute("aria-pressed", String(button.dataset.marketCategory === category)));
      $("#marketSearchResults", root).innerHTML = matches.map(item => {
        const added = config.watchlist.some(saved => saved.id === item.id);
        const full = config.watchlist.length >= MAX_WATCHLIST;
        const label = added ? "Added" : full ? "Watchlist full" : "Add";
        const title = symbolText(item);
        const details = [item.name !== title && item.name, KINDS[item.kind]?.[1], item.exchange].filter(Boolean).join(" · ");
        return `<li>
          <div class="market-discover-name"><b>${esc(title)}</b>${details ? `<small>${esc(details)}</small>` : ""}</div>
          <button type="button" class="btn btn-quiet market-add" data-market-add="${esc(item.id)}" data-market-write
            data-market-focus="${esc("add:" + item.id)}" aria-label="${esc(`${label} ${title}`)}" ${added || full ? "disabled" : ""}>${label}</button>
        </li>`;
      }).join("");
      applyWriteLock();
      if (focused?.startsWith("add:")) restoreFocus(focused);
    }

    function applyWriteLock() {
      $$("[data-market-write]", root).forEach(control => {
        if (saving) control.setAttribute("aria-disabled", "true");
        else control.removeAttribute("aria-disabled");
      });
    }

    function restoreFocus(key) {
      if (!key) return;
      const controls = $$("[data-market-focus]", root);
      const target = controls.find(control => control.dataset.marketFocus === key && !control.disabled);
      if (target) {
        target.focus();
        return;
      }
      const id = key.slice(key.indexOf(":") + 1);
      const row = controls.find(control => control.dataset.marketFocus === "watch:" + id);
      (key.startsWith("add:") ? $("#marketSearch", root) : row || controls.find(control => control.dataset.marketSymbol) || $("#marketSearch", root))?.focus();
    }

    function paint(focusKey) {
      paintQuote();
      paintWatchlist();
      paintSettings();
      paintDiscovery();
      restoreFocus(focusKey);
    }

    function saveStatus(message, error = false) {
      const status = $("#marketSaveStatus", root);
      status.textContent = message;
      status.classList.toggle("market-error", error);
    }

    async function save(body, focusKey) {
      if (saving || !isActive() || !config) return;
      readRequest?.abort();
      saving = true;
      applyWriteLock();
      saveStatus("Saving…");
      let message = "Saved.";
      let failed = false;
      try {
        config = await api(url, { method: "POST", body });
      } catch (error) {
        message = error.message;
        failed = true;
        if ((error.status === 409 || error.message === "The watchlist changed. Reload and try again.") && isActive()) {
          try {
            config = error.body?.watchlist ? error.body : await api(url);
            message = "Your watchlist changed and has been refreshed. Try again.";
          } catch {
            // Keep the last visible watchlist so the user can retry the refresh.
          }
        }
      } finally {
        saving = false;
        if (isActive()) {
          const current = document.activeElement;
          paint(current?.dataset.marketFocus || (current === document.body ? focusKey : null));
          saveStatus(message, failed);
          if (failed) toast(message, true);
        }
      }
    }

    function saveWatchlist(items, control) {
      save({ watchlist: items, expected_watchlist: config.watchlist.map(item => item.id) }, control.dataset.marketFocus);
    }

    function queueSearch() {
      const value = $("#marketSearch", root).value.trim();
      if (query === value) return;
      clearTimeout(searchTimer);
      searchRequest?.abort();
      query = value;
      const terms = value.toLowerCase().split(/\s+/);
      const local = query ? CATALOG.filter(item => {
        const description = [item.id, item.ticker, item.name].join(" ").toLowerCase();
        return terms.every(term => description.includes(term));
      }) : [];
      searchItems = local;
      searchMessage = query ? "Searching…" : "";
      paintDiscovery();
      if (!query) return;
      searchTimer = setTimeout(async () => {
        const controller = new AbortController();
        searchRequest = controller;
        try {
          const result = await api(`${ENDPOINT}search?mac=${encodeURIComponent(mac)}&q=${encodeURIComponent(value)}`, { signal: controller.signal });
          if (!isActive() || controller.signal.aborted) return;
          const found = new Map(local.map(item => [item.id, item]));
          (result.items || []).forEach(item => found.set(item.id, item));
          searchItems = [...found.values()];
          searchMessage = "";
        } catch (error) {
          if (!isActive() || controller.signal.aborted) return;
          searchMessage = error.message || "Search is temporarily unavailable.";
        }
        paintDiscovery(true);
      }, 250);
    }

    function renderControls() {
      root.innerHTML = `
        <div class="market-layout">
          <section class="card market-quote-card" aria-label="Selected instrument">
            <div class="market-chart-controls">
              <div id="marketRange" class="market-buttons market-range" role="group" aria-label="Chart range" data-market-write>
                ${pressedButtons(Object.fromEntries(RANGES.map(range => [range, range])), config.range, "data-market-range")}
              </div>
              <div id="marketChart" class="market-buttons market-chart-type" role="group" aria-label="Chart type" data-market-write>
                ${pressedButtons(CHARTS, config.settings.chart, "data-market-chart")}
              </div>
            </div>
            <div id="marketQuote"></div>
          </section>

          <section class="card market-watch-card" aria-labelledby="marketWatchHeading">
            <div class="card-head">
              <div><h2 id="marketWatchHeading">Watchlist</h2><p>Move instruments to change their order on the display.</p></div>
              <span class="market-capacity"><span id="marketCapacity"></span><span class="market-sr-only"> watchlist slots used</span></span>
            </div>
            <ol id="marketWatchlist" class="market-watchlist"></ol>
            <p class="market-empty-note" id="marketWatchEmpty" hidden>Your watchlist is empty.</p>
          </section>

          <section class="card market-discover-card" aria-labelledby="marketDiscoverHeading">
            <div class="card-head"><div><h2 id="marketDiscoverHeading">Find instruments</h2><p>Browse or search by symbol or name.</p></div></div>
            <label class="market-search">${SEARCH_ICON}<input id="marketSearch" type="search" placeholder="Search symbol or name" aria-label="Search symbol or name" autocomplete="off" maxlength="80"></label>
            <div id="marketCategories" class="market-buttons market-categories" role="group" aria-label="Instrument categories">
              ${pressedButtons(CATEGORIES, category, "data-market-category")}
            </div>
            <p id="marketFindStatus" class="market-empty-note" role="status"></p>
            <ul id="marketSearchResults" class="market-discover-list" aria-label="Instruments"></ul>
          </section>

          <section class="card market-settings-card" aria-labelledby="marketSettingsHeading">
            <div class="card-head"><div><h2 id="marketSettingsHeading">Display settings</h2></div></div>
            <div class="market-setting">
              <div>
                <div id="marketLayoutLabel" class="market-setting-label">Screen layout</div>
                <p id="marketLayoutHint">List shows the first three. Detail shows the first instrument.</p>
              </div>
              <div id="marketLayout" class="market-buttons" role="group" aria-labelledby="marketLayoutLabel" aria-describedby="marketLayoutHint" data-market-write>
                ${pressedButtons(LAYOUTS, config.settings.layout, "data-market-layout")}
              </div>
            </div>
            <div class="market-display">
              <span>On your display</span>
              <div id="marketDisplayOrder"></div>
            </div>
            <div class="market-setting">
              <label class="market-setting-label" for="marketPrimary">Primary market</label>
              <select id="marketPrimary" data-market-write></select>
            </div>
            <label class="market-setting market-clock-setting">
              <span>
                <span class="market-setting-label">Clock When Primary Market Closes</span>
                <span class="market-setting-hint">Show your clock face while the primary market is closed.</span>
              </span>
              <input id="marketClockOnClose" type="checkbox" role="switch" data-market-write>
            </label>
          </section>
        </div>
        <div class="market-footer">
          <button id="marketRefresh" type="button" class="btn btn-quiet">Refresh markets</button>
          <p id="marketSaveStatus" role="status"></p>
        </div>`;
      $("#marketSearch", root).addEventListener("input", queueSearch);
      $("#marketPrimary", root).addEventListener("change", event => {
        if (saving) event.target.value = config.settings.primary_symbol || "";
        else save({ settings: { primary_symbol: event.target.value } });
      });
      $("#marketClockOnClose", root).addEventListener("change", event => {
        if (saving) event.target.checked = !!config.settings.clock_on_close;
        else save({ settings: { clock_on_close: event.target.checked } });
      });
      paint();
    }

    async function refresh(manual = false) {
      if (!isActive() || saving || readRequest) return;
      const controller = new AbortController();
      readRequest = controller;
      if (manual) saveStatus("Refreshing…");
      try {
        const oldConfig = config;
        const next = await api(url, { signal: controller.signal });
        if (!isActive() || controller.signal.aborted) return;
        config = next;
        if (!oldConfig) renderControls();
        else if (JSON.stringify(next) !== JSON.stringify(oldConfig)) {
          const focusKey = document.activeElement?.dataset.marketFocus;
          if (oldConfig.range !== next.range || JSON.stringify([oldConfig.settings, oldConfig.watchlist]) !==
              JSON.stringify([next.settings, next.watchlist])) {
            paint(focusKey);
          } else {
            paintQuote();
            paintWatchlist();
            paintDisplayOrder();
            if (focusKey && !focusKey.startsWith("add:")) restoreFocus(focusKey);
          }
        }
        if (manual) saveStatus("Markets refreshed.");
      } catch (error) {
        if (!isActive() || controller.signal.aborted) return;
        if (!config) {
          root.innerHTML = `<div class="card"><div class="empty"><b>Markets are unavailable</b>${esc(error.message)}
            <p><button type="button" class="btn btn-quiet" id="marketRetry">Retry</button></p></div></div>`;
        } else if (manual) {
          saveStatus(error.message, true);
        }
      } finally {
        if (readRequest === controller) readRequest = null;
      }
    }

    root.addEventListener("click", event => {
      const control = event.target.closest("button");
      if (!control || !isActive()) return;
      if (control.id === "marketRetry" || control.id === "marketRefresh") {
        refresh(control.id === "marketRefresh");
        return;
      }
      const { marketCategory, marketSymbol, marketRange, marketChart, marketLayout,
        marketAdd, marketRemove, marketMove, marketId } = control.dataset;
      if (marketCategory) {
        category = marketCategory;
        paintDiscovery();
        return;
      }
      if (marketSymbol) {
        selected = marketSymbol;
        paintQuote();
        $$("[data-market-symbol]", root).forEach(button =>
          button.setAttribute("aria-pressed", String(button.dataset.marketSymbol === selected)));
        return;
      }
      if (saving) return;
      if (marketRange && marketRange !== config.range) save({ range: marketRange });
      if (marketChart && marketChart !== config.settings.chart) save({ settings: { chart: marketChart } });
      if (marketLayout && marketLayout !== config.settings.layout) save({ settings: { layout: marketLayout } });
      if (marketAdd && config.watchlist.length < MAX_WATCHLIST && !config.watchlist.some(item => item.id === marketAdd)) {
        const instrument = (query ? searchItems : CATALOG).find(item => item.id === marketAdd);
        if (instrument) {
          const { id, name, kind } = instrument;
          saveWatchlist([...config.watchlist, { id, name, kind }], control);
        }
      }
      if (marketRemove) saveWatchlist(config.watchlist.filter(item => item.id !== marketRemove), control);
      if (marketMove) {
        const next = config.watchlist.slice();
        const i = next.findIndex(item => item.id === marketId);
        const target = i + (marketMove === "up" ? -1 : 1);
        if (i >= 0 && target >= 0 && target < next.length) {
          [next[i], next[target]] = [next[target], next[i]];
          saveWatchlist(next, control);
        }
      }
    });

    refresh();
    const poll = setInterval(() => {
      if (!document.hidden) refresh();
    }, 30000);
    return () => {
      closed = true;
      clearInterval(poll);
      clearTimeout(searchTimer);
      searchRequest?.abort();
      readRequest?.abort();
    };
  }

  window.PortalMarkets = { mount };
})();
