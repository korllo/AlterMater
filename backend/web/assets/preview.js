/* 240×240 设备画面预览 · 表盘库版
 * Clock layouts and playback overlays use the native display coordinates.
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

  const TAU = Math.PI * 2;
  const FACE_BG = {
    flip: "#111315", analog: "#131B1B", rings: "#0D171A",
    minimal: "#EEE9DE", modular: "#141B1C", pixel: "#201811",
  };

  function line(ctx, x1, y1, x2, y2, color, width = 1) {
    ctx.beginPath();
    ctx.moveTo(x1, y1);
    ctx.lineTo(x2, y2);
    ctx.strokeStyle = color;
    ctx.lineWidth = width;
    ctx.stroke();
  }

  function dot(ctx, x, y, radius, color) {
    ctx.beginPath();
    ctx.arc(x, y, radius, 0, TAU);
    ctx.fillStyle = color;
    ctx.fill();
  }

  function panel(ctx, x, y, w, h, r, color) {
    rr(ctx, x, y, w, h, r);
    ctx.fillStyle = color;
    ctx.fill();
  }

  function label(ctx, value, x, y, size, color, align = "left", weight = 500, maxWidth = 208) {
    ctx.font = weight + " " + size + "px 'Segoe UI','Microsoft YaHei',sans-serif";
    ctx.fillStyle = color;
    ctx.textBaseline = "middle";
    ctx.textAlign = align;
    ctx.fillText(ellipsis(ctx, String(value ?? ""), maxWidth), x, y);
  }

  function clockParts(st) {
    const loc = st.local || {};
    const valid = Number.isInteger(loc.hour) && loc.hour >= 0 && loc.hour < 24 &&
                  Number.isInteger(loc.minute) && loc.minute >= 0 && loc.minute < 60;
    const h12 = st.time_format === "12h";
    const hh = valid ? two(h12 ? loc.hour % 12 || 12 : loc.hour) : "--";
    const mm = valid ? two(loc.minute) : "--";
    return { loc, valid, hh, mm, time: hh + ":" + mm,
      second: Math.min(59, Math.max(0, Number(loc.second) || 0)),
      suffix: valid && h12 ? (loc.hour < 12 ? "AM" : "PM") : "" };
  }

  function dateStr(st, t) {
    const loc = st.local || {};
    if (!loc.month || !loc.day) return "—";
    const zh = (t.locale || st.locale || "").startsWith("zh");
    const dayNames = t.weekdays_full || (zh ? ["周一","周二","周三","周四","周五","周六","周日"] :
      ["MON","TUE","WED","THU","FRI","SAT","SUN"]);
    const weekday = dayNames[loc.weekday];
    if (zh) return [loc.month + "月" + loc.day + "日", weekday].filter(Boolean).join("   ");
    const months = t.months || ["JAN","FEB","MAR","APR","MAY","JUN","JUL","AUG","SEP","OCT","NOV","DEC"];
    return [weekday, (months[loc.month - 1] || loc.month) + " " + loc.day].filter(Boolean).join("   ");
  }

  // Same original 40 × 64 rounded outlines used to build the firmware glyph atlas.
  // Source: tools/font/clock_numerals.json. Keep the preview synchronous and fully offline.
  const CLOCK_PATHS = [
    "M 20 5 C 10 5 5 14 5 28 L 5 36 C 5 51 10 59 20 59 C 30 59 35 50 35 36 L 35 28 C 35 13 30 5 20 5 Z",
    "M 9 16 L 21 6 Q 22 5 23 6 L 23 59",
    "M 6 18 C 6 11 12 5 20 5 C 29 5 34 11 34 19 C 34 26 30 31 24 37 L 7 55 Q 5 57 6 59 L 35 59",
    "M 7 11 C 13 5 21 4 27 7 C 35 10 36 20 30 26 Q 26 31 18 31 L 17 31 M 19 31 C 29 31 35 36 35 44 C 35 53 29 59 20 59 C 13 59 8 56 5 51",
    "M 29 59 L 29 6 Q 28 5 27 6 L 5 39 Q 4 41 7 41 L 36 41",
    "M 33 6 L 10 6 L 8 30 C 12 27 16 26 20 26 C 30 26 35 33 35 42 C 35 52 29 59 19 59 C 12 59 7 56 5 51",
    "M 31 8 C 25 3 17 5 12 11 C 7 17 5 27 5 39 C 5 52 10 59 20 59 C 29 59 35 52 35 43 C 35 33 29 27 21 27 C 14 27 9 31 6 37",
    "M 5 6 L 34 6 Q 35 7 34 9 L 14 59",
    "M 20 5 C 12 5 7 10 7 18 C 7 26 13 31 20 31 C 28 31 33 26 33 18 C 33 10 28 5 20 5 Z M 20 31 C 11 31 5 37 5 45 C 5 53 11 59 20 59 C 29 59 35 53 35 45 C 35 37 29 31 20 31 Z",
    "M 9 56 C 15 61 23 59 28 53 C 33 47 35 37 35 25 C 35 12 30 5 20 5 C 11 5 5 12 5 21 C 5 31 11 37 19 37 C 26 37 31 33 34 27",
  ].map(d => new Path2D(d));
  const CLOCK_STYLES = {
    flip: [45, 77, 6.5],
    rings: [20, 32, 5.6],
    minimal: [43, 75, 4.3],
    modular: [40, 65, 5.7],
    pixel: [39, 66, 5.2],
    analog: [12, 18, 5.6],
    tile: [16, 26, 5.7],
  };

  function digits(ctx, value, cx, y, style, color) {
    const [w, h, stroke] = CLOCK_STYLES[style];
    const gap = 4, cell = ch => ch === ":" ? Math.max(6, Math.round(w / 4)) : w;
    const total = [...value].reduce((n, ch) => n + cell(ch), 0) + (value.length - 1) * gap;
    let x = cx - total / 2;
    ctx.save();
    ctx.lineCap = ctx.lineJoin = "round";
    for (const ch of value) {
      if (ch === ":") {
        for (const f of [0.34, 0.70]) dot(ctx, x + cell(ch) / 2, y + h * f, Math.max(1.5, w * 0.08), color);
      } else if (ch === "-") {
        line(ctx, x + w * 0.25, y + h / 2, x + w * 0.75, y + h / 2, color, w * 0.12);
      } else {
        ctx.save();
        ctx.translate(x, y);
        ctx.scale(w / 40, h / 64);
        ctx.lineWidth = stroke;
        ctx.strokeStyle = color;
        ctx.stroke(CLOCK_PATHS[Number(ch)]);
        ctx.restore();
      }
      x += cell(ch) + gap;
    }
    ctx.restore();
  }

  function faceFlip(ctx, st, t) {
    const p = clockParts(st);
    [p.hh, p.mm].forEach((pair, i) => {
      const x = 10 + i * 114;
      ctx.save();
      rr(ctx, x, 48, 106, 112, 8);
      ctx.clip();
      ctx.fillStyle = "#2A2D30";
      ctx.fillRect(x, 48, 106, 112);
      ctx.fillStyle = "#222528";
      ctx.fillRect(x, 104, 106, 56);
      digits(ctx, pair, x + 53, 66, "flip", "#F4EFE5");
      line(ctx, x, 104, x + 106, 104, "#161819", 2);
      line(ctx, x + 2, 49, x + 104, 49, "#414346");
      ctx.restore();
    });
    label(ctx, st.location?.city || st.city || "", 14, 31, 12, "#B9BBB7", "left", 550, 158);
    if (p.suffix) label(ctx, p.suffix, 225, 31, 11, "#B9BBB7", "right", 600);
    label(ctx, dateStr(st, t), 120, 188, 14, "#CECEC8", "center", 600);
  }

  function radial(ctx, cx, cy, a, r1, r2, color, width) {
    line(ctx, cx + Math.sin(a) * r1, cy - Math.cos(a) * r1,
      cx + Math.sin(a) * r2, cy - Math.cos(a) * r2, color, width);
  }

  function faceAnalog(ctx, st) {
    const p = clockParts(st), cx = 120, cy = 110;
    ctx.lineCap = "round";
    ctx.strokeStyle = "#364342";
    ctx.lineWidth = 1;
    ctx.beginPath(); ctx.arc(cx, cy, 100, 0, TAU); ctx.stroke();
    for (let i = 0; i < 60; i++) {
      const major = i % 5 === 0;
      radial(ctx, cx, cy, TAU * i / 60, major ? 85 : 92, 97,
        major ? "#C4CCC2" : "#63716C", major ? 2.7 : 1);
    }
    for (const [n, a] of [[12, 0], [6, Math.PI], [9, 1.5 * Math.PI]]) {
      digits(ctx, String(n), cx + 70 * Math.sin(a), cy - 70 * Math.cos(a) - 9, "analog", "#EDEEE4");
    }
    panel(ctx, 172, 100, 28, 20, 3, "#293532");
    label(ctx, p.loc.day || "—", 186, 110, 12, "#F4EEE1", "center", 600);
    if (p.suffix) label(ctx, p.suffix, cx, 142, 10, "#A6B1AA", "center");
    if (p.valid) {
      const minutes = p.loc.minute + p.second / 60;
      radial(ctx, cx, cy, TAU * ((p.loc.hour % 12) + minutes / 60) / 12, -6, 50, "#F3EBDB", 7);
      radial(ctx, cx, cy, TAU * minutes / 60, -8, 77, "#F3EBDB", 4);
      radial(ctx, cx, cy, TAU * p.second / 60, -17, 86, "#F18B59", 1.7);
    }
    dot(ctx, cx, cy, 4, "#F18B59");
    dot(ctx, cx, cy, 1.5, "#26312C");
  }

  function faceRings(ctx, st) {
    const p = clockParts(st), cx = 120, cy = 110;
    const m = p.valid ? p.loc.minute + p.second / 60 : 0;
    const h = p.valid ? (p.loc.hour % 12) + m / 60 : 0;
    const rings = [[96,h / 12,"#54CFAB"],[80,m / 60,"#91CFE4"],[64,p.second / 60,"#F3A46D"]];
    for (const [r, fraction, col] of rings) {
      ctx.lineCap = "round";
      ctx.lineWidth = 9;
      ctx.strokeStyle = "#263338";
      ctx.beginPath(); ctx.arc(cx, cy, r, 0, TAU); ctx.stroke();
      if (fraction > 0) {
        ctx.strokeStyle = col;
        ctx.beginPath(); ctx.arc(cx, cy, r, -TAU / 4, TAU * (fraction - 0.25)); ctx.stroke();
      }
    }
    digits(ctx, p.time, cx, 86, "rings", "#F2F4EA");
    const date = p.loc.month && p.loc.day ? two(p.loc.month) + "/" + two(p.loc.day) : "—";
    label(ctx, [date, p.suffix].filter(Boolean).join("  "), cx, 140, 11, "#A3B6B9", "center");
  }

  function faceMinimal(ctx, st, t) {
    const p = clockParts(st);
    digits(ctx, p.time, 120, 69, "minimal", "#282C2A");
    if (p.suffix) label(ctx, p.suffix, 215, 49, 11, "#696D65", "right", 600);
    label(ctx, dateStr(st, t), 120, 171, 14, "#565C53", "center");
    for (let i = 0; i < 30; i++) {
      const x = 32 + i * 176 / 29, active = p.valid && i === Math.floor(p.second / 2);
      line(ctx, x, 198 - (active ? 4 : 2), x, 201, active ? "#282C2A" : "#C5C4B8", active ? 2 : 1);
    }
  }

  function miniIcon(ctx, kind, x, y, color) {
    ctx.strokeStyle = color;
    ctx.lineCap = "round";
    ctx.lineJoin = "round";
    ctx.lineWidth = 1.5;
    if (kind === "weather") {
      ctx.beginPath(); ctx.arc(x, y, 4, 0, TAU); ctx.stroke();
      for (let i = 0; i < 8; i++) radial(ctx, x, y, TAU * i / 8, 6, 8, color, 1.4);
    } else if (kind === "timer") {
      ctx.beginPath(); ctx.arc(x, y, 6, 0, TAU); ctx.stroke();
      ctx.beginPath(); ctx.moveTo(x, y - 3.5); ctx.lineTo(x, y); ctx.lineTo(x + 3, y + 1); ctx.stroke();
    } else {
      rr(ctx, x - 6, y - 6, 12, 12, 2); ctx.stroke();
      ctx.beginPath(); ctx.moveTo(x - 3.5, y); ctx.lineTo(x - 1, y + 2.5); ctx.lineTo(x + 4, y - 3); ctx.stroke();
    }
  }

  function reminderTime(st, due) {
    const local = new Date((due + (st.location?.utc_offset || 0)) * 1000);
    return two(local.getUTCHours()) + ":" + two(local.getUTCMinutes());
  }

  function faceModular(ctx, st, t) {
    const p = clockParts(st), w = st.weather || {};
    const noObservation = w.updated === 0 && !w.obs_time && !w.text && !w.source;
    label(ctx, dateStr(st, t), 14, 27, 13, "#AABBB6", "left", 550, 172);
    if (p.suffix) label(ctx, p.suffix, 226, 27, 11, "#AABBB6", "right", 600);
    digits(ctx, p.time, 120, 48, "modular", "#F3F0E9");
    const timer = (st.timers || []).find(tm => tm.running);
    const remaining = timer ? Math.max(0, Math.floor(timer.live_remain ?? timer.remain_sec ?? 0)) : 0;
    const zh = (t.locale || st.locale || "").startsWith("zh");
    const count = Array.isArray(st.todos) ? st.todos.filter(td => !td.done).length : null;
    const tiles = [
      {bg:"#243034", ink:"#AFD5DC", icon:"weather", title:st.location?.city || st.city || w.city || (zh ? "天气" : "WEATHER"),
       value:noObservation || w.temp == null || w.temp === "" || !Number.isFinite(Number(w.temp)) ? "—" : Math.round(Number(w.temp)) + "°"},
      {bg:"#25332D", ink:"#B1D2AE", icon:timer ? "timer" : "todo",
       title:timer ? (zh ? "倒计时" : "TIMER") : (zh ? "待办" : "TO DO"),
       value:timer ? two(Math.floor(remaining / 60)) + ":" + two(remaining % 60) : count ?? "—"},
    ];
    const next = st.device?.reminders ? st.next_reminder : null;
    if (next && next.due > st.server_time) {
      const minutes = Math.ceil((next.due - st.server_time) / 60);
      const units = zh ? ["分", "时", "天"] : ["m", "h", "d"];
      const scale = minutes >= 1440 ? 2 : minutes >= 60 ? 1 : 0;
      const number = Math.floor(minutes / [1, 60, 1440][scale]);
      const kind = (zh ? {alarm: "闹钟", timer: "计时", focus: "专注"} : {alarm: "Alm", timer: "Tmr", focus: "Foc"})[next.kind] || "";
      const duration = minutes >= 144000 ? (zh ? "99天+" : "99d+") : number + units[scale];
      Object.assign(tiles[1], {icon: "timer", wideTitle: minutes >= 144000, title: kind + (zh ? "" : " ") + duration,
        value: reminderTime(st, next.due)});
    }
    tiles.forEach((tile, i) => {
      const x = 12 + 112 * i;
      panel(ctx, x, 133, 104, 78, 10, tile.bg);
      miniIcon(ctx, tile.icon, x + 16, 149, tile.ink);
      label(ctx, tile.title, x + (tile.wideTitle ? 23 : 29), 150, 10, tile.ink, "left", 650, tile.wideTitle ? 79 : 68);
      const val = String(tile.value), degree = val.endsWith("°");
      const body = degree ? val.slice(0, -1) : val;
      if (/^-?[0-9:]{1,5}$/.test(body)) {
        digits(ctx, body, x + 52 - (degree ? 4 : 0), 171, "tile", "#F3F0E9");
        if (degree) {
          ctx.beginPath(); ctx.arc(x + 52 + body.length * 10, 174, 2.4, 0, TAU);
          ctx.strokeStyle = "#F3F0E9"; ctx.lineWidth = 1.5; ctx.stroke();
        }
      } else {
        label(ctx, val, x + 52, 183, 22, "#F3F0E9", "center", 550, 85);
      }
    });
  }

  // Four straight runs and four quarter circles, equally spaced by distance around the case.
  function perimeterPoint(fraction) {
    const left = 14, right = 226, top = 16, bottom = 205, r = 20;
    const w = right - left - 2 * r, h = bottom - top - 2 * r, arc = Math.PI * r / 2;
    let d = (fraction * (2 * w + 2 * h + 4 * arc) + w / 2) % (2 * w + 2 * h + 4 * arc);
    for (const [length, fn] of [
      [w, n => [left + r + n, top]], [arc,n => [right-r+r*Math.sin(n/r),top+r-r*Math.cos(n/r)]],
      [h, n => [right,top+r+n]], [arc,n => [right-r+r*Math.cos(n/r),bottom-r+r*Math.sin(n/r)]],
      [w, n => [right-r-n,bottom]], [arc,n => [left+r-r*Math.sin(n/r),bottom-r+r*Math.cos(n/r)]],
      [h, n => [left,bottom-r-n]], [arc,n => [left+r-r*Math.cos(n/r),top+r-r*Math.sin(n/r)]],
    ]) {
      if (d <= length) return fn(d);
      d -= length;
    }
    return [120, top];
  }
  const amberDots = Array.from({length:60}, (_,i) => perimeterPoint(i / 60));

  function facePixel(ctx, st, t) {
    const p = clockParts(st);
    amberDots.forEach(([x,y], i) => {
      const active = p.valid && i === p.second;
      dot(ctx, x, y, active ? 3 : i % 5 === 0 ? 2.2 : 1.5,
        active ? "#FFC275" : p.valid && i < p.second ? "#9D6939" : "#513A28");
    });
    digits(ctx, p.time, 120, 68, "pixel", "#FFC275");
    label(ctx, [dateStr(st, t), p.suffix].filter(Boolean).join("   "), 120, 165, 13, "#C3AA8A", "center");
  }

  function pageAgent(ctx, st, t) {
    const agent = st.agent || {};
    const s = agent.state || "idle";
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
    const title = agent.title || (t.labels && t.labels.waiting_task) || "";
    text(ctx, ellipsis(ctx, title, 208), 120, 168, 18, C.txt, "center", 500);
    ctx.font = "14px -apple-system,'Segoe UI','Microsoft YaHei',sans-serif";
    if (agent.detail) text(ctx, ellipsis(ctx, agent.detail, 208), 120, 194, 14, C.dim, "center");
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

    const desktop = !!st.device?.reminders;
    const x0 = 20, cw = 29, y0 = desktop ? 56 : 68, ch = desktop ? 19 : 23;
    const wds = t.weekdays || ["M", "T", "W", "T", "F", "S", "S"];
    for (let c = 0; c < 7; c++) {
      text(ctx, wds[c], x0 + c * cw + cw / 2, desktop ? 48 : 56, 10, "#39424f", "center", 500);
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

    if (desktop) {
      const next = st.next_reminder;
      line(ctx, 16, 174, 224, 174, C.track);
      text(ctx, isEn ? "Up next" : "下一项", 16, 186, 11, C.dim);
      if (st.quiet_active) text(ctx, isEn ? "Quiet" : "免打扰", 224, 186, 11, C.dim, "right");
      if (!next || !st.server_time) {
        text(ctx, !st.server_time ? (isEn ? "Waiting for time" : "等待校时") : (isEn ? "No reminders" : "暂无提醒"), 16, 207, 12, C.dim);
      } else {
        const clock = reminderTime(st, next.due);
        const kind = (isEn ? {focus:"Focus", timer:"Timer", alarm:"Alarm"} : {focus:"专注", timer:"倒计时", alarm:"闹钟"})[next.kind] || "";
        const label = next.kind !== "focus" && st.quiet?.hide_labels === false && next.label ? next.label : kind;
        const minutes = Math.max(0, Math.ceil((next.due - st.server_time) / 60));
        const hours = Math.floor(minutes / 60);
        let delta = minutes + (isEn ? "m" : "分钟");
        if (minutes >= 1440) delta = Math.floor(hours / 24) + (isEn ? "d " : "天") + hours % 24 + (isEn ? "h" : "小时");
        else if (minutes >= 60) delta = hours + (isEn ? "h " : "小时") + minutes % 60 + (isEn ? "m" : "分");
        const relative = isEn ? "in " + delta : delta + "后";
        ctx.font = "12px 'Segoe UI','Microsoft YaHei',sans-serif";
        text(ctx, ellipsis(ctx, clock + " " + label, 198 - ctx.measureText(relative).width), 16, 207, 12, C.txt);
        text(ctx, relative, 224, 207, 12, C.acc, "right");
      }
    }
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

    if (w.humidity) text(ctx, `${t.labels?.humidity || ""} ${w.humidity}%`, 120, 178, 12, C.dim, "center");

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
    const desktop = !!st.device?.reminders;
    const f = st.device?.focus;
    const session = desktop && f && (f.state === "running" || f.state === "paused" || (f.state === "done" && !tm?.running));
    const local = desktop && (session || !tm);
    const en = t.locale === "en-US";
    const running = local ? session && f.state === "running" : !!tm?.running;
    let left = tm ? (tm.live_remain ?? tm.remain_sec) : 0;
    if (local) {
      left = session ? f.remain : 1500;
      if (running && f.due && st.device_online) left = Math.max(0, f.due - st.server_time);
    }
    let title = tm?.label || t.labels?.focus || "FOCUS";
    if (local) title = en ? "25 min focus" : "25分钟专注";
    else if (desktop && (st.quiet?.hide_labels !== false || !tm?.label)) title = en ? "Timer" : "倒计时";
    text(ctx, title, 120, desktop ? 37 : 46, 14, C.dim, "center");
    const digits = two(Math.floor(left / 60)) + ":" + two(left % 60);
    bigTime(ctx, digits, 120, 70, desktop && digits.length > 5 ? 42 : 58, running ? C.green : desktop ? C.txt : C.off);
    let status = desktop ? (en ? "Ready" : "就绪") : t.labels?.not_started || "—";
    if (running) status = desktop ? (en ? "Running" : "运行中") : t.labels?.running_timer || "RUNNING";
    else if (session && f.state === "done") status = en ? "Finished" : "已完成";
    else if (session || (!local && tm)) status = desktop ? (en ? "Paused" : "已暂停") : t.labels?.paused || "PAUSED";
    text(ctx, status, 120, desktop ? 153 : 176, 14, running ? C.green : C.dim, "center");
    if (desktop) {
      const action = session && f.state === "running" ? (en ? "pause" : "暂停") :
        session && f.state === "paused" ? (en ? "resume" : "继续") : (en ? "start focus" : "启动专注");
      const hint = session && (f.state === "running" || f.state === "paused") ? "Hold 1s, release to " + action : "Hold 1s, release for focus";
      text(ctx, en ? hint : "按住1秒松开" + action, 120, 187, 13, C.acc, "center");
      if (st.quiet_active) text(ctx, en ? "Quiet" : "免打扰", 120, 208, 11, C.dim, "center");
    }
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
    if (st.alarm.label && (!st.device?.reminders || st.quiet?.hide_labels === false)) text(ctx, st.alarm.label, cx, 192, 11, C.dim, "center");
  }

  const CLOCK_FACES = {
    flip: faceFlip, analog: faceAnalog, rings: faceRings,
    minimal: faceMinimal, modular: faceModular, pixel: facePixel,
  };

  const PAGES = { agent: pageAgent, calendar: pageCalendar, weather: pageWeather,
                  market: pageMarket, todo: pageTodo, timer: pageTimer };

  const ORDER = ["agent", "clock", "calendar", "weather", "market", "todo", "timer"];

  function displayOrder(pages) {
    const selected = pages?.display_order;
    if (Array.isArray(selected) && selected.length >= 1 && selected.length <= ORDER.length &&
        selected.every(page => ORDER.includes(page)) && new Set(selected).size === selected.length) {
      return selected.slice();
    }
    return ORDER.slice();
  }

  function pageDots(ctx, st) {
    const page = st.pages?.current || "clock";
    const order = displayOrder(st.pages);
    const cur = order.indexOf(page);
    if (cur < 0) return;
    const ink = page === "clock" && st.face === "minimal" ? ["#4E554C", "#C3C4B8"] :
                page === "clock" && st.face === "pixel" ? ["#DDAA6E", "#61472E"] : [C.acc, "#354044"];
    const firstX = 120 - (order.length - 1) * 11 / 2;
    order.forEach((_, i) => dot(ctx, firstX + i * 11, 228, i === cur ? 2.6 : 1.6, ink[i === cur ? 0 : 1]));
  }

  function alertSummary(ctx, alert) {
    const urgent = /^(severe|extreme)$/i.test(alert.severity);
    ctx.fillStyle = urgent ? "#8B3E35" : "#73522C";
    ctx.fillRect(0, 220, 240, 20);
    const count = alert.count > 1 ? " +" + (alert.count - 1) : "";
    label(ctx, alert.event + count, 9, 230, 12, "#FFF7E9", "left", 600, 222);
  }

  function twoLines(ctx, value, x, y, size, step, color, weight) {
    const words = String(value || "").trim().split(/\s+/);
    ctx.font = weight + " " + size + "px 'Segoe UI','Microsoft YaHei',sans-serif";
    let first = "";
    while (words.length) {
      const next = [first, words[0]].filter(Boolean).join(" ");
      if (first && ctx.measureText(next).width > 204) break;
      first = next;
      words.shift();
    }
    label(ctx, first, x, y, size, color, "left", weight, 204);
    if (words.length) label(ctx, words.join(" "), x, y + step, size, color, "left", weight, 204);
  }

  function alertArt(ctx, event, elapsed) {
    const x0 = 18, y0 = 99, width = 204, height = 48;
    ctx.save();
    ctx.beginPath(); ctx.rect(x0, y0, width, height); ctx.clip();
    ctx.translate(x0, y0);
    ctx.lineCap = "round";
    const ts = Math.max(0, Number(elapsed) || 0) / 1000;
    if (/flood|high water|inundation|surge/i.test(event)) {
      for (let i = 0; i < 3; i++) {
        ctx.beginPath();
        for (let x = 0; x <= width; x += 2) {
          const y = 8 + 14 * i + 4.5 * Math.sin(x / (19 + i * 3) + i * 1.7 - ts * (1 - i * 0.13));
          if (x === 0) ctx.moveTo(x,y); else ctx.lineTo(x,y);
        }
        ctx.strokeStyle = ["#88D9D8","#539CAB","#336775"][i];
        ctx.lineWidth = 1.8;
        ctx.stroke();
      }
    } else if (/wind|gust|tornado|hurricane|gale|tropical storm/i.test(event)) {
      for (let i = 0; i < 3; i++) {
        const y = 9 + i * 13;
        const shift = Math.sin(ts * 1.1 + i * 1.9) * 11;
        ctx.beginPath();
        ctx.moveTo(4 + i * 9 + shift, y + 3);
        ctx.bezierCurveTo(67 + shift, y + 3, 82 + shift, y - 7, 126 + shift, y - 2);
        ctx.quadraticCurveTo(143 + shift, y + 1, 165 + shift - i * 8, y);
        ctx.strokeStyle = ["#A0DADA","#639DA3","#376976"][i]; ctx.lineWidth = 2; ctx.stroke();
        line(ctx, 180 + shift - i * 8, y, 197 + shift - i * 8, y, ctx.strokeStyle, 1.5);
      }
    } else {
      for (let i = 0; i < 3; i++) {
        const radius = 29 + i * 20 + 2.5 * Math.sin(ts + i * 0.4);
        ctx.beginPath(); ctx.ellipse(102, 54, radius * 1.38, radius * 0.66, 0, Math.PI, TAU);
        ctx.strokeStyle = ["#9EBFB6","#658E92","#3C6672"][i]; ctx.lineWidth = 1.8; ctx.stroke();
      }
    }
    ctx.restore();
  }

  function alertCard(ctx, a) {
    ctx.fillStyle = "#101820"; ctx.fillRect(0,0,240,240);
    const severity = String(a.severity || "").trim();
    label(ctx, a.preview ? "PREVIEW" : "NWS ALERT", 18, 19, 11, "#C3D3D2", "left", 650, 100);
    label(ctx, severity.toUpperCase(), 222, 19, 11,
      /^(severe|extreme)$/i.test(severity) ? "#FF826F" : "#EDBA72", "right", 700, 100);
    twoLines(ctx, a.event || "Weather alert", 18, 53, 21, 25, "#F1F4EE", 650);
    alertArt(ctx, a.event || "", a.elapsed_ms);
    twoLines(ctx, a.area, 18, 165, 15, 20, "#CEDBD9", 500);
    if (a.ends) {
      line(ctx, 18,201.5,222,201.5,"#374952");
      const iso = /^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2})(?::\d{2}(?:\.\d+)?)?(Z|[+-]\d{2}:?\d{2})?$/.exec(String(a.ends));
      const end = iso ? [iso[1],iso[2],iso[3] === "Z" ? "UTC" : iso[3]].filter(Boolean).join(" ") : a.ends;
      label(ctx, "Until " + end, 18, 218, 12, "#B1C2C6", "left", 500, 204);
    }
  }

  function draw(canvas, st = {}, t = {}) {
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    ctx.save();
    try {
      ctx.setTransform(canvas.width / 240, 0, 0, canvas.height / 240, 0, 0);
      const page = st.pages?.current || "clock";
      if (st.alert_playback && !st.alarm) {
        alertCard(ctx, st.alert_playback);
        return;
      }
      ctx.fillStyle = page === "clock" ? FACE_BG[st.face] || FACE_BG.flip : C.bg;
      ctx.fillRect(0,0,240,240);
      if (page === "clock") {
        (CLOCK_FACES[st.face] || faceFlip)(ctx, st, t);
      } else {
        topBar(ctx, st, t);
        (PAGES[page] || pageAgent)(ctx, st, t);
      }
      if (st.alert?.event && Number(st.alert.count ?? 1) > 0) alertSummary(ctx, st.alert);
      else pageDots(ctx, st);
      alarmOverlay(ctx, st, t);
    } finally {
      ctx.restore();
    }
  }

  global.Preview = { draw, displayOrder, PAGES, CLOCK_FACES, C, STATE_COLOR };
})(window);
