#pragma once
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "font/clock_numerals.h"

namespace clock_faces {

enum class Face { Flip, Analog, Rings, Minimal, Modular, Amber };
enum class Align { Left, Center, Right };
using Color = uint32_t; // source sRGB; the device canvas converts to RGB565
using clock_numerals::FaceFont;
constexpr float pi = 3.14159265f;

struct Data {
  int hour24, minute, second, month, day;
  bool valid, twelve, timer;
  const char *date, *city, *weatherLabel, *weatherValue, *unit, *utilityLabel, *utilityValue;
};

template<class Canvas>
class Painter {
  Canvas &c;
  const Data &v;
  char time[6]{}, ampm[3]{};

  int width(const char *str, const FaceFont &font) const {
    int result = 0;
    for (const char *p = str; *p; ++p) {
      result += (*p == ':' ? (font.w + 2) / 4 + ((font.w < 22) ? 1 : 0) : font.w) + 4;
    }
    return result ? result-4 : 0;
  }

  void number(const char *str, const FaceFont &font, int cx, int top, Color ink) {
    int x = cx - width(str,font) / 2;
    for (const char *p = str; *p; ++p) {
      if (*p == ':') {
        int w = (font.w + 2) / 4 + ((font.w < 22) ? 1 : 0);
        float radius = fmaxf(1.35f, font.h*.045f);
        c.dot(x+w*.5f,top+font.h*.36f,radius,ink);
        c.dot(x+w*.5f,top+font.h*.67f,radius,ink);
        x += w;
      } else {
        if (*p >= '0' && *p <= '9') c.digit(x,top,font,*p-'0',ink);
        else if (*p == '-') c.line(x+font.w*.24f,top+font.h*.52f,
                                   x+font.w*.76f,top+font.h*.52f,fmaxf(2,font.h*.07f),ink);
        x += font.w;
      }
      x += 4;
    }
  }

  void flip() {
    constexpr Color bg=0x111315, upper=0x2a2d30, lower=0x222528, ink=0xf4efe5;
    c.fill(bg);
    c.text(v.city,13,26,156,Align::Left,0xa4acaa,bg);
    c.text(ampm,226,26,44,Align::Right,0xa4acaa,bg);
    for (int i=0;i<2;++i) {
      int x=i?124:10;
      c.round(x,48,106,112,11,lower);
      c.round(x,48,106,68,11,upper);
      c.rect(x,95,106,9,upper);
      c.rect(x,104,106,12,lower);
      char pair[3]={time[i*3],time[i*3+1],0};
      number(pair,clock_numerals::flip,x+53,66,ink);
      c.rect(x,104,106,2,bg);
      c.rect(x+3,106,100,1,0x373a3c);
      c.round(x,100,3,9,1,0x141619);
      c.round(x+103,100,3,9,1,0x141619);
    }
    c.text(v.date,120,188,208,Align::Center,0xbfc2bd,bg);
  }

  void hand(float turns,float from,float to,float weight,Color color) {
    float a=turns*2*pi, sx=sinf(a), sy=-cosf(a);
    c.line(120+from*sx,110+from*sy,120+to*sx,110+to*sy,weight,color);
  }

  void analog() {
    constexpr Color bg=0x131b1b, ink=0xf1eadb, orange=0xf18b59;
    c.fill(bg);
    c.arc(120,110,101,1,360,0x33403c,bg);
    for (int i=0;i<60;++i) {
      bool major=i%5==0;
      hand(i/60.f,major?85:92,97,major?3:1.4f,major?0xd2cebb:0x65726c);
    }
    number("12",clock_numerals::analog,120,32,ink);
    number("9",clock_numerals::analog,51,101,ink);
    number("6",clock_numerals::analog,120,171,ink);
    c.round(172,100,28,20,4,0x303b34);
    char day[4]="--";
    if (v.valid) snprintf(day,sizeof day,"%02d",v.day);
    c.text(day,186,110,27,Align::Center,ink,0x303b34);
    c.text(ampm,120,148,46,Align::Center,0x98a397,bg);
    if (!v.valid) return;
    float min=(v.minute+v.second/60.f)/60.f;
    hand(((v.hour24%12)+min)/12.f,-6,50,7,ink);
    hand(min,-9,77,4,ink);
    hand(v.second/60.f,-17,86,1.8f,orange);
    c.dot(120,110,4.5f,orange);
    c.dot(120,110,1.7f,bg);
  }

  void rings() {
    constexpr Color bg=0x0d171a, track=0x263338;
    const Color ink[]={0x54cfab,0x91cfe4,0xf3a46d};
    const float minute=(v.minute+v.second/60.f)/60.f;
    const float progress[]={((v.hour24%12)+minute)/12.f,minute,v.second/60.f};
    c.fill(bg);
    for (int i=0;i<3;++i) {
      int r=96-i*16;
      c.arc(120,110,r,9,360,track,bg);
      if (v.valid) {
        int sweep=(int)lroundf(progress[i]*360);
        if (sweep>0) c.arc(120,110,r,9,sweep,ink[i],bg);
        else c.dot(120,110-r,4,ink[i]);
      }
    }
    c.text(ampm,120,70,42,Align::Center,0x9caca9,bg);
    number(time,clock_numerals::rings,120,86,0xe4eeea);
    char date[8]="--/--";
    if (v.valid) snprintf(date,sizeof date,"%02d/%02d",v.month,v.day);
    c.text(date,120,140,86,Align::Center,0x9caca9,bg);
  }

