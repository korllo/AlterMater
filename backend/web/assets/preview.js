/* 240×240 设备画面预览 · 表盘库版
 * 布局常量与固件 ui.h 保持一致；数字用七段/点阵几何绘制，不依赖字体。
 */
(function (global) {
  const C = {
    bg: "#0b0f14", card: "#141b24", cardEdge: "#232c38", seam: "#080b0f",
    txt: "#e6edf3", dim: "#8b949e", faint: "#4d5763", track: "#1b232e",
    acc: "#39d0a8", blue: "#58a6ff", purple: "#a371f7", cyan: "#39c5cf",
    amber: "#e3b341", green: "#39d0a8", red: "#f85149", orange: "#db6d28",
    off: "#3a424d",
  };

  const STATE_COLOR = {
    idle: C.blue, thinking: C.purple, writing: C.cyan, running: C.amber,
    done: C.green, error: C.red, confirm: C.orange, off: C.off,
  };

  const SEG = [0x3f, 0x06, 0x5b, 0x4f, 0x66, 0x6d, 0x7d, 0x07, 0x7f, 0x6f];

  const PIX = {
    "0": [0b111, 0b101, 0b101, 0b101, 0b111],
    "1": [0b010, 0b110, 0b010, 0b010, 0b111],
    "2": [0b111, 0b001, 0b111, 0b100, 0b111],
    "3": [0b111, 0b001, 0b111, 0b001, 0b111],
    "4": [0b101, 0b101, 0b111, 0b001, 0b001],
    "5": [0b111, 0b100, 0b111, 0b001, 0b111],
    "6": [0b111, 0b100, 0b111, 0b101, 0b111],
    "7": [0b111, 0b001, 0b001, 0b001, 0b001],
    "8": [0b111, 0b101, 0b111, 0b101, 0b111],
    "9": [0b111, 0b101, 0b111, 0b001, 0b111],
    ":": [0, 0b010, 0, 0b010, 0],
  };

  function rr(ctx, x, y, w, h, r) {
    ctx.beginPath();
    ctx.moveTo(x + r, y);
    ctx.arcTo(x + w, y, x + w, y + h, r);
    ctx.arcTo(x + w, y + h, x, y + h, r);
    ctx.arcTo(x, y + h, x, y, r);
    ctx.arcTo(x, y, x + w, y, r);
    ctx.closePath();
  }

  function segDigit(ctx, x, y, w, h, m, color, thin) {
    const t = thin ? Math.max(3, Math.round(h / 10)) : Math.max(3, Math.round(h / 8));
    const hh = Math.round(h / 2);
    ctx.fillStyle = color;
    if (m & 0x01) ctx.fillRect(x + t, y, w - 2 * t, t);
    if (m & 0x02) ctx.fillRect(x + w - t, y + t, t, hh - t);
    if (m & 0x04) ctx.fillRect(x + w - t, y + hh, t, hh - t);
    if (m & 0x08) ctx.fillRect(x + t, y + h - t, w - 2 * t, t);
    if (m & 0x10) ctx.fillRect(x, y + hh, t, hh - t);
    if (m & 0x20) ctx.fillRect(x, y + t, t, hh - t);
    if (m & 0x40) ctx.fillRect(x + t, y + hh - Math.floor(t / 2), w - 2 * t, t);
  }

  function bigTime(ctx, str, cx, y, h, color, thin) {
    const w = Math.round(h * 0.5);
    const gap = Math.max(2, Math.round(w / 3));
    const colon = Math.max(5, Math.round(w / 2.2));
    let total = 0;
    for (const ch of str) total += ch === ":" ? colon : w + gap;
    total -= gap;
    let x = Math.round(cx - total / 2);
    for (const ch of str) {
      if (ch === ":") {
        const r = Math.max(2, Math.round(h / 16));
        ctx.fillStyle = color;
        ctx.beginPath(); ctx.arc(x + colon / 2, y + h / 3, r, 0, 7); ctx.fill();
        ctx.beginPath(); ctx.arc(x + colon / 2, y + (h * 2) / 3, r, 0, 7); ctx.fill();
        x += colon;
      } else if (ch >= "0" && ch <= "9") {
        segDigit(ctx, x, y, w, h, SEG[+ch], color, thin);
        x += w + gap;
      } else {
        x += w + gap;
      }
    }
    return total;
  }

  function text(ctx, str, x, y, size, color, align, weight) {
    ctx.font = (weight || 400) + " " + size + "px -apple-system,'Segoe UI','Microsoft YaHei',sans-serif";
    ctx.fillStyle = color;
    ctx.textAlign = align || "left";
    ctx.textBaseline = "middle";
    ctx.fillText(str, x, y);
  }

  function ellipsis(ctx, str, maxW) {
    if (ctx.measureText(str).width <= maxW) return str;
    let s = str;
    while (s.length > 1 && ctx.measureText(s + "…").width > maxW) s = s.slice(0, -1);
    return s + "…";
  }

  function topBar(ctx, st, t) {
    const online = !!(st.device_online || st.online);
    ctx.fillStyle = online ? C.green : C.red;
    ctx.beginPath(); ctx.arc(232, 6, 3, 0, 7); ctx.fill();
  }

  const two = (n) => String(n).padStart(2, "0");

  function clockParts(st) {
    const loc = st.local || {};
    let hh = loc.hour ?? 0;
    const mm = loc.minute ?? 0, ss = loc.second ?? 0;
    let suffix = "";
    if (st.time_format === "12h") {
      suffix = hh >= 12 ? "PM" : "AM";
      hh = hh % 12 || 12;
    }
    return { hh, mm, ss, suffix, rawH: loc.hour ?? 0, loc };
  }

  function dateStr(st, t) {
    const loc = st.local || {};
    const idx = loc.weekday ?? 0;
    const mon = t.months || [];
    const wd = t.weekdays_full || [];
    if (t.locale === "en-US") {
      return (wd[idx] || "") + ", " + (mon[(loc.month || 1) - 1] || "") + " " + (loc.day || 1);
    }
    return (loc.month || 1) + "月" + (loc.day || 1) + "日 " + (wd[idx] || "");
  }

  function faceFlip(ctx, st, t) {
    const p = clockParts(st);
    const cardY = 36, cardW = 100, cardH = 112, gap = 12;
    const total = cardW * 2 + gap;
    let x = Math.round((240 - total) / 2);

    [two(p.hh), two(p.mm)].forEach((pair) => {
      ctx.fillStyle = C.card;
      rr(ctx, x, cardY, cardW, cardH, 10); ctx.fill();
      ctx.strokeStyle = C.cardEdge; ctx.lineWidth = 1;
      rr(ctx, x + 0.5, cardY + 0.5, cardW - 1, cardH - 1, 10); ctx.stroke();

      ctx.fillStyle = C.seam;
      ctx.fillRect(x + 1, cardY + 56, cardW - 2, 2);
      ctx.fillStyle = "rgba(255,255,255,0.035)";
      ctx.fillRect(x + 1, cardY + 55, cardW - 2, 1);

      const digitH = 62, digitW = Math.round(digitH * 0.5);
      const pairW = digitW * 2 + 8;
      let dx = x + Math.round((cardW - pairW) / 2);
      for (const ch of pair) {
        segDigit(ctx, dx, cardY + 25, digitW, digitH, SEG[+ch], C.txt);
        dx += digitW + 8;
      }
      x += cardW + gap;
    });

    ctx.fillStyle = C.track;
    ctx.fillRect(14, 160, 212, 3);
    ctx.fillStyle = C.acc;
    ctx.fillRect(14, 160, Math.round((212 * p.ss) / 60), 3);

    text(ctx, dateStr(st, t), 120, 184, 16, C.txt, "center", 500);
    if (p.suffix) text(ctx, p.suffix, 220, 184, 10, C.dim, "right");
    if (st.city) text(ctx, st.city, 120, 208, 11, C.faint, "center");
  }

  function faceAnalog(ctx, st, t) {
    const p = clockParts(st);
    const cx = 120, cy = 120, R = 100;
    const loc = p.loc;

    ctx.strokeStyle = C.cardEdge; ctx.lineWidth = 1.5;
    ctx.beginPath(); ctx.arc(cx, cy, R, 0, 7); ctx.stroke();

    for (let i = 0; i < 60; i++) {
      const a = (i * 6 - 90) * Math.PI / 180;
      const isHour = i % 5 === 0;
      const r1 = R - (isHour ? 12 : 6);
      const r2 = R - 3;
      ctx.strokeStyle = isHour ? C.dim : "#2f3946";
      ctx.lineWidth = isHour ? 2 : 1;
      ctx.beginPath();
      ctx.moveTo(cx + Math.cos(a) * r1, cy + Math.sin(a) * r1);
      ctx.lineTo(cx + Math.cos(a) * r2, cy + Math.sin(a) * r2);
      ctx.stroke();
    }

    [[12, 0], [6, 180], [9, 270]].forEach(([n, deg]) => {
      const a = (deg - 90) * Math.PI / 180;
      text(ctx, String(n), cx + Math.cos(a) * (R - 26), cy + Math.sin(a) * (R - 26),
           15, C.txt, "center", 500);
    });

    ctx.fillStyle = "#0d131b";
    rr(ctx, cx + 58, cy - 10, 32, 20, 4); ctx.fill();
    ctx.strokeStyle = C.cardEdge; ctx.lineWidth = 1;
    rr(ctx, cx + 58.5, cy - 9.5, 31, 19, 4); ctx.stroke();
    text(ctx, String(loc.day || 1), cx + 74, cy + 1, 13, C.txt, "center", 500);

    const secA = ((loc.second || 0) * 6 - 90) * Math.PI / 180;
    const minA = ((p.mm + (loc.second || 0) / 60) * 6 - 90) * Math.PI / 180;
    const hourA = (((p.rawH % 12) + p.mm / 60) * 30 - 90) * Math.PI / 180;

    ctx.lineCap = "round";
    ctx.strokeStyle = C.txt; ctx.lineWidth = 5;
    ctx.beginPath(); ctx.moveTo(cx - Math.cos(hourA) * 10, cy - Math.sin(hourA) * 10);
    ctx.lineTo(cx + Math.cos(hourA) * 52, cy + Math.sin(hourA) * 52); ctx.stroke();

    ctx.lineWidth = 3.5;
    ctx.beginPath(); ctx.moveTo(cx - Math.cos(minA) * 12, cy - Math.sin(minA) * 12);
    ctx.lineTo(cx + Math.cos(minA) * 76, cy + Math.sin(minA) * 76); ctx.stroke();

    ctx.strokeStyle = C.red; ctx.lineWidth = 1.5;
    ctx.beginPath(); ctx.moveTo(cx - Math.cos(secA) * 16, cy - Math.sin(secA) * 16);
    ctx.lineTo(cx + Math.cos(secA) * 84, cy + Math.sin(secA) * 84); ctx.stroke();

    ctx.fillStyle = C.red;
    ctx.beginPath(); ctx.arc(cx, cy, 4, 0, 7); ctx.fill();
    ctx.fillStyle = C.bg;
    ctx.beginPath(); ctx.arc(cx, cy, 1.6, 0, 7); ctx.fill();
  }

  function faceRings(ctx, st, t) {
    const p = clockParts(st);
    const loc = p.loc;
    const cx = 120, cy = 118;

    const rings = [
      { r: 86, w: 10, prog: (loc.second || 0) / 60, color: C.blue },
      { r: 71, w: 10, prog: ((p.mm || 0) + (loc.second || 0) / 60) / 60, color: C.green },
      { r: 56, w: 10, prog: (((p.rawH % 12) || 12) + p.mm / 60) / 12, color: C.red },
    ];

    rings.forEach((ring) => {
      ctx.strokeStyle = C.track; ctx.lineWidth = ring.w; ctx.lineCap = "butt";
      ctx.beginPath(); ctx.arc(cx, cy, ring.r, 0, Math.PI * 2); ctx.stroke();
      ctx.strokeStyle = ring.color; ctx.lineWidth = ring.w; ctx.lineCap = "round";
      if (ring.prog > 0.001) {
        ctx.beginPath();
        ctx.arc(cx, cy, ring.r, -Math.PI / 2, -Math.PI / 2 + Math.PI * 2 * Math.min(1, ring.prog));
        ctx.stroke();
      }
    });

    text(ctx, two(p.hh) + ":" + two(p.mm), cx, cy - 4, 22, C.txt, "center", 500);
    text(ctx, dateStr(st, t), cx, cy + 20, 11, C.dim, "center");
  }

  function faceMinimal(ctx, st, t) {
    const p = clockParts(st);
    bigTime(ctx, two(p.hh) + ":" + two(p.mm), 120, 74, 80, C.txt, false);
    text(ctx, dateStr(st, t), 120, 186, 14, C.dim, "center");
    if (p.suffix) text(ctx, p.suffix, 214, 186, 10, C.faint, "right");

    const w = Math.round((212 * (p.loc.second || 0)) / 60);
    ctx.fillStyle = C.track;
    ctx.fillRect(14, 206, 212, 2);
    ctx.fillStyle = C.acc;
    ctx.fillRect(14, 206, w, 2);
  }

  function faceModular(ctx, st, t) {
    const p = clockParts(st);
    text(ctx, dateStr(st, t), 16, 32, 14, C.dim, "left", 500);

    const w = st.weather || {};
    text(ctx, (w.temp ?? 0) + "°", 224, 32, 14, C.amber, "right", 500);

    bigTime(ctx, two(p.hh) + ":" + two(p.mm), 120, 66, 62, C.txt);

    const y = 168, cw = 68, gap = 10, x0 = (240 - cw * 3 - gap * 2) / 2;
    const tm = (st.timers || [])[(st.timers || []).length - 1];
    const left = tm ? (tm.live_remain ?? tm.remain_sec) : 0;
    const cells = [
      { icon: "todo", val: String((st.todos || []).filter((x) => !x.done).length) },
      { icon: "timer", val: two(Math.floor(left / 60)) + ":" + two(left % 60) },
      { icon: "sun", val: (w.high ?? 0) + "°" },
    ];

    cells.forEach((c, i) => {
      const x = x0 + i * (cw + gap);
      ctx.fillStyle = C.card;
      rr(ctx, x, y, cw, 46, 10); ctx.fill();
      ctx.strokeStyle = C.cardEdge; ctx.lineWidth = 1;
      rr(ctx, x + 0.5, y + 0.5, cw - 1, 45, 10); ctx.stroke();

      drawMiniIcon(ctx, c.icon, x + 13, y + 15, C.dim);
      text(ctx, c.val, x + cw / 2 + 6, y + 28, 15, C.txt, "center", 500);
    });
  }

  function drawMiniIcon(ctx, kind, x, y, col) {
    ctx.strokeStyle = col; ctx.lineWidth = 1.4;
    if (kind === "todo") {
      ctx.beginPath(); ctx.moveTo(x - 5, y); ctx.lineTo(x - 1, y + 4); ctx.lineTo(x + 6, y - 4); ctx.stroke();
    } else if (kind === "timer") {
      ctx.beginPath(); ctx.arc(x, y, 5, 0, 7); ctx.stroke();
      ctx.beginPath(); ctx.moveTo(x, y - 2); ctx.lineTo(x, y); ctx.lineTo(x + 3, y + 1); ctx.stroke();
    } else {
      ctx.beginPath(); ctx.arc(x, y, 3.5, 0, 7); ctx.stroke();
      for (let a = 0; a < 360; a += 90) {
        const r = (a * Math.PI) / 180;
        ctx.beginPath();
        ctx.moveTo(x + Math.cos(r) * 5.5, y + Math.sin(r) * 5.5);
        ctx.lineTo(x + Math.cos(r) * 7.5, y + Math.sin(r) * 7.5);
        ctx.stroke();
      }
    }
  }

  const PIX5X7 = {
    "0": [0b01110, 0b10001, 0b10011, 0b10101, 0b11001, 0b10001, 0b01110],
    "1": [0b00100, 0b01100, 0b00100, 0b00100, 0b00100, 0b00100, 0b01110],
    "2": [0b01110, 0b10001, 0b00001, 0b00010, 0b00100, 0b01000, 0b11111],
    "3": [0b11111, 0b00010, 0b00100, 0b00010, 0b00001, 0b10001, 0b01110],
    "4": [0b00010, 0b00110, 0b01010, 0b10010, 0b11111, 0b00010, 0b00010],
    "5": [0b11111, 0b10000, 0b11110, 0b00001, 0b00001, 0b10001, 0b01110],
    "6": [0b00110, 0b01000, 0b10000, 0b11110, 0b10001, 0b10001, 0b01110],
    "7": [0b11111, 0b00001, 0b00010, 0b00100, 0b01000, 0b01000, 0b01000],
    "8": [0b01110, 0b10001, 0b10001, 0b01110, 0b10001, 0b10001, 0b01110],
    "9": [0b01110, 0b10001, 0b10001, 0b01111, 0b00001, 0b00010, 0b01100],
    ":": [0b00000, 0b00100, 0b00100, 0b00000, 0b00100, 0b00100, 0b00000],
  };

  function facePixel(ctx, st, t) {
    const p = clockParts(st);
    const str = two(p.hh) + ":" + two(p.mm);
    const dot = 6, pitch = 8, cols = 29;
    const x0 = Math.round((240 - cols * pitch) / 2);
    const y0 = 74;
    let cx = x0;

    for (const ch of str) {
      const g = PIX5X7[ch] || PIX5X7["0"];
      const wide = ch === ":" ? 1 : 5;
      for (let r = 0; r < 7; r++) {
        for (let c = 0; c < wide; c++) {
          const bit = ch === ":" ? (g[r] & 0b00100) : (g[r] & (1 << (4 - c)));
          if (!bit) continue;
          ctx.fillStyle = C.acc;
          rr(ctx, cx + c * pitch, y0 + r * pitch, dot, dot, 1.5);
          ctx.fill();
        }
      }
      cx += (wide + 2) * pitch;
    }

    // 秒：12 颗指示灯，每颗 5 秒
    const lit = Math.floor((p.loc.second || 0) / 5);
    const gap = 18, r0 = 120 - (11 * gap) / 2;
    for (let i = 0; i < 12; i++) {
      ctx.beginPath();
      ctx.arc(r0 + i * gap, 166, i === lit ? 3 : 2.2, 0, 7);
      ctx.fillStyle = i < lit ? C.acc : (i === lit ? C.txt : "#232c38");
      ctx.fill();
    }

    text(ctx, dateStr(st, t), 120, 196, 14, C.dim, "center");
  }

  function pageAgent(ctx, st, t) {
    const s = st.agent.state || "idle";
    const col = STATE_COLOR[s] || C.blue;
    const cx = 120, cy = 82, r = 30;

    ctx.strokeStyle = col; ctx.lineWidth = 1.6;
    if (s === "done") {
      ctx.beginPath(); ctx.arc(cx, cy, r, 0, 7); ctx.stroke();
      ctx.beginPath(); ctx.moveTo(cx - 14, cy); ctx.lineTo(cx - 4, cy + 11);
      ctx.lineTo(cx + 15, cy - 12); ctx.stroke();
    } else if (s === "error") {
      ctx.beginPath(); ctx.arc(cx, cy, r, 0, 7); ctx.stroke();
      ctx.beginPath(); ctx.moveTo(cx - 12, cy - 12); ctx.lineTo(cx + 12, cy + 12);
      ctx.moveTo(cx + 12, cy - 12); ctx.lineTo(cx - 12, cy + 12); ctx.stroke();
    } else if (s === "confirm") {
      ctx.beginPath(); ctx.arc(cx, cy, r, 0, 7); ctx.stroke();
      ctx.fillStyle = col; ctx.fillRect(cx - 2, cy - 14, 4, 20);
      ctx.beginPath(); ctx.arc(cx, cy + 13, 3, 0, 7); ctx.fill();
    } else if (s === "thinking") {
      ctx.beginPath(); ctx.arc(cx, cy, r, 0, 7); ctx.stroke();
      for (let i = 0; i < 3; i++) {
        ctx.beginPath(); ctx.arc(cx - 12 + i * 12, cy, 3.2, 0, 7); ctx.fillStyle = col; ctx.fill();
      }
    } else if (s === "running" || s === "writing") {
      ctx.beginPath(); ctx.arc(cx, cy, r, 0, 7); ctx.stroke();
      ctx.fillStyle = col;
      for (let a = 0; a < 270; a += 12) {
        const rad = (a * Math.PI) / 180;
        ctx.beginPath();
        ctx.arc(cx + Math.cos(rad) * (r - 4), cy + Math.sin(rad) * (r - 4), 2, 0, 7);
        ctx.fill();
      }
    } else if (s === "off") {
      ctx.beginPath(); ctx.moveTo(cx - 15, cy); ctx.lineTo(cx + 15, cy); ctx.stroke();
    } else {
      ctx.beginPath(); ctx.arc(cx, cy, r, 0, 7); ctx.stroke();
    }

    text(ctx, (t.states && t.states[s]) || s, 120, 136, 20, col, "center", 500);

    ctx.font = "18px -apple-system,'Segoe UI','Microsoft YaHei',sans-serif";
    const title = st.agent.title || (t.labels && t.labels.waiting_task) || "";
    text(ctx, ellipsis(ctx, title, 208), 120, 168, 18, C.txt, "center", 500);
    ctx.font = "14px -apple-system,'Segoe UI','Microsoft YaHei',sans-serif";
    if (st.agent.detail) text(ctx, ellipsis(ctx, st.agent.detail, 208), 120, 194, 14, C.dim, "center");
  }

  function pageCalendar(ctx, st, t) {
    const cal = st.calendar || { year: 0, month: 0, today: 1, rows: [] };
    const isEn = t.locale === "en-US";
    const monName = (t.months || [])[cal.month - 1] || String(cal.month);

    text(ctx, isEn ? (monName + " " + cal.year) : (cal.year + "年" + monName),
         18, 24, 17, C.txt, "left", 600);

    const wdIdx0 = (st.local && st.local.weekday) || 0;
    const wdName0 = (t.weekdays_full || [])[wdIdx0] || "";
    if (wdName0) text(ctx, wdName0, 224, 24, 11, C.faint, "right");

    ctx.strokeStyle = "#1e2733"; ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(18, 40.5); ctx.lineTo(222, 40.5); ctx.stroke();

    const x0 = 20, cw = 29, y0 = 68, ch = 23;
    const wds = t.weekdays || ["M", "T", "W", "T", "F", "S", "S"];
    for (let c = 0; c < 7; c++) {
      text(ctx, wds[c], x0 + c * cw + cw / 2, 56, 10, "#39424f", "center", 500);
    }

    (cal.rows || []).forEach((row, r) => {
      for (let c = 0; c < 7; c++) {
        const d = row[c];
        if (!d) continue;
        const cx = x0 + c * cw + cw / 2;
        const cy = y0 + r * ch + ch / 2;
        let dcol = (c >= 5) ? "#5c6673" : C.txt;
        if (d === cal.today) {
          ctx.fillStyle = C.acc;
          ctx.beginPath(); ctx.arc(cx, cy, 10, 0, 7); ctx.fill();
          dcol = "#04150f";
        }
        text(ctx, String(d), cx, cy, 13, dcol, "center", d === cal.today ? 600 : 400);
      }
    });
  }

  function pageWeather(ctx, st, t) {
    const w = st.weather || {};

    text(ctx, w.city || "—", 16, 28, 15, C.dim, "left", 500);

    const aqi = w.aqi || 0;
    if (aqi) {
      const col = aqi <= 50 ? C.green : aqi <= 100 ? C.amber : aqi <= 150 ? C.orange : C.red;
      const label = "AQI " + aqi;
      ctx.font = "11px -apple-system,'Segoe UI','Microsoft YaHei',sans-serif";
      const tw = ctx.measureText(label).width;
      ctx.fillStyle = "rgba(255,255,255,0.05)";
      rr(ctx, 224 - tw - 16, 19, tw + 16, 19, 9.5); ctx.fill();
      text(ctx, label, 224 - 8, 29, 11, col, "right", 500);
    }

    const wdt = bigTime(ctx, String(w.temp ?? 0), 108, 62, 64, C.amber);
    text(ctx, "°", 108 + wdt / 2 + 9, 76, 24, C.amber, "left");

    text(ctx, w.text || "", 120, 152, 18, C.txt, "center", 500);

    if (w.humidity) text(ctx, `${t.labels.humidity || ""} ${w.humidity}%`, 120, 178, 12, C.dim, "center");

    if (w.low || w.high) {
      text(ctx, `${w.low ?? 0}° / ${w.high ?? 0}°`, 16, 204, 12, C.dim, "left");
    }
    if (w.obs_time) text(ctx, w.obs_time, 224, 204, 11, C.faint, "right");
  }

  function priceStr(v) {
    if (!isFinite(v)) return "—";
    if (Math.abs(v) >= 1000) return v.toFixed(2);
    if (Math.abs(v) >= 1) return v.toFixed(2);
    return v.toFixed(4);
  }

  // 走势图：面积 + 折线 + 昨收基准虚线
  function sparkline(ctx, x, y, w, h, ser, prev, col, labels) {
    if (!ser || ser.length < 2) {
      text(ctx, (labels && labels.market_warming) || "…", x + w / 2, y + h / 2, 11, C.faint, "center");
      return;
    }
    let mn = Math.min(...ser), mx = Math.max(...ser);
    if (prev && prev > 0) { mn = Math.min(mn, prev); mx = Math.max(mx, prev); }
    if (mx - mn < 1e-6) { mx = mn + 1; }
    const py = (v) => y + h - 1 - ((v - mn) / (mx - mn)) * (h - 1);
    const px = (i) => x + (i * (w - 1)) / (ser.length - 1);

    ctx.beginPath();
    ctx.moveTo(x, y + h);
    for (let i = 0; i < ser.length; i++) ctx.lineTo(px(i), py(ser[i]));
    ctx.lineTo(x + w - 1, y + h);
    ctx.closePath();
    ctx.fillStyle = col + "1f";
    ctx.fill();

    if (prev && prev > 0) {
      const by = Math.round(py(prev)) + 0.5;
      ctx.save();
      ctx.setLineDash([3, 3]);
      ctx.strokeStyle = "rgba(255,255,255,0.22)";
      ctx.lineWidth = 1;
      ctx.beginPath(); ctx.moveTo(x, by); ctx.lineTo(x + w, by); ctx.stroke();
      ctx.restore();
    }

    ctx.beginPath();
    for (let i = 0; i < ser.length; i++) {
      i ? ctx.lineTo(px(i), py(ser[i])) : ctx.moveTo(px(i), py(ser[i]));
    }
    ctx.strokeStyle = col;
    ctx.lineWidth = 1.6;
    ctx.lineJoin = "round";
    ctx.stroke();

    ctx.beginPath();
    ctx.arc(px(ser.length - 1), py(ser[ser.length - 1]), 2, 0, 7);
    ctx.fillStyle = col;
    ctx.fill();
  }

  const MK_STATE = { PRE: "PRE", REGULAR: "LIVE", POST: "AH", CLOSED: "CLOSE", "24H": "24H" };
  const MK_STATE_COLOR = { PRE: C.amber, REGULAR: C.green, POST: "#6aa9ff", CLOSED: C.faint, "24H": C.green };

  function pageMarket(ctx, st, t) {
    const mk = st.market || {};
    const syms = mk.symbols || [];
    const labels = (t && t.labels) || {};

    text(ctx, (labels.page_market || "MARKETS"), 14, 16, 11, C.faint, "left", 600);
    text(ctx, mk.range || "1D", 92, 16, 11, C.acc, "left", 600);

    if (!syms.length) {
      text(ctx, labels.market_empty || "—", 120, 120, 13, C.dim, "center");
      return;
    }

    const list = syms.slice(0, 3);
    const compact = list.length >= 3;
    const x0 = 12, w = 216, gap = 7;
    const h = compact ? 62 : 80;
    let y = 24;

    list.forEach((m) => {
      const up = (m.pct || 0) >= 0;
      const us = !(st.settings && st.settings.color_scheme === "cn");
      const col = up ? (us ? C.green : C.red) : (us ? C.red : C.green);
      const stt = m.state || "CLOSED";
      const stag = MK_STATE[stt] || stt;

      ctx.fillStyle = C.card;
      rr(ctx, x0, y, w, h, 10); ctx.fill();

      if (m.stale) {
        ctx.strokeStyle = "rgba(240,180,90,0.45)";
        ctx.lineWidth = 1;
        rr(ctx, x0 + 0.5, y + 0.5, w - 1, h - 1, 9); ctx.stroke();
      }

      text(ctx, m.ticker || m.id || "", x0 + 11, y + 18, 15, C.txt, "left", 600);
      text(ctx, priceStr(m.price), x0 + w - 11, y + 18, 16, col, "right", 500);

      // 交易所 + 盘前/盘中/盘后状态
      let ex = (m.exchange || "").replace(/\s*(NasdaqGS|NasdaqCM|NasdaqGM)/i, "NASDAQ");
      if (stt === "24H") ex = "CRYPTO";
      const meta = (ex.length > 12 ? ex.slice(0, 11) + "." : ex) || "—";
      ctx.beginPath();
      ctx.arc(x0 + 15, y + 33, 2, 0, 7);
      ctx.fillStyle = MK_STATE_COLOR[stt] || C.faint;
      ctx.fill();
      text(ctx, meta, x0 + 22, y + 33, 10, C.faint, "left", 400);
      if (stag) text(ctx, stag, x0 + 78, y + 33, 10, MK_STATE_COLOR[stt] || C.faint, "left", 500);

      text(ctx, (up ? "+" : "") + (m.pct || 0).toFixed(2) + "%",
           x0 + w - 11, y + 33, 13, col, "right", 500);

      const gy = y + (compact ? 46 : 50);
      const gh = compact ? 14 : 26;
      sparkline(ctx, x0 + 11, gy, w - 22, gh, m.series, m.prev, col, labels);

      y += h + gap;
    });
  }

  function pageTodo(ctx, st, t) {
    const todos = (st.todos || []).slice(0, 4);
    const open = (st.todos || []).filter((x) => !x.done).length;
    const lbl = (t.labels && t.labels.open_todos) || "{n}";
    text(ctx, lbl.replace("{n}", open), 16, 44, 14, C.dim, "left");

    if (!todos.length) {
      text(ctx, (t.labels && t.labels.no_todo) || "—", 120, 130, 14, C.dim, "center");
      return;
    }
    todos.forEach((td, i) => {
      const y = 72 + i * 34;
      if (td.done) {
        ctx.strokeStyle = C.acc; ctx.lineWidth = 1.5;
        ctx.strokeRect(16.5, y + 4.5, 12, 12);
        ctx.beginPath(); ctx.moveTo(19, y + 10); ctx.lineTo(22, y + 13);
        ctx.lineTo(27, y + 7); ctx.stroke();
      } else {
        ctx.strokeStyle = C.faint; ctx.lineWidth = 1;
        ctx.strokeRect(16.5, y + 4.5, 12, 12);
      }
      text(ctx, ellipsis(ctx, td.text, 172), 36, y + 11, 15, td.done ? C.faint : C.txt, "left");
    });
  }

  function pageTimer(ctx, st, t) {
    const timers = st.timers || [];
    const tm = timers[timers.length - 1];
    const lbl = tm && tm.label ? tm.label : ((t.labels && t.labels.focus) || "FOCUS");
    text(ctx, lbl, 120, 46, 14, C.dim, "center");

    const left = tm ? (tm.live_remain ?? tm.remain_sec) : 0;
    const str = two(Math.floor(left / 60)) + ":" + two(left % 60);
    bigTime(ctx, str, 120, 70, 58, tm && tm.running ? C.green : C.off);

    let status = (t.labels && t.labels.not_started) || "—";
    if (tm) status = tm.running ? (t.labels.running_timer || "") : (t.labels.paused || "");
    text(ctx, status, 120, 176, 14, tm && tm.running ? C.green : C.dim, "center");
  }

  function alarmOverlay(ctx, st, t) {
    if (!st.alarm) return;
    ctx.fillStyle = "rgba(8,11,15,0.92)";
    ctx.fillRect(0, 0, 240, 240);
    const cx = 120;
    ctx.strokeStyle = C.amber; ctx.lineWidth = 2;
    ctx.beginPath(); ctx.arc(cx, 84, 26, 0, 7); ctx.stroke();
    ctx.beginPath(); ctx.moveTo(cx, 70); ctx.lineTo(cx, 86); ctx.lineTo(cx + 10, 92); ctx.stroke();
    text(ctx, (t.labels && t.labels.alarm) || "ALARM", cx, 136, 13, C.amber, "center", 500);
    text(ctx, st.alarm.time || "", cx, 164, 22, C.txt, "center", 500);
    if (st.alarm.label) text(ctx, st.alarm.label, cx, 192, 11, C.dim, "center");
  }

  const CLOCK_FACES = {
    flip: faceFlip, analog: faceAnalog, rings: faceRings,
    minimal: faceMinimal, modular: faceModular, pixel: facePixel,
  };

  const PAGES = { agent: pageAgent, calendar: pageCalendar, weather: pageWeather,
                  market: pageMarket, todo: pageTodo, timer: pageTimer };

  const ORDER = ["agent", "clock", "calendar", "weather", "market", "todo", "timer"];

  function pageDots(ctx, st) {
    const cur = ORDER.indexOf((st.pages && st.pages.current) || "agent");
    const gap = 11, base = 120 - (ORDER.length - 1) * gap / 2;
    for (let i = 0; i < ORDER.length; i++) {
      ctx.beginPath();
      ctx.arc(base + i * gap, 228, i === cur ? 2.8 : 1.8, 0, 7);
      ctx.fillStyle = i === cur ? C.acc : "#2a3341";
      ctx.fill();
    }
  }

  function draw(canvas, st, t) {
    const ctx = canvas.getContext("2d");
    ctx.clearRect(0, 0, 240, 240);
    ctx.fillStyle = C.bg;
    ctx.fillRect(0, 0, 240, 240);

    const page = (st.pages && st.pages.current) || "clock";
    topBar(ctx, st, t);

    if (page === "clock") {
      (CLOCK_FACES[st.face] || faceFlip)(ctx, st, t);
    } else {
      (PAGES[page] || pageAgent)(ctx, st, t);
    }
    pageDots(ctx, st);
    alarmOverlay(ctx, st, t);
  }

  global.Preview = { draw, PAGES, CLOCK_FACES, C, STATE_COLOR };
})(window);
