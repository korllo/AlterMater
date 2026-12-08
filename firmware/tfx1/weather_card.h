#pragma once
#include "font/alert_title.h"

// Included after the TFT sprite and smooth-font helpers in ui.h.
namespace weather_card {
constexpr uint16_t ink(uint32_t rgb) {
  return ((rgb >> 8) & 0xf800) | ((rgb >> 5) & 0x07e0) | ((rgb >> 3) & 0x1f);
}
constexpr uint16_t bg = ink(0x101e25), paper = ink(0xf3f1e6), pale = ink(0xc6d6d1);
constexpr uint16_t quiet = ink(0x95aca9), rule = ink(0x30464b);
constexpr int left = 15, right = 225, sceneTop = 87, riverTop = 128, sceneEnd = 159;
constexpr uint32_t loopMs = 4800;
enum class Art { Flood, Wind, Signal };

struct Layout {
  String event[2], area[2], severity, until;
  bool large = true, preview = false;
  uint16_t accent = 0;
  Art art = Art::Signal;
};

inline String clean(const char *input) {
  String value = sanitize(String(input)), out;
  value.replace("’","'"); value.replace("‘","'"); value.replace("“","\""); value.replace("”","\"");
  value.replace("–","-"); value.replace("‑","-"); value.replace(" "," ");
  out.reserve(value.length());
  for (unsigned i=0; i<value.length();) {
    unsigned start=i;
    uint8_t c=value[i++];
    if (c<0x80) {
      if (c<=32 || c==127) { if (out.length() && !out.endsWith(" ")) out+=' '; }
      else out+=char(c);
      continue;
    }
    unsigned extra=c>=0xc2 && c<=0xdf ? 1 : c>=0xe0 && c<=0xef ? 2 : c>=0xf0 && c<=0xf4 ? 3 : 0;
    uint32_t code=c & (0x7fU >> (extra+1));
    unsigned count=0;
    while (count<extra && i<value.length() && (uint8_t(value[i])&0xc0)==0x80) {
      code=(code<<6)|(uint8_t(value[i++])&63); ++count;
    }
    uint16_t index;
    if (extra && count==extra && code>=(extra==1?0x80U:extra==2?0x800U:0x10000U) &&
        code<=0xffff && !(code>=0xd800 && code<=0xdfff) && spr.getUnicodeIndex(code,&index))
      out+=value.substring(start,i);
    else out+='?';
  }
  out.trim(); return out;
}

inline int width(const String &s, bool large) {
  if (!large) return spacedWidth(s);
  int pixels=0;
  for (unsigned i=0;i<s.length();++i) {
    uint8_t c=s[i];
    if (c>=32 && c<=126) pixels+=alert_title::glyphs[c-32].advance;
  }
  return pixels;
}

inline void wrap(String text, int limit, bool large, String (&rows)[2], bool byCounty=false) {
  rows[0]=""; rows[1]="";
  for (unsigned row=0;row<2;++row) {
    if (width(text,large)<=limit) {rows[row]=text;break;}
    unsigned end=0, space=0, boundary=0;
    const String suffix=row?"..":"";
    while (end<text.length()) {
      unsigned next=end+1;
      while (next<text.length() && (uint8_t(text[next])&0xc0)==0x80) ++next;
      if (byCounty && !row && text[end]==';') boundary=end;
      if (width(text.substring(0,next)+suffix,large)>limit) break;
      if (text[end]==' ') space=end;
      end=next;
    }
    if (boundary) end=boundary;
    else if (space && !row) end=space;
    rows[row]=text.substring(0,end); rows[row].trim(); rows[row]+=suffix;
    text.remove(0,end+(boundary?1:0)); text.trim();
  }
}

inline bool digits(const String &s, int offset, int count) {
  for (int i=0;i<count;++i) if (s[offset+i]<'0' || s[offset+i]>'9') return false;
  return true;
}

inline String expiration(const char *input) {
  String s(input); s.trim();
  if (s.length()<17 || s[4]!='-' || s[7]!='-' || (s[10]!='T' && s[10]!=' ') || s[13]!=':' ||
      !digits(s,0,4) || !digits(s,5,2) || !digits(s,8,2) || !digits(s,11,2) || !digits(s,14,2)) return "";
  String zone;
  if (s.endsWith("Z")) zone="UTC";
  else {
    int at=s.indexOf('+',16); if (at<0) at=s.indexOf('-',16);
    if (at<16) return "";
    zone=s.substring(at);
    if (zone.length()==5 && digits(zone,1,4)) zone=zone.substring(0,3)+":"+zone.substring(3);
    if (zone.length()!=6 || zone[3]!=':' || !digits(zone,1,2) || !digits(zone,4,2)) return "";
  }
  return s.substring(0,10)+" "+s.substring(11,16)+" "+zone;
}

inline Layout prepare(const weather_playback::Card &c) {
  Layout l;
  String event=clean(c.event); if (!event.length()) event="Weather alert";
  for (unsigned i=0;i<event.length();++i) if (uint8_t(event[i])>126) l.large=false;
  wrap(event,right-left,l.large,l.event);
  // Keep "Watch" and "Warning" legible when a long event name will not fit
  // in two lines of headline type. Measurements use the actual onboard font.
  if (l.large && l.event[1].endsWith("..")) {
    l.large=false;
    wrap(event,right-left,false,l.event);
  }
  wrap(clean(c.area),right-33,false,l.area,true);
  l.severity=clean(c.severity); l.severity.toUpperCase();
  if (l.severity!="EXTREME" && l.severity!="SEVERE" && l.severity!="MODERATE" &&
      l.severity!="MINOR" && l.severity!="UNKNOWN") l.severity="";
  l.preview=c.preview;
  l.accent=l.severity=="EXTREME" || l.severity=="SEVERE" ? ink(0xff9779) : ink(0xeec47b);
  event.toLowerCase();
  if (event.indexOf("flood")>=0 || event.indexOf("surge")>=0 || event.indexOf("inundation")>=0 || event.indexOf("high water")>=0) l.art=Art::Flood;
  else if (event.indexOf("wind")>=0 || event.indexOf("gust")>=0 || event.indexOf("hurricane")>=0 ||
           event.indexOf("tornado")>=0 || event.indexOf("gale")>=0 || event.indexOf("tropical storm")>=0) l.art=Art::Wind;
  l.until=expiration(c.ends);
  return l;
}

inline void caption(const String &s, int x, int y, uint16_t fg, uint16_t back) {
  for (unsigned i=0;i<s.length() && x+5<=right;++i,x+=6) spr.drawChar(x,y,uint8_t(s[i]),fg,back,1);
}

inline int smallWidth(const String &s) {
  int w=0;
  for (unsigned i=0;i<s.length();++i) w+=pgm_read_byte(fontdata[2].widthtbl+uint8_t(s[i])-32);
  return w;
}

inline void small(const String &s,int x,int y,uint16_t fg,uint16_t back) {
  spr.setTextColor(fg,back);
  for (unsigned i=0;i<s.length();++i) x+=spr.drawChar(uint8_t(s[i]),x,y,2);
}

inline void headline(const String &s, int x, int baseline) {
  uint16_t shades[16];
  for (int i=0;i<16;++i) shades[i]=spr.alphaBlend(17*i,paper,bg);
  shades[15]=paper;
  for (unsigned i=0;i<s.length();++i) {
    uint8_t c=s[i]; if (c<32 || c>126) continue;
    const auto &g=alert_title::glyphs[c-32];
    for (int row=0;row<g.h;++row) {
      const uint8_t *bytes=alert_title::coverage+g.offset+row*((g.w+1)/2);
      for (int col=0;col<g.w;++col) {
        uint8_t pair=bytes[col/2], alpha=(col&1)?pair&15:pair>>4;
        if (alpha) spr.drawPixel(x+g.dx+col,baseline+g.dy+row,shades[alpha]);
      }
    }
    x+=g.advance;
  }
}

// Piecewise-linear silhouettes are filled with rectangles and triangles. Each
// consecutive pair shares its last column, including the right edge of the TFT.
inline void ridge(const int8_t (&ys)[11], int base, uint16_t fill) {
  for (int i=0;i<10;++i) {
    int x=i*24, xx=min(x+24,239), a=ys[i]+sceneTop, b=ys[i+1]+sceneTop, low=max(a,b);
    spr.fillRect(x,low,xx-x+1,base-low+1,fill);
    if (a!=b) spr.fillTriangle(x,a,xx,b,a<b?x:xx,low,fill);
  }
}

inline void pine(int x,int foot,int h,uint16_t color) {
  spr.fillTriangle(x,foot-h,x-h/4,foot-2,x+h/4,foot-2,color);
  spr.drawFastVLine(x,foot-3,4,color);
}

inline void floodSky() {
  const int8_t far[]={27,25,28,23,25,18,21,13,18,15,19};
  const int8_t near[]={23,29,28,34,35,31,29,24,31,27,23};
  spr.fillRect(0,sceneTop,240,riverTop-sceneTop,ink(0x38565e));
  spr.fillRect(0,sceneTop+15,240,26,ink(0x49666a));
  spr.fillCircle(173,sceneTop+18,11,ink(0xe0bc89));
  for (int i=0;i<9;++i) {
    int x=7+i*18, y=sceneTop+4+(i*11)%12;
    spr.drawLine(x,y,x-3,y+5,ink(0x638184));
  }
  ridge(far,127,ink(0x617f7d));
  ridge(near,127,ink(0x385e61));
  for (int i=0;i<6;++i) pine(5+i*8,120+(i%3),7+i%4,ink(0x294f53));
  for (int i=0;i<6;++i) pine(199+i*8,122-(i%3),6+i%4,ink(0x294f53));
  const int8_t bank[]={35,38,39,40,40,40,39,38,37,36,34};
  ridge(bank,127,ink(0x284c4e));
  // A striped river gauge is a fixed vertical reference for the moving water.
  spr.fillRect(164,105,5,23,ink(0xe7cf9d));
  spr.fillRect(163,104,7,3,ink(0xefaa88));
  for (int y=111;y<128;y+=5) spr.drawFastHLine(164,y,3,ink(0x735f54));
}

inline void floodRiver(float phase) {
  spr.fillRect(0,128,240,8,ink(0x618d8b));
  spr.fillRect(0,136,240,10,ink(0x497879));
  spr.fillRect(0,146,240,13,ink(0x346467));
  for (int i=0;i<15;++i) {
    int row=i%5, x=(i*61+13)%235-5, y=130+row*5+(i%2);
    int drift=lroundf(4*sinf(phase+i*1.7f)), len=6+(i*7)%21;
    x+=drift;
    uint16_t c=i%5==0 ? ink(0xb0c5ac) : row<2 ? ink(0x91b5aa) : ink(0x709b95);
    spr.drawFastHLine(x,y,len,c);
    if (len>15) spr.drawFastHLine(x+len-2,y-1,5,c);
  }
  // Broken crests cross the river on a shallow diagonal. Their ends advance
  // and recede at different rates while the fixed banks stay in place.
  for (int i=0;i<3;++i) {
    int x=14+i*63+lroundf(5*sinf(phase+i)), y=135+i*5;
    int oldY=y;
    for (int k=1;k<=8;++k) {
      int nextY=y+lroundf(1.6f*(sinf(k*.64f-phase)-sinf(-phase))-k*.25f);
      spr.drawLine(x+(k-1)*5,oldY,x+k*5,nextY,i==1?ink(0xaac5b2):ink(0x81aaa0));
      oldY=nextY;
    }
  }
  spr.drawFastHLine(161+lroundf(2*sinf(phase)),130,9,ink(0xc1ba99));
  // Near banks cross the lower corners, leaving an open river down the middle.
  const int8_t shore[]={53,56,62,65,70,71,71,69,65,62,59};
  const int8_t front[]={58,62,66,70,71,71,71,71,69,66,63};
  ridge(shore,158,ink(0x2a5052)); ridge(front,158,ink(0x1b393d));
  for (int i=0;i<6;++i) {
    int x=4+i*3; spr.drawLine(x,146+i%3,x-2,139+(i*3)%6,ink(0x28494a));
  }
}

inline void wind(float phase) {
  spr.fillRect(0,sceneTop,240,72,ink(0x45495b));
  spr.fillCircle(198,119,12,ink(0xddb398));
  const int8_t far[]={39,33,35,28,32,31,26,30,25,29,25};
  const int8_t near[]={49,48,45,46,49,51,46,42,44,42,39};
  ridge(far,158,ink(0x777583)); ridge(near,158,ink(0x515866));
  for (int i=0;i<4;++i) {
    int x0=7+i*12, y=100+9*i;
    for (int k=0;k<9;++k) {
      int x=x0+k*9;
      int a=y+lroundf(3*sinf(phase+(x-10)*.041f+i));
      int b=y+lroundf(3*sinf(phase+(x-1)*.041f+i));
      spr.drawLine(x,a,x+9,b,i%2 ? ink(0xb5b5b5) : ink(0x959aa7));
    }
  }
  const int8_t floor[]={59,60,62,64,62,60,59,56,54,55,52};
  ridge(floor,158,ink(0x2e3c49));
  spr.drawFastVLine(145,101,45,ink(0xd2c2ac)); spr.fillCircle(145,100,2,ink(0xe7d5ad));
  for (int i=0;i<5;++i) {
    int x=146+i*7, ya=106+lroundf(i*.7f+i*.8f*sinf(phase+i*.7f));
    int j=i+1, yb=106+lroundf(j*.7f+j*.8f*sinf(phase+j*.7f));
    int a=7-i,b=a-1; uint16_t c=i%2 ? ink(0xefd4b3) : ink(0xe99d83);
    spr.fillTriangle(x,ya-a,x,ya+a,x+7,yb-b,c);
    spr.fillTriangle(x,ya+a,x+7,yb+b,x+7,yb-b,c);
  }
}

inline void signal(float phase) {
  spr.fillRect(0,sceneTop,240,72,ink(0x2e4854));
  const int8_t far[]={41,38,31,35,28,32,33,29,35,30,32};
  const int8_t near[]={52,50,47,48,45,43,48,45,43,45,40};
  ridge(far,158,ink(0x526c72)); ridge(near,158,ink(0x40585f));
  for (int layer=0;layer<3;++layer) {
    uint16_t c=spr.alphaBlend(100+lroundf(62*(1+cosf(phase-layer*1.6f))),ink(0xdec49b),ink(0x2e4854));
    int r=8+layer*8;
    for (int side=-1;side<=1;side+=2) {
      int px=0,py=0;
      for (int k=0;k<=10;++k) {
        float a=-.92f+.184f*k; int x=138+side*lroundf(r*cosf(a)),y=113+lroundf(r*sinf(a));
        if(k) spr.drawLine(px,py,x,y,c);
        px=x;py=y;
      }
    }
  }
  spr.fillTriangle(138,113,129,148,147,148,ink(0xe1c9a7));
  spr.fillTriangle(138,126,134,146,142,146,ink(0x40585f));
  spr.drawLine(133,137,143,143,ink(0xe1c9a7)); spr.fillCircle(138,113,2,ink(0xf4cf95));
  const int8_t front[]={64,66,63,61,59,60,58,56,54,57,52};
  ridge(front,158,ink(0x273b44));
}

inline void scene(Art type,uint32_t elapsed,bool whole) {
  float phase=(elapsed%loopMs)*(2*PI_F/loopMs);
  if (type==Art::Flood) { if (whole) floodSky(); floodRiver(phase); }
  else if (type==Art::Wind) wind(phase);
  else signal(phase);
}

inline void draw(const weather_playback::Card &card,uint32_t elapsed,bool newCard) {
  static Layout l;
  if (!newCard && app.renderPage=="weather_alert") {
    int y=l.art==Art::Flood?riverTop:sceneTop;
    scene(l.art,elapsed,false); spr.pushSprite(0,y,0,y,240,sceneEnd-y);
    return;
  }
  l=prepare(card);
  spr.fillSprite(bg); datum(TL_DATUM); spr.setTextSize(1);
  spr.fillTriangle(left+5,11,left,21,left+10,21,l.accent);
  spr.drawFastVLine(left+5,15,3,bg); spr.drawPixel(left+5,19,bg);
  small(l.preview?"NWS PREVIEW":"NWS ALERT",left+16,8,pale,bg);
  if (l.severity.length()) {
    int w=smallWidth(l.severity)+17, x=right-w;
    uint16_t tint=spr.alphaBlend(42,l.accent,bg);
    spr.fillRoundRect(x,7,w,20,5,tint); spr.fillCircle(x+6,17,2,l.accent);
    small(l.severity,x+12,9,l.accent,tint);
  }
  spr.setTextColor(paper,bg);
  int y=l.event[1].length()?31:45;
  for (int i=0;i<2;++i) {
    if (l.large) headline(l.event[i],left,y+i*25+21);
    else DT(l.event[i],left,y+i*24+2);
  }
  scene(l.art,elapsed,true);
  if (l.area[0].length()) {
    int ay=l.area[1].length()?164:174;
    spr.fillCircle(20,ay+7,4,quiet); spr.fillTriangle(16,ay+8,24,ay+8,20,ay+14,quiet);
    spr.fillCircle(20,ay+7,1,bg);
    spr.setTextColor(pale,bg);
    DT(l.area[0],33,ay); if (l.area[1].length()) DT(l.area[1],33,ay+19);
  }
  if (l.until.length()) {
    spr.drawFastHLine(left,210,right-left,rule);
    caption("UNTIL",left,222,quiet,bg);
    small(l.until,right-smallWidth(l.until),217,paper,bg);
  }
  spr.pushSprite(0,0);
}
} // namespace weather_card
