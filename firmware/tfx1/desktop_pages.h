#pragma once

// 240 px square. The status light occupies the upper-right corner; navigation
// and severe-weather banners use y >= 220 on every desktop page.
namespace desktop_pages {
using Color = uint32_t;
constexpr Color ink=0xf2ebdc, muted=0xabbab7, edge=0x3c5154, panel=0x19272c;
constexpr Color mint=0x75d8bc, amber=0xf2b77e, blue=0x92c9e6, rose=0xf29b90;
constexpr Color back=0x080c08; // Matches C_BG (RGB565 0x0861).

inline void label(const String &value,int x,int y,int w,uint8_t align,Color fg,Color bg=back) {
  datum(align);
  spr.setTextColor(ClockCanvas::rgb(fg),ClockCanvas::rgb(bg));
  DT(fitText(value,w),x,y);
}
inline void line(int x,int y,int ex,int ey,float width,Color color) {
  spr.drawWideLine(x,y,ex,ey,width,ClockCanvas::rgb(color));
}
inline void dot(int x,int y,float radius,Color color) {
  spr.drawSpot(x,y,radius,ClockCanvas::rgb(color));
}
inline void card(int x,int y,int width,int height,int radius,Color color) {
  spr.fillSmoothRoundRect(x,y,width,height,radius,ClockCanvas::rgb(color));
}
inline void rule(int x,int y,int w) { spr.drawFastHLine(x,y,w,ClockCanvas::rgb(edge)); }

// Draw the original anti-aliased numeral masks already used by the clock face.
inline int figureWidth(const char *s,const clock_numerals::FaceFont &font) {
  int width=0;
  for (;*s;++s) width+=((*s==':' || *s=='-') ? font.w/3 : font.w)+2;
  return max(width-2,0);
}
inline void figure(const char *s,const clock_numerals::FaceFont &font,int x,int y,Color color) {
  ClockCanvas canvas;
  for (;*s;++s) {
    int w=font.w;
    if (*s==':' || *s=='-') {
      w=font.w/3;
      if (*s=='-') line(x,y+font.h/2,x+w-1,y+font.h/2,max(2,font.h/15),color);
      else {
        dot(x+w/2,y+font.h/3,max(1,font.h/20),color);
        dot(x+w/2,y+font.h*2/3,max(1,font.h/20),color);
      }
    } else if (*s>='0' && *s<='9') canvas.digit(x,y,font,*s-'0',color);
    x+=w+2;
  }
}
inline const char *words(const char *en,const char *zh) { return app.localeEn ? en : zh; }
inline void header(const String &title,const String &right,Color accent) {
  card(13,14,4,15,2,accent);
  label(title,24,22,124,ML_DATUM,ink);
  label(right,226,22,79,MR_DATUM,muted);
}

inline Color stateInk(const String &state) {
  if (state=="done" || state=="writing") return mint;
  if (state=="error") return rose;
  if (state=="confirm" || state=="running") return amber;
  if (state=="thinking") return 0xc2a6e9;
  return state=="off" ? muted : blue;
}
inline void stateGlyph(const String &s,Color color) {
  const int x=119,y=77;
  dot(x,y,34,edge);
  dot(x,y,32,panel);
  if (s=="done") {
    line(x-12,y,x-4,y+8,4,color); line(x-4,y+8,x+14,y-10,4,color);
  } else if (s=="error") {
    line(x-9,y-9,x+9,y+9,4,color); line(x+9,y-9,x-9,y+9,4,color);
  } else if (s=="confirm") {
    line(x,y-12,x,y+2,4,color); dot(x,y+11,2,color);
  } else if (s=="thinking") {
    for(int i=-1;i<=1;++i) dot(x+i*10,y,3,color);
  } else if (s=="writing") {
    line(x-11,y+10,x+7,y-9,5,color); line(x-12,y+13,x+12,y+13,2,color);
  } else if (s=="running") {
    line(x-14,y+4,x-8,y+4,3,color); line(x-8,y+4,x-4,y-9,3,color);
    line(x-4,y-9,x+2,y+11,3,color); line(x+2,y+11,x+7,y-2,3,color); line(x+7,y-2,x+15,y-2,3,color);
  } else if (s=="off") {
    line(x-11,y,x+11,y,3,color);
  } else {
    // Standby crescent.
    dot(x,y,13,color); dot(x+5,y-5,12,panel);
  }
}
inline void pageAgent() {
  Color col=stateInk(app.agent);
  header(words("Assistant","助手"),app.deviceName,col);
  card(12,40,216,110,15,panel);
  stateGlyph(app.agent,col);
  const char *hookLabel = app.agent=="thinking" ? words("Working","处理中") :
    app.agent=="confirm" ? words("Needs you","等你操作") : words("Turn complete","本轮完成");
  label(app.agentHook ? hookLabel : LS(app.agent.c_str(),app.agent.c_str()),120,128,190,MC_DATUM,col,panel);
  label(app.title.length() ? app.title : LL("waiting_task",words("Waiting for task","等待任务")),
        16,174,208,ML_DATUM,ink);
  label(app.detail,16,202,208,ML_DATUM,muted);
}

inline const char *reminderName(reminders::Kind k) {
  if (app.localeEn) return local_reminders::name(k);
  return k==reminders::Kind::Focus ? "专注" : k==reminders::Kind::Timer ? "倒计时" : "闹钟";
}
inline void nextReminder() {
  const int64_t utc=time(nullptr);
  auto event=local_reminders::upcoming();
  card(12,169,216,47,10,panel);
  bool ready=reminders::clockReady(utc);
  if (!ready || event.kind==reminders::Kind::None) {
    label(words("Up next","下一项"),22,181,80,ML_DATUM,mint,panel);
    if (!local_reminders::allowed()) label(words("Quiet","免打扰"),217,181,74,MR_DATUM,amber,panel);
    label(!ready ? words("Waiting for clock","等待校时") : words("No reminders","暂无提醒"),
          22,202,195,ML_DATUM,ink,panel);
    return;
  }
  int minute=((event.due+app.tzOffset)%86400)/60;
  char stamp[12]; snprintf(stamp,sizeof stamp,"%02d:%02d",minute/60,minute%60);
  const char *title=(!local_reminders::schedule.quiet.hideLabels && event.label && *event.label)
                        ? event.label : reminderName(event.kind);
  long mins=(event.due-utc+59)/60;
  char left[30];
  if (mins>=1440) snprintf(left,sizeof left,words("in %ldd %ldh","%ld天%ld小时后"),mins/1440,(mins/60)%24);
  else if (mins>=60) snprintf(left,sizeof left,words("in %ldh %ldm","%ld小时%ld分后"),mins/60,mins%60);
  else snprintf(left,sizeof left,words("in %ldm","%ld分钟后"),max(0L,mins));
  label(stamp,22,181,66,ML_DATUM,mint,panel);
  label(left,218,181,129,MR_DATUM,muted,panel);
  const bool quiet=!local_reminders::allowed();
  label(title,22,202,quiet?126:196,ML_DATUM,ink,panel);
  if (quiet) label(words("Quiet","免打扰"),218,202,65,MR_DATUM,amber,panel);
}
// Small tabular dates from the existing dial outlines. Average coverage per
// output pixel so that the 13 px high dates leave room between all six rows.
inline void calendarDay(int day,int cx,int cy,Color color,Color bg) {
  constexpr int w=9,h=13;
  const auto &font=clock_numerals::analog;
  int x=cx-(day<10 ? w : 2*w+2)/2;
  for(int place=day<10?1:10;place;place/=10) {
    const uint8_t *run=font.runs+font.offsets[day/place%10];
    uint8_t sum[h][w]{},samples[h][w]{};
    for(int yy=0;yy<font.h;++yy) {
      int row=yy*h/font.h;
      for(int xx=0;xx<font.w;) {
        unsigned byte=*run++,len=(byte>>4)+1,coverage=byte&15;
        for(unsigned i=0;i<len;++i,++xx) {
          int col=xx*w/font.w;
          sum[row][col]+=coverage; ++samples[row][col];
        }
      }
    }
    uint16_t fg=ClockCanvas::rgb(color),background=ClockCanvas::rgb(bg);
    for(int yy=0;yy<h;++yy) for(int xx=0;xx<w;++xx) if(sum[yy][xx]) {
      unsigned alpha=sum[yy][xx]*17/samples[yy][xx];
      spr.drawPixel(x+xx,cy-h/2+yy,spr.alphaBlend(alpha,fg,background));
    }
    x+=w+2;
  }
}
inline void pageCalendar() {
  if (!reminders::clockReady(time(nullptr))) {
    header(words("Calendar","日历"),"",mint);
    line(102,97,138,97,3,muted);
    nextReminder(); return;
  }
  struct tm lt; localTm(lt);
  int year=lt.tm_year+1900,month=lt.tm_mon+1,today=lt.tm_mday;
  if(!app.calRows || app.calYear!=year || app.calMonth!=month || app.calToday!=today)
    buildLocalCalendar(year,month,today);
  String title=app.localeEn ? String(MON_NAME(month))+" "+year : String(year)+"年"+month+"月";
  header(title,WD_FULL(wdMon(lt)),mint);
  for(int c=0;c<7;++c) {
    int x=27+c*31;
    label(WD_SHORT(c),x,47,29,MC_DATUM,c>=5 ? amber : muted);
  }
  rule(15,59,210);
  for(int r=0;r<app.calRows && r<6;++r) for(int c=0;c<7;++c) {
    int day=app.cal[r][c];
    if(!day) continue;
    int rowStep=app.calRows>=6 ? 17 : app.calRows==5 ? 21 : 25;
    int x=27+c*31,y=71+r*rowStep;
    if(day==today) card(x-13,y-8,26,17,7,mint);
    calendarDay(day,x,y,day==today ? back : c>=5 ? amber : ink,day==today ? mint : back);
  }
  nextReminder();
}

enum class Sky { Unknown, Clear, Cloud, Partial, Wet, Fog, Snow, Storm };
inline Sky skyType(String text) {
  text.toLowerCase();
  auto has=[&](const char *s){return text.indexOf(s)>=0;};
  if(has("雷") || has("storm") || has("thunder") || has("hail") || has("冰雹")) return Sky::Storm;
  if(has("雪") || has("snow")) return Sky::Snow;
  if(has("雨") || has("rain") || has("drizzle") || has("shower")) return Sky::Wet;
  if(has("雾") || has("霾") || has("fog") || has("haze") || has("mist")) return Sky::Fog;
  if(has("多云") || has("partly") || has("间晴") || has("mostly sunny")) return Sky::Partial;
  if(has("阴") || has("云") || has("cloud") || has("overcast")) return Sky::Cloud;
  if(has("晴") || has("clear") || has("sunny")) return Sky::Clear;
  return Sky::Unknown;
}
inline void weatherScene(Sky sky) {
  constexpr int x=177,y=76;
  if(sky==Sky::Unknown) { line(x-13,y+8,x+13,y+8,3,muted); return; }
  if(sky==Sky::Clear || sky==Sky::Partial) {
    int sx=sky==Sky::Clear?x:x+10,sy=sky==Sky::Clear?y:y-5;
    for(int i=0;i<8;++i) {
      float a=i*PI_F/4;
      line(sx+int(cosf(a)*18),sy+int(sinf(a)*18),sx+int(cosf(a)*23),sy+int(sinf(a)*23),2,amber);
    }
    dot(sx,sy,13,amber);
    if(sky==Sky::Clear) return;
  }
  if(sky==Sky::Fog) {
    for(int i=0;i<4;++i) line(x-21+(i%2)*7,y-8+i*8,x+16+(i%2)*7,y-8+i*8,3,muted);
    return;
  }
  Color cloud=sky==Sky::Storm ? 0xb8b1d1 : 0xc1d7dc;
  dot(x-15,y+6,10,cloud); dot(x-3,y,15,cloud);
  dot(x+12,y+4,10,cloud); card(x-22,y+7,46,10,5,cloud);
  if(sky==Sky::Wet || sky==Sky::Snow) {
    for(int i=0;i<3;++i) {
      int dx=x-13+i*12;
      if(sky==Sky::Wet) line(dx,y+23,dx-3,y+29,2,blue);
      else dot(dx,y+24+(i%2)*4,2,ink);
    }
  } else if(sky==Sky::Storm) {
    line(x+3,y+17,x-4,y+27,3,amber); line(x-4,y+27,x+3,y+26,2,amber);
    line(x+3,y+26,x-3,y+34,3,amber);
  }
}
inline String tempString(int v) {return v==INT_MIN ? String("-") : String(v)+"°";}
inline void pageWeather() {
  String aqi=app.aqi>=0 ? String("AQI ")+app.aqi : String("");
  header(app.city.length() ? app.city : words("Weather","天气"),aqi,blue);
  card(12,41,216,108,15,panel);
  weatherScene(skyType(app.wtext));
  if(app.temp==INT_MIN) line(26,80,56,80,4,muted);
  else {
    char value[14]; snprintf(value,sizeof value,"%d",app.temp);
    const auto &large=clock_numerals::modular;
    const auto &font=figureWidth(value,large)<=103 ? large : clock_numerals::rings;
    int w=figureWidth(value,font);
    if(w<=103) {
      figure(value,font,24,79-font.h/2,ink);
      label(app.wunit=="F" ? "°F" : "°C",27+w,67,31,ML_DATUM,muted,panel);
    } else label(String(value)+(app.wunit=="F"?"°F":"°C"),24,79,112,ML_DATUM,ink,panel);
  }
  label(app.wtext.length() ? app.wtext : words("No conditions","暂无实况"),24,131,190,ML_DATUM,ink,panel);
  const char *names[]={words("Low","最低"),words("High","最高"),words("Humidity","湿度")};
  String values[]={tempString(app.wlow),tempString(app.whigh),app.humidity<0?String("-"):String(app.humidity)+"%"};
  for(int i=0;i<3;++i) {
    int x=16+i*73;
    label(names[i],x,165,68,ML_DATUM,muted);
    label(values[i],x,186,68,ML_DATUM,i==2?blue:ink);
    if(i<2) spr.drawFastVLine(x+63,159,32,ClockCanvas::rgb(edge));
  }
  if(app.obsTime.length()) label(app.obsTime,225,207,210,MR_DATUM,muted);
}

inline void pageTodo() {
  String count=app.todoOpenCount<0 ? String("-") : String(app.todoOpenCount);
  String countText=app.localeEn ? count+" open" : String("待做 ")+count;
  header(words("Tasks","待办"),countText,mint);
  if(!app.todoCount) {
    card(12,42,216,151,15,panel);
    card(100,66,40,43,7,edge); card(102,68,36,39,6,panel);
    line(108,88,116,96,3,mint); line(116,96,131,80,3,mint);
    label(LL("no_todo",words("No tasks","暂无待办")),120,145,185,MC_DATUM,ink,panel);
    return;
  }
  for(int i=0;i<app.todoCount && i<4;++i) {
    int y=41+i*43;
    card(12,y,216,38,9,panel);
    card(22,y+10,19,19,5,app.todos[i].done ? mint : edge);
    if(app.todos[i].done) {
      line(26,y+19,30,y+23,2,back); line(30,y+23,37,y+15,2,back);
    } else card(24,y+12,15,15,3,panel);
    label(app.todos[i].text,51,y+19,167,ML_DATUM,app.todos[i].done?muted:ink,panel);
  }
}

inline void pageTimer() {
  using reminders::Phase;
  auto phase=local_reminders::focus.saved.phase;
  bool active=phase==Phase::Running || phase==Phase::Paused;
  bool focus=active || !app.timerTotal || (phase==Phase::Done && !app.timerRunning);
  bool running=focus ? phase==Phase::Running : app.timerRunning;
  bool waiting=focus ? local_reminders::focus.waiting : local_reminders::remoteWaiting;
  String title=focus ? words("25 min focus","25分钟专注") :
    (!local_reminders::schedule.quiet.hideLabels && app.timerLabel.length() ? app.timerLabel : String(words("Timer","倒计时")));
  header(title,local_reminders::allowed()?"":words("Quiet","免打扰"),amber);
  card(12,41,216,116,15,panel);
  int sec=focus?local_reminders::focus.left(millis()):currentTimer();
  const int total=focus ? 25*60 : app.timerTotal;
  char timeText[20]; snprintf(timeText,sizeof timeText,"%02d:%02d",sec/60,sec%60);
  if(waiting) label("--:--",120,93,184,MC_DATUM,muted,panel);
  else {
    const auto &large=clock_numerals::modular;
    const auto &font=figureWidth(timeText,large)<=190 ? large : clock_numerals::rings;
    int w=figureWidth(timeText,font);
    if(w<=190) figure(timeText,font,120-w/2,94-font.h/2,ink);
    else label(timeText,120,94,190,MC_DATUM,ink,panel);
  }
  card(25,141,190,4,2,edge);
  if(!waiting && total>0) {
    unsigned progress=(int64_t)constrain(total-sec,0,total)*190/total;
    if(progress>=4) card(25,141,progress,4,2,amber);
  }
  const char *status=waiting ? words("Waiting for clock","等待校时") :
    running ? words("Running","运行中") : (focus && phase==Phase::Done) ? words("Finished","已完成") :
    (active || (!focus && app.timerTotal)) ? words("Paused","已暂停") : words("Ready","就绪");
  label(status,120,177,205,MC_DATUM,running?amber:muted);
  const char *gesture=phase==Phase::Running ? words("Hold 1s, release to pause","按住1秒松开暂停") :
      phase==Phase::Paused ? words("Hold 1s, release to resume","按住1秒松开继续"):
      words("Hold 1s, release for focus","按住1秒松开启动专注");
  label(gesture,120,205,217,MC_DATUM,ink);
}

using MarketChart=AppState::MarketChart;

inline bool marketOffline() {return !app.online || app.marketFetchFailed;}
inline bool marketHasPrice(const MarketSym &m) {return isfinite(m.price) && m.price>0;}

inline const char *marketQuality(const MarketSym &m,bool compact) {
  if(marketOffline()) return words("Offline","离线");
  if(!marketHasPrice(m)) return words("No quote",compact ? "无报价" : "暂无报价");
  if(m.stale) return words("Stale","旧报价");
  if(m.quality=="realtime") return words(compact ? "Live" : "Real-time","实时");
  if(m.quality=="delayed") return words("Delayed","延迟");
  if(m.quality=="eod") return words(compact ? "EOD" : "End of day","日终");
  return words("Unknown","未知");
}

inline const char *marketSession(const MarketSym &m,bool compact) {
  if(m.state=="OVERNIGHT") return words(compact ? "Night" : "Overnight","夜盘");
  if(m.state=="PRE") return words(compact ? "Pre" : "Pre-market","盘前");
  if(m.state=="POST") return words(compact ? "Post" : "After hours","盘后");
  if(m.state=="REGULAR") return words("Open","开盘");
  if(m.state=="CLOSED") return words("Closed","休市");
  if(m.state=="24H") return "24H";
  return words(compact ? "?" : "Unknown","未知");
}

inline void marketStatus(const MarketSym &m,int y,bool compact) {
  String status=String(marketQuality(m,compact))+" "+marketSession(m,compact);
  Color color=marketOffline() || m.stale ? amber : muted;
  if(compact && app.localeEn) {
    for(unsigned i=0;i<status.length();++i)
      spr.drawChar(22+i*6,y-4,status[i],ClockCanvas::rgb(color),ClockCanvas::rgb(panel),1);
  } else label(status,22,y,compact ? 90 : 195,ML_DATUM,color,panel);
}

inline Color marketMove(float change) {
  return change==0 ? muted : ((change>0)==app.usColors ? mint : rose);
}

inline bool marketChartReady(const MarketSym &m,bool primary) {
  return app.marketChart==MarketChart::Candles ? primary && app.marketCandleCount>0 : m.n>=2;
}

inline void marketChart(const MarketSym &m,int x,int y,int w,int h,Color color) {
  bool candles=app.marketChart==MarketChart::Candles;
  int n=candles ? app.marketCandleCount : m.n;
  float lo=candles ? app.marketCandles[0].low : m.series[0];
  float hi=candles ? app.marketCandles[0].high : m.series[0];
  for(int i=1;i<n;++i) {
    lo=min(lo,candles ? app.marketCandles[i].low : m.series[i]);
    hi=max(hi,candles ? app.marketCandles[i].high : m.series[i]);
  }
  auto cy=[&](float v) {
    return hi==lo ? y+h/2 : y+h-1-int((double(v)-lo)/(double(hi)-lo)*(h-1));
  };
  if(candles) {
    int bodyWidth=max(1,min(11,w/n-2));
    for(int i=0;i<n;++i) {
      const MarketCandle &bar=app.marketCandles[i];
      int cx=x+(2*i+1)*w/(2*n);
      int top=cy(bar.high), bottom=cy(bar.low);
      int open=cy(bar.open), close=cy(bar.close);
      uint16_t c=ClockCanvas::rgb(m.stale || marketOffline() ? muted : marketMove(bar.close-bar.open));
      spr.drawFastVLine(cx,top,bottom-top+1,c);
      spr.fillRect(cx-bodyWidth/2,min(open,close),bodyWidth,max(1,abs(open-close)+1),c);
    }
    return;
  }
  if(app.marketChart==MarketChart::Area) {
    uint16_t fill=spr.alphaBlend(64,ClockCanvas::rgb(color),ClockCanvas::rgb(panel));
    for(int xx=0;xx<w;++xx) {
      int position=xx*(n-1), i=position/(w-1);
      int top=cy(m.series[i]);
      if(i+1<n) top+=(cy(m.series[i+1])-top)*(position%(w-1))/(w-1);
      spr.drawFastVLine(x+xx,top,y+h-top,fill);
    }
  }
  int px=x, py=cy(m.series[0]);
  for(int i=1;i<n;++i) {
    int nx=x+i*(w-1)/(n-1), ny=cy(m.series[i]);
    if(nx!=px || ny!=py) line(px,py,nx,ny,1.4f,color);
    px=nx; py=ny;
  }
  dot(px,py,1.5f,color);
}

inline void marketQuote(const MarketSym &m,int y,bool detail) {
  bool hasPrice=marketHasPrice(m);
  bool hasChange=hasPrice && isfinite(m.pct);
  char price[24]="--",change[24]="--";
  if(hasPrice) snprintf(price,sizeof price,m.price>=1 ? "%.2f" : "%.4f",m.price);
  if(hasChange) snprintf(change,sizeof change,"%+.2f%%",m.pct);
  Color color=hasChange && !m.stale && !marketOffline() ? marketMove(m.pct) : muted;
  label(price,detail ? 22 : 217,y,detail ? 104 : 98,detail ? ML_DATUM : MR_DATUM,
        hasPrice ? ink : muted,panel);
  label(change,217,detail ? y : y+23,detail ? 84 : 66,MR_DATUM,color,panel);
}

inline void marketDetail(const MarketSym &m) {
  card(12,41,216,173,12,panel);
  label(m.ticker.length()?m.ticker:m.id,22,56,98,ML_DATUM,ink,panel);
  label(app.marketChart==MarketChart::Candles ? words("Candles","K线") :
        app.marketChart==MarketChart::Area ? words("Area","面积图") : words("Line","折线"),
        217,56,90,MR_DATUM,blue,panel);
  marketQuote(m,81,true);
  marketStatus(m,104,false);
  constexpr int x=22,y=119,w=196,h=82;
  if(marketChartReady(m,true)) {
    for(int i=0;i<3;++i) rule(x,y+i*(h-1)/2,w);
    marketChart(m,x,y,w,h,m.stale || marketOffline() ? muted : blue);
  } else {
    label(app.marketChart==MarketChart::Candles ? words("No candle data","暂无K线") :
          words("No chart data","暂无图表"),120,159,195,MC_DATUM,muted,panel);
  }
}

inline void pageMarket() {
  header(words("Markets","行情"),app.marketRange,blue);
  if(!app.marketCount) {
    card(12,41,216,151,15,panel);
    line(91,105,104,91,3,blue);line(104,91,115,100,3,blue);
    line(115,100,138,77,3,blue);dot(138,77,3,blue);
    label(marketOffline() ? words("Quotes unavailable","行情不可用") :
          app.marketRev<0 ? words("Loading quotes","正在加载行情") :
          words("No market data","暂无行情"),120,146,187,MC_DATUM,ink,panel);
    return;
  }
  if(app.marketDetail) {marketDetail(app.market[0]); return;}
  for(int i=0;i<app.marketCount;++i) {
    const auto &m=app.market[i];
    int y=41+i*60;
    card(12,y,216,55,9,panel);
    label(m.ticker.length()?m.ticker:m.id,22,y+13,91,ML_DATUM,ink,panel);
    marketQuote(m,y+13,false);
    marketStatus(m,y+36,true);
    if(marketChartReady(m,i==0))
      marketChart(m,114,y+29,32,15,m.stale || marketOffline() ? muted : blue);
    else if(i==0)
      label("--",130,y+36,32,MC_DATUM,muted,panel);
  }
}
} // namespace desktop_pages
