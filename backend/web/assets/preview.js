/* 240×240 设备画面预览 · 表盘库版
 * Clock layouts and playback overlays use the native display coordinates.
 */
(function (global) {
  const C = {
    bg: "#080c08", card: "#141b24", cardEdge: "#232c38", seam: "#080b0f",
    txt: "#e6edf3", dim: "#8b949e", faint: "#4d5763", track: "#1b232e",
    acc: "#39d0a8", blue: "#58a6ff", purple: "#a371f7", cyan: "#39c5cf",
    amber: "#e3b341", green: "#39d0a8", red: "#f85149", orange: "#db6d28",
    off: "#3a424d",
  };

  const STATE_COLOR = {
    idle: C.blue, thinking: C.purple, writing: C.cyan, running: C.amber,
    done: C.green, error: C.red, confirm: C.orange, off: C.off,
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

  function ellipsis(ctx, str, maxW) {
    if (ctx.measureText(str).width <= maxW) return str;
    const chars=Array.from(str), suffix="…";
    while (chars.length && ctx.measureText(chars.join("")+suffix).width>maxW) chars.pop();
    return ctx.measureText(suffix).width<=maxW ? chars.join("")+suffix : "";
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
      panel(ctx,x,50,106,114,13,"#080A0C");
      panel(ctx,x,47,106,113,12,"#474A4B");
      ctx.save();
      rr(ctx, x, 48, 106, 112, 11);
      ctx.clip();
      ctx.fillStyle = "#2A2D30";
      ctx.fillRect(x, 48, 106, 112);
      ctx.fillStyle = "#222528";
      ctx.fillRect(x, 104, 106, 56);
      digits(ctx, pair, x + 53, 66, "flip", "#F4EFE5");
      line(ctx, x, 104, x + 106, 104, "#161819", 2);
      line(ctx,x+3,106,x+103,106,"#373A3C");
      for (const hx of [x+1,x+101]) {
        panel(ctx,hx,100,4,10,2,"#101214");
        ctx.fillStyle="#59605E"; ctx.fillRect(hx+1,101,2,6);
      }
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
    ctx.strokeStyle="#26302E";
    ctx.beginPath(); ctx.arc(cx,cy,82,0,TAU); ctx.stroke();
    for (let i = 0; i < 60; i++) {
      const major = i % 5 === 0;
      radial(ctx, cx, cy, TAU * i / 60, major ? 85 : 92, 97,
        major ? "#C4CCC2" : "#63716C", major ? 2.7 : 1);
      if (major) radial(ctx,cx,cy,TAU*i/60,90,95,"#F7F0DC",1.4);
    }
    for (const [n, a] of [[12, 0], [6, Math.PI], [9, 1.5 * Math.PI]]) {
      digits(ctx, String(n), cx + 70 * Math.sin(a), cy - 70 * Math.cos(a) - 9, "analog", "#EDEEE4");
    }
    panel(ctx,171,99,30,22,5,"#56625B");
    panel(ctx,172,100,28,20,4,"#303B34");
    label(ctx, p.loc.day || "—", 186, 110, 12, "#F4EEE1", "center", 600);
    if (p.suffix) label(ctx, p.suffix, cx, 142, 10, "#A6B1AA", "center");
    if (p.valid) {
      const minutes = p.loc.minute + p.second / 60;
      radial(ctx, cx, cy, TAU * ((p.loc.hour % 12) + minutes / 60) / 12, -6, 50, "#F3EBDB", 7);
      radial(ctx,cx,cy,TAU*((p.loc.hour%12)+minutes/60)/12,14,44,"#899F91",2.1);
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
    for(let i=0;i<12;i++) radial(ctx,cx,cy,TAU*i/12,103,106,i%3===0?"#61716D":"#344340",i%3===0?1.8:1.1);
    for (const [r, fraction, col] of rings) {
      ctx.lineCap = "round";
      ctx.lineWidth = 9;
      ctx.strokeStyle = "#263338";
      ctx.beginPath(); ctx.arc(cx, cy, r, 0, TAU); ctx.stroke();
      if (fraction > 0) {
        ctx.strokeStyle = col;
        ctx.beginPath(); ctx.arc(cx, cy, r, -TAU / 4, TAU * (fraction - 0.25)); ctx.stroke();
      }
      if (p.valid) {
        const a=TAU*fraction, x=cx+r*Math.sin(a), y=cy-r*Math.cos(a);
        if (!fraction) dot(ctx,x,y,4,col);
        dot(ctx,x,y,1.5,"#E6ECE1");
      }
    }
    digits(ctx, p.time, cx, 86, "rings", "#F2F4EA");
    const date = p.loc.month && p.loc.day ? two(p.loc.month) + "/" + two(p.loc.day) : "—";
    label(ctx,date,cx,140,11,"#A3B6B9","center");
    if (p.suffix) label(ctx,p.suffix,cx,70,11,"#9CACA9","center");
  }

  function faceMinimal(ctx, st, t) {
    const p = clockParts(st);
    digits(ctx, p.time, 120, 69, "minimal", "#282C2A");
    label(ctx,st.location?.city || st.city || "",16,37,13,"#505B53","left",550,159);
    if (p.suffix) label(ctx,p.suffix,225,37,11,"#505B53","right",600);
    line(ctx,16,52,224,52,"#CAC8B9");
    label(ctx,dateStr(st,t),120,165,14,"#535E55","center");
    for (let i = 0; i < 30; i++) {
      const x = 32 + i * 176 / 29, active = p.valid && i === Math.floor(p.second / 2);
      line(ctx,x,200-(active?7:i%5===0?5:2),x,200,active?"#3F6653":"#B1B5A5",active?2.4:1.2);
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
      panel(ctx,x,133,104,78,13,i?"#394940":"#39484A");
      panel(ctx,x+1,134,102,76,12,tile.bg);
      line(ctx,x+12,164,x+91,164,i?"#394A3E":"#38494B");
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
      if (active) dot(ctx,x,y,5.1,"#674224");
      dot(ctx,x,y,active?3.1:i%5===0?2.1:1.25,active?"#FFDC9D":p.valid&&i<p.second?"#B17B44":"#644931");
    });
    digits(ctx, p.time, 120, 68, "pixel", "#FFC275");
    if (p.suffix) label(ctx,p.suffix,120,49,11,"#B89B78","center");
    label(ctx,dateStr(st,t),120,165,13,"#B89B78","center");
  }

  const desk = {
    panel:"#19272C", ink:"#F2EBDC", muted:"#ABBAB7", edge:"#3C5154",
    mint:"#75D8BC", amber:"#F2B77E", blue:"#92C9E6", rose:"#F29B90"
  };
  function localeEn(st,t) { return (t.locale || st.locale || "").startsWith("en"); }
  function deskLabel(ctx,value,x,y,w,color=desk.ink,align="left") {
    label(ctx,value,x,y,16,color,align,400,w);
  }
  function deskHeader(ctx,title,right,color) {
    panel(ctx,13,14,4,15,2,color);
    deskLabel(ctx,title,24,22,124);
    deskLabel(ctx,right,226,22,79,desk.muted,"right");
  }
  function deskLine(ctx,x,y,ex,ey,width,color) {
    ctx.save(); ctx.lineCap="round"; line(ctx,x,y,ex,ey,color,width); ctx.restore();
  }
  function figureWidth(value,style) {
    const [w]=CLOCK_STYLES[style];
    return [...value].reduce((n,ch)=>n+(ch===":"||ch==="-" ? Math.floor(w/3) : w)+2,-2);
  }
  function deskFigure(ctx,value,style,x,y,color) {
    const [w,h,stroke]=CLOCK_STYLES[style];
    for(const ch of value) {
      let width=w;
      if(ch===":" || ch==="-") {
        width=Math.floor(w/3);
        if(ch==="-") deskLine(ctx,x,y+h/2,x+width-1,y+h/2,Math.max(2,Math.floor(h/15)),color);
        else for(const pos of [1/3,2/3]) dot(ctx,x+width/2,y+h*pos,Math.max(1,Math.floor(h/20)),color);
      } else {
        ctx.save(); ctx.translate(x,y); ctx.scale(w/40,h/64);
        ctx.lineCap=ctx.lineJoin="round"; ctx.lineWidth=stroke; ctx.strokeStyle=color;
        ctx.stroke(CLOCK_PATHS[Number(ch)]); ctx.restore();
      }
      x+=width+2;
    }
  }

  function pageAgent(ctx,st,t) {
    const en=localeEn(st,t), a=st.agent||{}, s=a.state||"idle", x=119,y=77;
    const col=({done:desk.mint,writing:desk.mint,error:desk.rose,confirm:desk.amber,
      running:desk.amber,thinking:"#C2A6E9",off:desk.muted})[s]||desk.blue;
    deskHeader(ctx,en?"Assistant":"助手",st.device?.name||"",col);
    panel(ctx,12,40,216,110,15,desk.panel);
    dot(ctx,x,y,34,desk.edge);dot(ctx,x,y,32,desk.panel);
    const stroke=(x1,y1,x2,y2,w)=>deskLine(ctx,x+x1,y+y1,x+x2,y+y2,w,col);
    if(s==="done"){stroke(-12,0,-4,8,4);stroke(-4,8,14,-10,4);}
    else if(s==="error"){stroke(-9,-9,9,9,4);stroke(9,-9,-9,9,4);}
    else if(s==="confirm"){stroke(0,-12,0,2,4);dot(ctx,x,y+11,2,col);}
    else if(s==="thinking") for(const dx of [-10,0,10]) dot(ctx,x+dx,y,3,col);
    else if(s==="writing"){stroke(-11,10,7,-9,5);stroke(-12,13,12,13,2);}
    else if(s==="running"){stroke(-14,4,-8,4,3);stroke(-8,4,-4,-9,3);stroke(-4,-9,2,11,3);stroke(2,11,7,-2,3);stroke(7,-2,15,-2,3);}
    else if(s==="off") stroke(-11,0,11,0,3);
    else {dot(ctx,x,y,13,col);dot(ctx,x+5,y-5,12,desk.panel);}
    const hook = a.slot==="Hook" && (en ?
      {thinking:"Working",confirm:"Needs you",done:"Turn complete"} :
      {thinking:"处理中",confirm:"等你操作",done:"本轮完成"})[s];
    deskLabel(ctx,hook||t.states?.[s]||s,120,128,190,col,"center");
    deskLabel(ctx,a.title||t.labels?.waiting_task||(en?"Waiting for task":"等待任务"),16,174,208);
    deskLabel(ctx,a.detail||"",16,202,208,desk.muted);
  }

  function pageCalendar(ctx,st,t) {
    const en=localeEn(st,t), cal=st.calendar||{}, ready=st.server_time>1600000000;
    if(ready && cal.month) {
      const month=t.months?.[cal.month-1]||cal.month;
      deskHeader(ctx,en?month+" "+cal.year:cal.year+"年"+cal.month+"月",t.weekdays_full?.[st.local?.weekday]||"",desk.mint);
      const days=t.weekdays||(en?["M","T","W","T","F","S","S"]:["一","二","三","四","五","六","日"]);
      days.slice(0,7).forEach((day,c)=>deskLabel(ctx,day,27+c*31,47,29,c>=5?desk.amber:desk.muted,"center"));
      line(ctx,15,59,225,59,desk.edge);
      (cal.rows||[]).slice(0,6).forEach((row,r)=>row.slice(0,7).forEach((d,c)=>{
        if(!d) return;
        const rowStep=cal.rows.length>=6?17:cal.rows.length===5?21:25;
        const x=27+c*31,y=71+r*rowStep,selected=d===cal.today,num=String(d);
        if(selected) panel(ctx,x-13,y-8,26,17,7,desk.mint);
        const color=selected?C.bg:c>=5?desk.amber:desk.ink;
        let xx=x-(num.length*9+(num.length-1)*2)/2;
        for(const digit of num) {
          ctx.save();ctx.translate(xx,y-6);ctx.scale(9/40,13/64);ctx.strokeStyle=color;
          ctx.lineCap=ctx.lineJoin="round";ctx.lineWidth=CLOCK_STYLES.analog[2];
          ctx.stroke(CLOCK_PATHS[Number(digit)]);ctx.restore();xx+=11;
        }
      }));
    } else {
      deskHeader(ctx,en?"Calendar":"日历","",desk.mint);deskLine(ctx,102,97,138,97,3,desk.muted);
    }
    panel(ctx,12,169,216,47,10,desk.panel);
    const next=st.next_reminder, quiet=!!st.quiet_active;
    if(!ready || !next) {
      deskLabel(ctx,en?"Up next":"下一项",22,181,80,desk.mint);
      if(quiet) deskLabel(ctx,en?"Quiet":"免打扰",217,181,74,desk.amber,"right");
      deskLabel(ctx,!ready?(en?"Waiting for clock":"等待校时"):(en?"No reminders":"暂无提醒"),22,202,195);
      return;
    }
    const m=Math.max(0,Math.ceil((next.due-st.server_time)/60)),h=Math.floor(m/60);
    const relative=m>=1440 ? (en?"in "+Math.floor(h/24)+"d "+h%24+"h":Math.floor(h/24)+"天"+h%24+"小时后"):
      m>=60 ? (en?"in "+h+"h "+m%60+"m":h+"小时"+m%60+"分后"):(en?"in "+m+"m":m+"分钟后");
    deskLabel(ctx,reminderTime(st,next.due),22,181,66,desk.mint);
    deskLabel(ctx,relative,218,181,129,desk.muted,"right");
    const kind=(en?{focus:"Focus",timer:"Timer",alarm:"Alarm"}:{focus:"专注",timer:"倒计时",alarm:"闹钟"})[next.kind]||"";
    deskLabel(ctx,st.quiet?.hide_labels===false && next.kind!=="focus" && next.label?next.label:kind,22,202,quiet?126:196);
    if(quiet) deskLabel(ctx,en?"Quiet":"免打扰",218,202,65,desk.amber,"right");
  }

  function weatherScene(ctx,text) {
    const s=String(text||"").toLowerCase(),x=177,y=76;
    const sky=/雷|storm|thunder|hail|冰雹/.test(s)?"storm":/雪|snow/.test(s)?"snow":
      /雨|rain|drizzle|shower/.test(s)?"wet":/雾|霾|fog|haze|mist/.test(s)?"fog":
      /多云|partly|间晴|mostly sunny/.test(s)?"partial":/阴|云|cloud|overcast/.test(s)?"cloud":
      /晴|clear|sunny/.test(s)?"clear":"unknown";
    if(sky==="unknown"){deskLine(ctx,x-13,y+8,x+13,y+8,3,desk.muted);return;}
    if(sky==="clear"||sky==="partial") {
      const sx=x+(sky==="clear"?0:10),sy=y-(sky==="clear"?0:5);
      for(let i=0;i<8;++i){const a=i*Math.PI/4;
        deskLine(ctx,sx+18*Math.cos(a),sy+18*Math.sin(a),sx+23*Math.cos(a),sy+23*Math.sin(a),2,desk.amber);}
      dot(ctx,sx,sy,13,desk.amber); if(sky==="clear")return;
    }
    if(sky==="fog"){for(let i=0;i<4;++i)deskLine(ctx,x-21+(i%2)*7,y-8+i*8,x+16+(i%2)*7,y-8+i*8,3,desk.muted);return;}
    const cloud=sky==="storm"?"#B8B1D1":"#C1D7DC";
    dot(ctx,x-15,y+6,10,cloud);dot(ctx,x-3,y,15,cloud);dot(ctx,x+12,y+4,10,cloud);panel(ctx,x-22,y+7,46,10,5,cloud);
    if(sky==="wet" || sky==="snow") for(let i=0;i<3;++i) {
      const dx=x-13+i*12;
      if(sky==="wet")deskLine(ctx,dx,y+23,dx-3,y+29,2,desk.blue);else dot(ctx,dx,y+24+i%2*4,2,desk.ink);
    }
    if(sky==="storm"){deskLine(ctx,x+3,y+17,x-4,y+27,3,desk.amber);deskLine(ctx,x-4,y+27,x+3,y+26,2,desk.amber);deskLine(ctx,x+3,y+26,x-3,y+34,3,desk.amber);}
  }

  function pageWeather(ctx,st,t) {
    const w=st.weather||{}, en=localeEn(st,t);
    deskHeader(ctx,w.city||(en?"Weather":"天气"),Number.isInteger(w.aqi)&&w.aqi>=0?"AQI "+w.aqi:"",desk.blue);
    panel(ctx,12,41,216,108,15,desk.panel);weatherScene(ctx,w.text);
    if(!Number.isInteger(w.temp)) deskLine(ctx,26,80,56,80,4,desk.muted);
    else {
      const value=String(w.temp), unit=w.unit==="F"?"°F":"°C";
      const style=figureWidth(value,"modular")<=103?"modular":"rings", width=figureWidth(value,style);
      if(width<=103){deskFigure(ctx,value,style,24,79-CLOCK_STYLES[style][1]/2,desk.ink);deskLabel(ctx,unit,27+width,67,31,desk.muted);}
      else deskLabel(ctx,value+unit,24,79,112);
    }
    deskLabel(ctx,w.text||(en?"No conditions":"暂无实况"),24,131,190);
    const names=en?["Low","High","Humidity"]:["最低","最高","湿度"];
    const temp=v=>Number.isInteger(v)?v+"°":"-";
    [temp(w.low),temp(w.high),Number.isInteger(w.humidity)?w.humidity+"%":"-"].forEach((v,i)=>{
      const x=16+i*73;deskLabel(ctx,names[i],x,165,68,desk.muted);deskLabel(ctx,v,x,186,68,i===2?desk.blue:desk.ink);
      if(i<2)line(ctx,x+63,159,x+63,191,desk.edge);
    });
    if(w.obs_time)deskLabel(ctx,w.obs_time,225,207,210,desk.muted,"right");
  }

  function pageTodo(ctx,st,t) {
    const en=localeEn(st,t), todos=st.todos||[], open=Array.isArray(st.todos)?todos.filter(v=>!v.done).length:"-";
    deskHeader(ctx,en?"Tasks":"待办",en?open+" open":"待做 "+open,desk.mint);
    if(!todos.length){
      panel(ctx,12,42,216,151,15,desk.panel);panel(ctx,100,66,40,43,7,desk.edge);panel(ctx,102,68,36,39,6,desk.panel);
      deskLine(ctx,108,88,116,96,3,desk.mint);deskLine(ctx,116,96,131,80,3,desk.mint);
      deskLabel(ctx,t.labels?.no_todo||(en?"No tasks":"暂无待办"),120,145,185,desk.ink,"center");return;
    }
    todos.slice(0,4).forEach((task,i)=>{
      const y=41+i*43;panel(ctx,12,y,216,38,9,desk.panel);
      panel(ctx,22,y+10,19,19,5,task.done?desk.mint:desk.edge);
      if(task.done){deskLine(ctx,26,y+19,30,y+23,2,C.bg);deskLine(ctx,30,y+23,37,y+15,2,C.bg);}
      else panel(ctx,24,y+12,15,15,3,desk.panel);
      deskLabel(ctx,task.text,51,y+19,167,task.done?desk.muted:desk.ink);
    });
  }

  function pageTimer(ctx,st,t) {
    const en=localeEn(st,t), tm=(st.timers||[]).slice(-1)[0], f=st.device?.focus||{};
    const supported=!!st.device?.reminders, active=f.state==="running"||f.state==="paused";
    const focus=supported && (active||!tm?.total_sec||(f.state==="done"&&!tm?.running));
    const running=focus?f.state==="running":!!tm?.running;
    const waiting=!!(focus?f.waiting:tm?.waiting);
    const title=focus?(en?"25 min focus":"25分钟专注"):(st.quiet?.hide_labels===false&&tm?.label?tm.label:(en?"Timer":"倒计时"));
    deskHeader(ctx,title,st.quiet_active?(en?"Quiet":"免打扰"):"",desk.amber);
    panel(ctx,12,41,216,116,15,desk.panel);
    let sec=focus?(f.remain??1500):(tm?.live_remain??tm?.remain_sec??0);
    if(focus && running && f.due && st.device_online)sec=Math.max(0,f.due-st.server_time);
    const total=focus?1500:tm?.total_sec, clock=two(Math.floor(sec/60))+":"+two(sec%60);
    if(waiting)deskLabel(ctx,"--:--",120,93,184,desk.muted,"center");
    else {
      const style=figureWidth(clock,"modular")<=190?"modular":"rings",width=figureWidth(clock,style);
      if(width<=190)deskFigure(ctx,clock,style,120-width/2,94-CLOCK_STYLES[style][1]/2,desk.ink);
      else deskLabel(ctx,clock,120,94,190,desk.ink,"center");
    }
    panel(ctx,25,141,190,4,2,desk.edge);
    const progress=Math.floor(190*Math.min(1,Math.max(0,(total-sec)/total)));
    if(!waiting && total>0 && progress>=4)panel(ctx,25,141,progress,4,2,desk.amber);
    const status=waiting?(en?"Waiting for clock":"等待校时"):running?(en?"Running":"运行中"):
      focus&&f.state==="done"?(en?"Finished":"已完成"):active||tm?.total_sec?(en?"Paused":"已暂停"):(en?"Ready":"就绪");
    deskLabel(ctx,status,120,177,205,running?desk.amber:desk.muted,"center");
    if(supported){
      const hint=f.state==="running"?(en?"Hold 1s, release to pause":"按住1秒松开暂停"):
        f.state==="paused"?(en?"Hold 1s, release to resume":"按住1秒松开继续"):(en?"Hold 1s, release for focus":"按住1秒松开启动专注");
      deskLabel(ctx,hint,120,205,217,desk.ink,"center");
    }
  }

  function marketMove(value,st) {
    return !value ? desk.muted : (value>0)===(st.settings?.color_scheme!=="cn") ? desk.mint : desk.rose;
  }
  function marketPlot(ctx,m,chart,x,y,w,h,detail,st) {
    const series=(m.series||[]).filter(Number.isFinite);
    const candles=chart==="candles" ? (m.candles||[]).filter(row=>row.length>=5&&row.every(Number.isFinite)) : [];
    if(chart==="candles" ? !candles.length : series.length<2) return false;
    if(detail) for(let i=0;i<3;i++) line(ctx,x,y+i*(h-1)/2,x+w,y+i*(h-1)/2,desk.edge);
    const bounds=candles.length ? candles.flatMap(row=>[row[2],row[3]]) : series;
    const lo=Math.min(...bounds),hi=Math.max(...bounds);
    const cy=v=>hi===lo?y+h/2:y+h-1-(v-lo)/(hi-lo)*(h-1);
    const dim=m.stale||st.device_online===false,color=dim?desk.muted:desk.blue;
    if(candles.length){
      const bodyWidth=Math.max(1,Math.min(11,Math.floor(w/candles.length)-2));
      candles.forEach(([,open,high,low,close],i)=>{
        const cx=x+Math.floor((i+0.5)*w/candles.length),ink=dim?desk.muted:marketMove(close-open,st);
        line(ctx,cx,cy(high),cx,cy(low),ink);
        ctx.fillStyle=ink;ctx.fillRect(cx-bodyWidth/2,Math.min(cy(open),cy(close)),bodyWidth,Math.max(1,Math.abs(cy(open)-cy(close))));
      });
      return true;
    }
    const trace=()=>{
      ctx.beginPath();ctx.moveTo(x,cy(series[0]));
      series.slice(1).forEach((v,i)=>ctx.lineTo(x+(i+1)*(w-1)/(series.length-1),cy(v)));
    };
    ctx.save();
    if(chart==="area"){
      trace();ctx.lineTo(x+w-1,y+h);ctx.lineTo(x,y+h);ctx.closePath();
      ctx.fillStyle=color;ctx.globalAlpha=0.25;ctx.fill();ctx.globalAlpha=1;
    }
    trace();ctx.strokeStyle=color;ctx.lineWidth=1.4;ctx.lineJoin=ctx.lineCap="round";ctx.stroke();ctx.restore();
    dot(ctx,x+w-1,cy(series.at(-1)),1.5,color);
    return true;
  }
  function pageMarket(ctx,st,t) {
    const en=localeEn(st,t), mk=st.market||{}, settings=st.market_settings||{};
    const detail=settings.layout==="detail",chart=settings.chart||"line",list=(mk.symbols||[]).slice(0,detail?1:3);
    deskHeader(ctx,en?"Markets":"行情",mk.range||"1D",desk.blue);
    if(!list.length) {
      panel(ctx,12,41,216,151,15,desk.panel);
      deskLine(ctx,91,105,104,91,3,desk.blue);deskLine(ctx,104,91,115,100,3,desk.blue);
      deskLine(ctx,115,100,138,77,3,desk.blue);dot(ctx,138,77,3,desk.blue);
      deskLabel(ctx,t.labels?.market_empty||(en?"No market data":"暂无行情"),120,146,187,desk.ink,"center");return;
    }
    list.forEach((m,i)=>{
      const y=41+i*60,offline=st.device_online===false;
      panel(ctx,12,y,216,detail?173:55,detail?12:9,desk.panel);
      const priced=Number.isFinite(m.price)&&m.price>0;
      const price=priced?m.price.toFixed(m.price>=1?2:4):"--";
      const delta=priced&&Number.isFinite(m.pct)?(m.pct>=0?"+":"")+m.pct.toFixed(2)+"%":"--";
      const sessions=en?{REGULAR:"Open",PRE:detail?"Pre-market":"Pre",POST:detail?"After hours":"Post",
        OVERNIGHT:detail?"Overnight":"Night",CLOSED:"Closed","24H":"24H"}:
        {REGULAR:"开盘",PRE:"盘前",POST:"盘后",OVERNIGHT:"夜盘",CLOSED:"休市","24H":"24H"};
      const qualities=en?{realtime:detail?"Real-time":"Live",delayed:"Delayed",eod:detail?"End of day":"EOD"}:
        {realtime:"实时",delayed:"延迟",eod:"日终"};
      const quality=offline?(en?"Offline":"离线"):!priced?(en?"No quote":"暂无报价"):m.stale?(en?"Stale":"旧报价"):
        qualities[m.quality]||(en?"Unknown":"未知");
      const status=quality+" "+(sessions[m.state]||(en?(detail?"Unknown":"?"):"未知"));
      const statusColor=offline||m.stale?desk.amber:desk.muted;
      const deltaColor=offline||m.stale||delta==="--"?desk.muted:marketMove(m.pct,st);
      deskLabel(ctx,m.ticker||m.id||"--",22,detail?56:y+13,91);
      if(detail){
        const chartLabel=(en?{line:"Line",area:"Area",candles:"Candles"}:{line:"折线",area:"面积图",candles:"K线"})[chart];
        deskLabel(ctx,chartLabel,217,56,90,desk.blue,"right");
        deskLabel(ctx,price,22,81,104,priced?desk.ink:desk.muted);
        deskLabel(ctx,delta,217,81,84,deltaColor,"right");
        deskLabel(ctx,status,22,104,195,statusColor);
        if(!marketPlot(ctx,m,chart,22,119,196,82,true,st)) {
          const missing=chart==="candles"?(en?"No candle data":"暂无K线"):(en?"No chart data":"暂无图表");
          deskLabel(ctx,missing,120,159,195,desk.muted,"center");
        }
      } else {
        deskLabel(ctx,price,217,y+13,98,priced?desk.ink:desk.muted,"right");
        deskLabel(ctx,delta,217,y+36,66,deltaColor,"right");
        if(en) label(ctx,status,22,y+36,9,statusColor,"left",500,90);
        else deskLabel(ctx,status,22,y+36,90,statusColor);
        if(chart!=="candles"||i===0){
          if(!marketPlot(ctx,m,chart,114,y+29,32,15,false,st)&&i===0)
            deskLabel(ctx,"--",130,y+36,32,desk.muted,"center");
        }
      }
    });
  }

  function alarmOverlay(ctx, st, t) {
    if (!st.alarm) return;
    ctx.fillStyle = "#181C18";
    ctx.fillRect(0, 0, 240, 240);
    const cx = 120;
    const amber="#F7B580";
    dot(ctx,cx,65,34,"#313839");
    ctx.strokeStyle=amber; ctx.lineWidth=1;
    ctx.beginPath(); ctx.arc(cx,65,28,0,TAU); ctx.stroke();
    for(let i=0;i<12;i++) radial(ctx,cx,65,i*TAU/12,22,25,amber,1.3);
    deskLine(ctx,cx,50,cx,65,2.6,desk.ink);
    deskLine(ctx,cx,65,130,71,2.6,desk.ink);
    dot(ctx,cx,65,2,amber);
    label(ctx,t.labels?.alarm||"ALARM",cx,117,16,amber,"center");
    const value=st.alarm.time || "";
    if (/^[0-9:]{1,5}$/.test(value)) deskFigure(ctx,value,"tile",cx-figureWidth(value,"tile")/2,135,desk.ink);
    else label(ctx,value,cx,149,16,desk.ink,"center",500,200);
    if (st.alarm.label && (!st.device?.reminders || st.quiet?.hide_labels === false)) label(ctx,st.alarm.label,cx,182,16,desk.muted,"center",450,206);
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
    if (cur < 0 || order.length < 2) return;
    const ink = page === "clock" && st.face === "minimal" ? ["#396552","#9C9E63"] :
                page === "clock" && st.face === "pixel" ? ["#F7C273","#6B4D21"] : ["#94D2A5","#42494A"];
    let x = 120-Math.floor((8+(order.length-1)*9)/2);
    order.forEach((_,i)=>{
      const w=i===cur?8:3;
      if (i===cur) deskLine(ctx,x+1,231,x+w-2,231,3,ink[0]);
      else dot(ctx,x+1,231,1.5,ink[1]);
      x+=w+6;
    });
  }

  function alertSummary(ctx, alert) {
    const urgent = /^(severe|extreme)$/i.test(alert.severity);
    const ink=urgent?"#FF797B":"#F7CB84";
    ctx.fillStyle = urgent ? "#521C21" : "#393829";
    ctx.fillRect(0, 220, 240, 20);
    line(ctx,0,220.5,240,220.5,ink);
    ctx.fillStyle=ink; ctx.beginPath(); ctx.moveTo(9,234); ctx.lineTo(14,224); ctx.lineTo(19,234); ctx.fill();
    ctx.fillStyle="#362125"; ctx.fillRect(14,228,1,3); ctx.fillRect(14,232,1,1);
    const count=alert.count>1?"+"+(alert.count-1):"";
    ctx.font="500 16px 'Segoe UI',sans-serif";
    const available=205-(count?ctx.measureText(count).width+8:0);
    label(ctx,alert.event,26,230,16,"#FFF7E9","left",500,available);
    if (count) label(ctx,count,231,230,16,ink,"right",500);
  }

  function alertArt(ctx, event, elapsed) {
    const phase = ((Math.max(0, Number(elapsed) || 0) % 4800) / 4800) * TAU;
    const top = 87, bottom = 159;
    ctx.save(); ctx.beginPath(); ctx.rect(0, top, 240, bottom - top); ctx.clip();
    function rect(x,y,w,h,c) { ctx.fillStyle=c; ctx.fillRect(x,y,w,h); }
    function polygon(points,c) {
      ctx.fillStyle=c; ctx.beginPath(); points.forEach(([x,y],i)=>i?ctx.lineTo(x,y):ctx.moveTo(x,y)); ctx.closePath(); ctx.fill();
    }
    function dot(x,y,r,c) {ctx.fillStyle=c;ctx.beginPath();ctx.arc(x,y,r,0,TAU);ctx.fill();}
    function ridge(ys,c,base=159) {polygon([[0,base],...ys.map((y,i)=>[24*i,top+y]),[240,base]],c);}
    function pine(x,foot,h,c) {
      polygon([[x,foot-h],[x-h/4,foot-2],[x+h/4,foot-2]],c); rect(x,foot-3,1,4,c);
    }
    if (/flood|surge|inundation|high water/i.test(event)) {
      rect(0,87,240,41,"#38565e"); rect(0,102,240,26,"#49666a"); dot(173,105,11,"#e0bc89");
      for(let i=0;i<9;i++) {const x=7+i*18,y=91+i*11%12;line(ctx,x,y,x-3,y+5,"#638184",1);}
      ridge([27,25,28,23,25,18,21,13,18,15,19],"#617f7d",128);
      ridge([23,29,28,34,35,31,29,24,31,27,23],"#385e61",128);
      for(let i=0;i<6;i++) {pine(5+i*8,120+i%3,7+i%4,"#294f53");pine(199+i*8,122-i%3,6+i%4,"#294f53");}
      ridge([35,38,39,40,40,40,39,38,37,36,34],"#284c4e",128);
      rect(164,105,5,23,"#e7cf9d");rect(163,104,7,3,"#efaa88");for(let y=111;y<128;y+=5) rect(164,y,3,1,"#735f54");
      rect(0,128,240,8,"#618d8b");rect(0,136,240,10,"#497879");rect(0,146,240,13,"#346467");
      for(let i=0;i<15;i++) {
        const row=i%5,x=(i*61+13)%235-5+Math.round(4*Math.sin(phase+i*1.7)),y=130+row*5+i%2,len=6+i*7%21;
        const c=i%5===0?"#b0c5ac":row<2?"#91b5aa":"#709b95";
        rect(x,y,len,1,c);if(len>15) rect(x+len-2,y-1,5,1,c);
      }
      for(let i=0;i<3;i++) {
        const x=14+i*63+5*Math.sin(phase+i), y=135+i*5;
        let oldY=y;
        for(let k=1;k<=8;k++) {
          const nextY=y+1.6*(Math.sin(k*.64-phase)-Math.sin(-phase))-k*.25;
          line(ctx,x+(k-1)*5,oldY,x+k*5,nextY,i===1?"#aac5b2":"#81aaa0",1);
          oldY=nextY;
        }
      }
      rect(161+Math.round(2*Math.sin(phase)),130,9,1,"#c1ba99");
      ridge([53,56,62,65,70,71,71,69,65,62,59],"#2a5052");
      ridge([58,62,66,70,71,71,71,71,69,66,63],"#1b393d");
      for(let i=0;i<6;i++) line(ctx,4+i*3,146+i%3,2+i*3,139+i*3%6,"#28494a",1);
    } else if (/wind|gust|hurricane|tornado|gale|tropical storm/i.test(event)) {
      rect(0,87,240,72,"#45495b");dot(198,119,12,"#ddb398");
      ridge([39,33,35,28,32,31,26,30,25,29,25],"#777583");
      ridge([49,48,45,46,49,51,46,42,44,42,39],"#515866");
      for(let i=0;i<4;i++) for(let k=0;k<9;k++){
        const x=7+i*12+k*9,y=100+9*i;
        line(ctx,x,y+3*Math.sin(phase+(x-10)*.041+i),x+9,y+3*Math.sin(phase+(x-1)*.041+i),i%2?"#b5b5b5":"#959aa7",1);
      }
      ridge([59,60,62,64,62,60,59,56,54,55,52],"#2e3c49");
      rect(145,101,1,45,"#d2c2ac");dot(145,100,2,"#e7d5ad");
      const sockY=i=>106+i*.7+i*.8*Math.sin(phase+i*.7);
      for(let i=0;i<5;i++){
        const x=146+i*7,a=7-i,b=a-1;
        polygon([[x,sockY(i)-a],[x+7,sockY(i+1)-b],[x+7,sockY(i+1)+b],[x,sockY(i)+a]],i%2?"#efd4b3":"#e99d83");
      }
    } else {
      rect(0,87,240,72,"#2e4854");
      ridge([41,38,31,35,28,32,33,29,35,30,32],"#526c72");
      ridge([52,50,47,48,45,43,48,45,43,45,40],"#40585f");
      for(let layer=0;layer<3;layer++){
        ctx.strokeStyle="rgba(222,196,155,"+((100+62*(1+Math.cos(phase-layer*1.6)))/255)+")";ctx.lineWidth=1;
        for(const side of [-1,1]){
          ctx.beginPath();const r=8+layer*8;
          for(let k=0;k<=10;k++){const a=-.92+.184*k,x=138+side*r*Math.cos(a),y=113+r*Math.sin(a);if(k)ctx.lineTo(x,y);else ctx.moveTo(x,y);}
          ctx.stroke();
        }
      }
      polygon([[138,113],[129,148],[147,148]],"#e1c9a7");polygon([[138,126],[134,146],[142,146]],"#40585f");
      line(ctx,133,137,143,143,"#e1c9a7",1);dot(138,113,2,"#f4cf95");
      ridge([64,66,63,61,59,60,58,56,54,57,52],"#273b44");
    }
    ctx.restore();
  }

  function alertCard(ctx, a) {
    ctx.fillStyle="#101e25";ctx.fillRect(0,0,240,240);
    const severity=String(a.severity||"").trim().toUpperCase();
    const accent=/^(SEVERE|EXTREME)$/.test(severity)?"#ff9779":"#eec47b";
    ctx.fillStyle=accent;ctx.beginPath();ctx.moveTo(20,11);ctx.lineTo(15,21);ctx.lineTo(25,21);ctx.closePath();ctx.fill();
    ctx.fillStyle="#101e25";ctx.fillRect(20,15,1,3);ctx.fillRect(20,19,1,1);
    label(ctx,a.preview?"NWS PREVIEW":"NWS ALERT",31,16,12,"#c6d6d1","left",550,104);
    if (/^(EXTREME|SEVERE|MODERATE|MINOR|UNKNOWN)$/.test(severity)) {
      ctx.font="550 12px 'Segoe UI',sans-serif";
      const w=Math.ceil(ctx.measureText(severity).width)+17,x=225-w;
      ctx.beginPath();ctx.roundRect(x,7,w,20,5);ctx.fillStyle=/^(SEVERE|EXTREME)$/.test(severity)?"#39322f":"#363832";ctx.fill();
      ctx.beginPath();ctx.arc(x+6,17,2,0,TAU);ctx.fillStyle=accent;ctx.fill();
      label(ctx,severity,x+12,17,12,accent,"left",550,w-12);
    }
    function rows(value, size, weight, limit, byCounty=false) {
      ctx.font=weight+" "+size+"px 'Segoe UI','Microsoft YaHei',sans-serif";
      let rest=String(value||"").replace(/[\x00-\x20\x7f]+/g," ").trim();
      // Onboard FontMain advances, including the firmware's six-pixel word space.
      // Browser system fonts can otherwise fit a whole extra county on the first line.
      const areaAdvance=[6,5,7,10,9,14,14,4,5,5,7,12,4,7,4,7,9,9,9,9,9,9,9,9,9,9,4,4,12,12,12,8,
        16,11,10,11,12,9,8,12,12,5,6,10,8,16,13,13,10,13,10,9,9,12,11,16,10,10,10,5,7,5,12,7,
        5,9,10,8,10,9,6,10,10,4,4,9,4,15,10,10,10,10,6,7,6,10,8,13,8,8,8,5,4,5,12];
      function measure(s) {
        const native=ctx.measureText(s).width;
        if(!byCounty || /[^\x20-\x7e]/.test(s)) return native;
        let pixels=0;
        for(let i=0;i<s.length;i++) pixels+=areaAdvance[s.charCodeAt(i)-32];
        return Math.max(pixels,native);
      }
      const parts=[];
      for(let row=0;row<2&&rest;row++){
        if(measure(rest)<=limit){parts.push(rest);break;}
        const letters=Array.from(rest),suffix=row?"..":"";
        let n=0,space=0;
        while(n<letters.length&&measure(letters.slice(0,n+1).join("")+suffix)<=limit){if(letters[n]===" ")space=n;n++;}
        const county=byCounty&&!row?letters.slice(0,n+1).lastIndexOf(";"):-1;
        if(county>0)n=county;
        else if(space&&!row)n=space;
        parts.push(letters.slice(0,n).join("").trim()+suffix);
        rest=letters.slice(n+(county>0?1:0)).join("").trim();
      }
      return parts;
    }
    const event=a.event||"Weather alert";
    let size=24,weight=600,title=rows(event,size,weight,210);
    if(title[1]?.endsWith("..") || /[^\x20-\x7e]/.test(event)){
      size=16;weight=500;title=rows(event,size,weight,210);
    }
    title.forEach((v,i)=>label(ctx,v,15,(title.length>1?44:58)+i*25,size,"#f3f1e6","left",weight,210));
    alertArt(ctx,a.event||"",a.elapsed_ms);
    const area=rows(a.area,16,450,192,true);
    if(area.length){
      const y=area.length>1?164:174;
      ctx.fillStyle="#95aca9";ctx.beginPath();ctx.arc(20,y+7,4,0,TAU);ctx.fill();
      ctx.beginPath();ctx.moveTo(16,y+8);ctx.lineTo(24,y+8);ctx.lineTo(20,y+14);ctx.fill();
      ctx.fillStyle="#101e25";ctx.beginPath();ctx.arc(20,y+7,1,0,TAU);ctx.fill();
      area.forEach((v,i)=>label(ctx,v,33,y+10+i*19,16,"#c6d6d1","left",450,192));
    }
    const iso=/^(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2})(?::\d{2}(?:\.\d+)?)?(Z|[+-]\d{2}:?\d{2})$/.exec(String(a.ends||"").trim());
    if(iso){
      const zone=iso[3]==="Z"?"UTC":iso[3].replace(/^([+-]\d\d)(\d\d)$/,"$1:$2");
      line(ctx,15,210.5,225,210.5,"#30464b",1);
      label(ctx,"UNTIL",15,226,10,"#95aca9","left",550,37);
      label(ctx,iso[1]+" "+iso[2]+" "+zone,225,225,13,"#f3f1e6","right",500,170);
    }
  }

  function draw(canvas, st = {}, t = {}) {
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    ctx.save();
    try {
      ctx.setTransform(canvas.width / 240, 0, 0, canvas.height / 240, 0, 0);
      const currentPage = st.pages?.current || "clock";
      const page = currentPage === "market" && st.market_clock_active === true ? "clock" : currentPage;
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
      const hookInk = st.agent?.slot === "Hook" &&
        {thinking:"#C2A6E9",confirm:desk.amber,done:desk.mint}[st.agent.state];
      if (hookInk && st.device_online !== false) {
        dot(ctx,232,7,6,C.bg);
        dot(ctx,232,7,4,hookInk);
      }
      if (st.alert?.event && Number(st.alert.count ?? 1) > 0) alertSummary(ctx, st.alert);
      else pageDots(ctx, st);
      alarmOverlay(ctx, st, t);
    } finally {
      ctx.restore();
    }
  }

  function englishConditions(text) {
    if (!global.UI.hasHan(text)) return text;
    if (/雷/.test(text)) return "Thunderstorms";
    if (/冰雹/.test(text)) return "Hail";
    if (/冻雨/.test(text)) return "Freezing rain";
    if (/雨夹雪/.test(text)) return "Rain and snow";
    if (/雪/.test(text)) return "Snow";
    if (/暴雨|大雨/.test(text)) return "Heavy rain";
    if (/阵雨/.test(text)) return "Rain showers";
    if (/小雨|毛毛雨/.test(text)) return "Light rain";
    if (/雨/.test(text)) return "Rain";
    if (/雾/.test(text)) return "Fog";
    if (/霾/.test(text)) return "Haze";
    if (/沙|尘/.test(text)) return "Dust";
    if (/多云|间晴/.test(text)) return "Partly cloudy";
    if (/阴/.test(text)) return "Overcast";
    if (/晴/.test(text)) return "Clear";
    if (/风/.test(text)) return "Windy";
    return "";
  }

  function drawWeb(canvas, st, labels) {
    const ui = global.UI;
    const location = st.location || {};
    const weather = st.weather;
    const reminder = st.next_reminder;
    draw(canvas, {
      ...st,
      locale: "en-US",
      location: { ...location, city: ui.locationName(location) },
      weather: weather && { ...weather, city: ui.locationName(location, weather.city),
        text: englishConditions(weather.text) },
      timers: st.timers?.map(timer => ({ ...timer, label: ui.timerLabel(timer.label) })),
      next_reminder: reminder?.kind === "timer" ? { ...reminder, label: ui.timerLabel(reminder.label) } : reminder,
    }, { ...labels, locale: "en-US" });
  }

  global.Preview = { draw, drawWeb, displayOrder, PAGES, CLOCK_FACES, C, STATE_COLOR };
})(window);
