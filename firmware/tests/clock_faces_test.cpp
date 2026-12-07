// c++ -std=c++17 firmware/tests/clock_faces_test.cpp -o clock_faces_test
// Pass --preview to emit the actual face paint operations for the local renderer.
#include "../tfx1/clock_faces.h"
#include <cassert>
#include <cmath>
#include <iomanip>
#include <iostream>
#include <string>
#include <vector>

using namespace clock_faces;

struct Probe {
  bool emit=false;
  std::string digits, textRuns;
  unsigned calls=0;
  template<typename... Args> void record(const char *op, const Args&... args) {
    ++calls;
    if (!emit) return;
    std::cout << op;
    ((std::cout << ' ' << args), ...);
    std::cout << '\n';
  }
  void point(float x,float y) { assert(x>=0 && x<240 && y>=0 && y<222); }
  void fill(Color col) { record("fill",col); }
  void rect(int x,int y,int w,int h,Color col) {
    point(x,y); point(x+w-1,y+h-1); record("rect",x,y,w,h,col);
  }
  void round(int x,int y,int w,int h,int r,Color col) {
    point(x,y); point(x+w-1,y+h-1); record("round",x,y,w,h,r,col);
  }
  void dot(float x,float y,float r,Color col) {
    point(x-r,y-r); point(x+r,y+r); record("dot",x,y,r,col);
  }
  void line(float x,float y,float ex,float ey,float w,Color col) {
    point(x,y); point(ex,ey); record("line",x,y,ex,ey,w,col);
  }
  void arc(int x,int y,int r,int w,int sweep,Color col,Color bg) {
    point(x-r-w/2,y-r-w/2);point(x+r+w/2,y+r+w/2);
    assert(sweep>0 && sweep<=360); record("arc",x,y,r,w,sweep,col,bg);
  }
  void text(const char *s,int x,int y,int maxWidth,Align a,Color col,Color bg) {
    point(x,y); textRuns+=s; textRuns+='|';
    record("text",x,y,maxWidth,(int)a,col,bg,std::quoted(s));
  }
  void digit(int x,int y,const FaceFont &f,int n,Color col) {
    point(x,y); point(x+f.w-1,y+f.h-1); digits+=char('0'+n);
    record("digit",x,y,(int)f.w,(int)f.h,n,col);
  }
};

void checkMasks(const FaceFont &font) {
  for(int n=0;n<10;++n) {
    const uint8_t *run=font.runs+font.offsets[n];
    const uint8_t *end=font.runs+font.offsets[n+1];
    bool smooth=false, solid=false;
    for(int row=0;row<font.h;++row) {
      int x=0;
      while(x<font.w) {
        assert(run<end);
        int token=*run++, alpha=token&15;
        x+=(token>>4)+1; smooth|=alpha>0 && alpha<15; solid|=alpha==15;
      }
      assert(x==font.w);
    }
    assert(run==end && smooth && solid);
  }
}

int main(int argc,char **argv) {
  using namespace clock_numerals;
  for(const auto *f : {&flip,&analog,&rings,&minimal,&modular,&pixel,&metric}) checkMasks(*f);
  Data d{10,8,37,12,7,true,false,true,"Mon, Dec 7","Oslo","Oslo","-3","°C","Timer","12:48"};
  const char *names[]={"flip","analog","rings","minimal","modular","pixel"};
  bool preview=argc==2 && std::string(argv[1])=="--preview";
  for(int i=0;i<6;++i) {
    Probe p; p.emit=preview;
    if(preview) std::cout<<"face "<<names[i]<<"\n";
    Painter<Probe>(p,d).draw((Face)i);
    assert(p.calls>=5);
  }
  for(int hour=0;hour<24;++hour) for(bool twelve:{true,false}) {
    d.hour24=hour;d.twelve=twelve;
    Probe p; Painter<Probe>(p,d).draw(Face::Minimal);
    char time[6];
    snprintf(time,sizeof time,"%02d08",twelve ? ((hour+11)%12+1):hour);
    assert(p.digits==time);
    assert(p.textRuns.find(hour<12?"AM":"PM")!=std::string::npos || !twelve);
  }
  d.valid=false;d.weatherValue="--";d.unit="";d.utilityValue="--";
  for(int i=0;i<6;++i) {
    Probe p; Painter<Probe>(p,d).draw((Face)i);
    if(i!=1) assert(p.digits.empty());
    assert(p.textRuns.find("AM")==std::string::npos && p.textRuns.find("PM")==std::string::npos);
  }
}
