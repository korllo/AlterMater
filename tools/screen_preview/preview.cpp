// Desktop frame export. No network, serial, radio or persistent device state.
#include <filesystem>
#include <fstream>
#include <stdexcept>
#include "ui.h"
#undef time
namespace fs=std::filesystem;

void writeFrame(const fs::path &file,TFT_eSprite &frame) {
  std::ofstream out(file,std::ios::binary);
  out << "P6\n240 240\n255\n";
  for(int y=0;y<240;++y) for(int x=0;x<240;++x) {
    uint16_t p=frame.readPixel(x,y);
    int r=p>>11,g=(p>>5)&63,b=p&31;
    const char pixel[]={char(r*255/31),char(g*255/63),char(b*255/31)};
    out.write(pixel,3);
  }
  if(!out) throw std::runtime_error("Cannot write RGB frame");
}

void setupFixtures() {
  app.online=true; app.localeEn=false; app.timeFormat="24h";
  app.city="上海"; app.temp=16; app.wtext="多云"; app.whigh=19; app.wlow=11;
  app.humidity=62; app.aqi=38; app.obsTime="09:55"; app.tzOffset=8*3600;
  app.title="核对发布清单"; app.detail="等待审核更新内容"; app.agent="confirm";
  app.todoCount=3; app.todoOpenCount=2;
  app.todos[0]={"整理设计稿",false}; app.todos[1]={"确认下一次评审",false}; app.todos[2]={"发送会议记录",true};
  app.marketCount=3; app.marketRange="1D";
  const float change[]={1.23f,-0.64f,0.83f},price[]={194.82f,417.26f,103.45f};
  const char *names[]={"AAPL","MSFT","NVDA"};
  for(int i=0;i<3;++i) {
    auto &m=app.market[i]; m.id=m.ticker=names[i]; m.state="REGULAR"; m.exch="Nasdaq";
    m.price=price[i]; m.pct=change[i]; m.prev=price[i]/(1+change[i]/100); m.n=64;
    for(int j=0;j<m.n;++j) {
      float t=float(j)/(m.n-1);
      m.series[j]=m.prev+(m.price-m.prev)*(t+sinf(3.14159265f*t)*(.15f*sinf(19*t+i)+.08f*sinf(47*t)));
    }
  }
  local_reminders::focus.saved.phase=reminders::Phase::Running;
  local_reminders::focus.saved.remaining=18*60+42; local_reminders::focus.began=millis();
}
void exportAlerts(const fs::path &dir) {
  struct Example {const char *file,*event,*severity,*area,*ends; bool preview;};
  const Example cases[]={
    {"flood","Flood Warning","Severe","Jackson, AR; Woodruff, AR","2026-12-10T08:00:00-06:00",true},
    {"wind","High Wind Warning","Extreme","Boulder County, Colorado","2026-06-19T04:30:00-06:00",true},
    {"general","Severe Thunderstorm Watch","Moderate","Franklin County, Ohio","2026-06-19T02:15:00-04:00",false}
  };
  for(const auto &e:cases) {
    weather_playback::Card c{};
    std::snprintf(c.event,sizeof c.event,"%s",e.event); std::snprintf(c.area,sizeof c.area,"%s",e.area);
    std::snprintf(c.severity,sizeof c.severity,"%s",e.severity); std::snprintf(c.ends,sizeof c.ends,"%s",e.ends);
    c.preview=e.preview;
    weather_card::draw(c,0,true);
    app.renderPage="weather_alert";
    for(int i=0;i<48;++i) {
      if(i) weather_card::draw(c,i*100,false);
      if(i==12) writeFrame(dir/(std::string("alert-")+e.file+".ppm"),spr);
      if(!strcmp(e.file,"flood")) {
        char name[40]; snprintf(name,sizeof name,"frame-%02d.ppm",i); writeFrame(dir/name,spr);
      }
    }
  }
}
int main(int argc,char **argv) {
  if(argc!=3) return 2;
  fs::path dir(argv[1]); std::string mode(argv[2]); fs::create_directories(dir);
  tft.setColorDepth(16); if(!tft.createSprite(240,240)) return 3;
  setupFixtures(); uiBegin();
  if(mode=="alerts") {exportAlerts(dir); return 0;}
  const char *pages[]={"agent","clock","calendar","weather","market","todo","timer"};
  for(int i=0;i<7;++i) {
    app.page=pages[i]; navigation.current=i;
    if(app.page=="clock") {
      for(auto face:{"flip","analog","rings","minimal","modular","pixel"}) {
        app.face=face; render(false); writeFrame(dir/(std::string("clock-")+face+".ppm"),spr);
      }
    } else {render(false); writeFrame(dir/(std::string(pages[i])+".ppm"),spr);}
  }
  app.alarmActive=true; app.alarmTime="10:30"; app.alarmLabel="设计评审";
  local_reminders::noticeKind=reminders::Kind::Alarm;
  render(false); writeFrame(dir/"alarm.ppm",spr);
  drawWifiBoot(); writeFrame(dir/"wifi-boot.ppm",tft);
  drawWifiSetup(); writeFrame(dir/"wifi-setup.ppm",tft);
  drawOtaProgress(0,true); drawOtaProgress(64,false); writeFrame(dir/"ota.ppm",tft);
}