  void minimal() {
    constexpr Color bg=0xeee9de, ink=0x282c2a;
    c.fill(bg);
    c.text(ampm,120,45,52,Align::Center,0x697167,bg);
    number(time,clock_numerals::minimal,120,69,ink);
    c.text(v.date,120,171,208,Align::Center,0x586156,bg);
    for (int i=0;i<30;++i) {
      float x=32+i*(176.f/29); bool live=v.valid && i==v.second/2;
      c.line(x,198,x,198+(live?6:3),live?2:1.2f,live?ink:0xbdbdb0);
    }
  }

  void modular() {
    constexpr Color bg=0x141b1c, tileA=0x243034, tileB=0x25332d;
    constexpr Color cool=0xa5c9d1, mint=0xa9c6a6;
    c.fill(bg);
    c.text(v.date,14,27,176,Align::Left,0xb2beb7,bg);
    c.text(ampm,225,27,44,Align::Right,0xb2beb7,bg);
    number(time,clock_numerals::modular,120,48,0xf3f0e9);
    c.round(12,133,104,78,10,tileA);
    c.round(124,133,104,78,10,tileB);
    c.arc(27,151,3,1,360,cool,tileA);
    for (int i=0;i<8;++i) {
      float a=i*pi/4, sx=sinf(a), sy=cosf(a);
      c.line(27+5*sx,151+5*sy,27+6.2f*sx,151+6.2f*sy,1,cool);
    }
    if (v.timer) {
      c.arc(140,151,5,1,360,mint,tileB);
      c.line(140,147.5f,140,151,1.4f,mint); c.line(140,151,142.5f,152.5f,1.4f,mint);
    } else {
      c.line(135,151,138.4f,154.4f,1.8f,mint); c.line(138.4f,154.4f,145,147.5f,1.8f,mint);
    }
    c.text(v.weatherLabel,39,152,72,Align::Left,cool,tileA);
    bool capped=strchr(v.utilityLabel,'+')!=nullptr;
    c.text(v.utilityLabel,capped?147:153,152,capped?79:69,Align::Left,mint,tileB);
    int tw=width(v.weatherValue,clock_numerals::metric);
    int cx=64-(v.unit[0]?8:0);
    number(v.weatherValue,clock_numerals::metric,cx,171,0xe7f2f1);
    if (v.unit[0]) c.text(v.unit,cx+tw/2+2,180,25,Align::Left,cool,tileA);
    const auto &utilityFont=width(v.utilityValue,clock_numerals::metric)>96
                             ? clock_numerals::analog : clock_numerals::metric;
    number(v.utilityValue,utilityFont,176,184-utilityFont.h/2,0xe3ebdb);
  }

  void perimeter(int i,float &x,float &y) {
    // Equal arc-length positions along a 20px-radius rounded rectangle.
    constexpr float h=172, vlen=149, r=20, q=r*pi/2;
    float d=fmodf(i*(2*h+2*vlen+4*q)/60+h/2,2*h+2*vlen+4*q);
    const float cx[]={206,206,34,34}, cy[]={36,185,185,36};
    for (int edge=0;edge<4;++edge) {
      float length=edge%2?vlen:h;
      if (d<=length) {
        if (edge==0) {x=34+d;y=16;} else if (edge==1) {x=226;y=36+d;}
        else if (edge==2) {x=206-d;y=205;} else {x=14;y=185-d;}
        return;
      }
      d-=length;
      if (d<=q) {
        float a=(edge-1)*pi/2+d/r;
        x=cx[edge]+r*cosf(a); y=cy[edge]+r*sinf(a); return;
      }
      d-=q;
    }
    x=34; y=16;
  }

  void amber() {
    constexpr Color bg=0x201811, ink=0xffc275;
    c.fill(bg);
    for (int i=0;i<60;++i) {
      float x,y; perimeter(i,x,y);
      bool live=v.valid && i==v.second;
      c.dot(x,y,live?3.4f:(i%5==0?2.1f:1.45f),
            live?ink:(v.valid && i<v.second?0x9d6939:0x513a28));
    }
    c.text(ampm,120,49,42,Align::Center,0xb89b78,bg);
    number(time,clock_numerals::pixel,120,68,ink);
    c.text(v.date,120,165,188,Align::Center,0xb89b78,bg);
  }

public:
  Painter(Canvas &target,const Data &data): c(target),v(data) {
    if (v.valid) {
      int hh=v.twelve ? (v.hour24+11)%12+1 : v.hour24;
      snprintf(time,sizeof time,"%02d:%02d",hh,v.minute);
      if (v.twelve) strcpy(ampm,v.hour24<12?"AM":"PM");
    } else strcpy(time,"--:--");
  }

  void draw(Face id) {
    switch (id) {
      case Face::Flip: flip(); break;
      case Face::Analog: analog(); break;
      case Face::Rings: rings(); break;
      case Face::Minimal: minimal(); break;
      case Face::Modular: modular(); break;
      case Face::Amber: amber(); break;
    }
  }
};
}  // namespace clock_faces
