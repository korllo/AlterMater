// Native regression for the actual snapshot parser, NVS receipts and scheduler.
#include <cassert>
#include <cstdio>
#include <ctime>
#include <map>
#include <string>
#include <vector>
#include <ArduinoJson.h>

using String=std::string;
using Bytes=std::vector<uint8_t>;
static std::map<String,Bytes> nvs;
struct Preferences {
  bool begin(const char *,bool) { return true; }
  size_t getBytesLength(const char *k) { return nvs[k].size(); }
  size_t getBytes(const char *k,void *p,size_t n) {
    if(nvs[k].size()!=n) return 0;
    memcpy(p,nvs[k].data(),n); return n;
  }
  size_t putBytes(const char *k,const void *p,size_t n) {
    auto bytes=static_cast<const uint8_t *>(p);
    nvs[k]=Bytes(bytes,bytes+n); return n;
  }
};
struct AppGuard {};
static struct State {
  bool localeEn=false,voiceMode=true,chimeOn=true,alarmActive=false,timerRunning=false;
  int tzOffset=0,volume=50,chimeVol=50,timerTotal=0,timerRemain=0;
  uint32_t timerAnchor=0;
  String alarmLabel,alarmTime,timerLabel,chimePreset="beep";
} app;
static bool g_needRender=false, audioQueue=true, hasSpace=true, reject=false;
enum class AudioKind {Alarm, Timer, Tone};
enum class AudioUse {Routine};
namespace speech {enum class Format{Pcm8};}
static int attempts=0, accepted=0;
static int uxQueueSpacesAvailable(bool) {return hasSpace;}
static bool queueAudio(AudioKind,int,int,const char*,const char*,const char*,speech::Format,void*,AudioUse) {
  ++attempts;
  if(reject) {reject=false;return false;}
  ++accepted;return true;
}
static uint32_t ms;
static time_t utc;
static uint32_t millis() {return ms;}
static time_t fakeTime(time_t *) {return utc;}
#define time fakeTime
#include "../tfx1/reminder_runtime.h"
#undef time

using namespace local_reminders;
constexpr time_t mon=1701648000; // Monday, 2023-12-04 00:00 UTC

static void powerCycle() {
  app=State{};schedule={};ledger={};displayed={};focus={};
  noticeKind=Kind::None;focusDisplayed=false;remoteWaiting=false;savePending=false;
  restore();
}
static void fresh() {
  nvs.clear();attempts=accepted=0;reject=false;hasSpace=true;
  utc=mon;ms=10000; powerCycle();
}
static void wire(const char *json) {
  DynamicJsonDocument doc(8192);
  assert(!deserializeJson(doc,json));
  snapshot(doc.as<JsonObjectConst>());
}
static void advance(int seconds) {
  ms+=(uint32_t)seconds*1000;
  if(clockReady(utc)) utc+=seconds;
}
static void alarms() {
  fresh();
  wire(R"({"local_reminders":true,"alarms":[{"id":3,"time":"00:01","enabled":true,"days":[0],"label":"Private visit"}]})");
  assert(schedule.local && schedule.alarmCount==1 && schedule.alarms[0].label[0]==0);
  assert(upcoming().due==mon+60);
  powerCycle(); assert(schedule.local && upcoming().kind==Kind::Alarm);
  advance(60); hasSpace=false; tick(true);
  assert(!attempts && app.alarmActive && app.alarmLabel.empty() && app.alarmTime=="00:01");
  uint32_t firstNotice=noticeAt;
  advance(1); hasSpace=true; reject=true; tick(true);
  assert(attempts==1 && !accepted && noticeAt==firstNotice);
  Ledger saved;
  assert(get("fired1",saved) && saved.head==0);
  // A simulated power failure after queue refusal still leaves the event retryable.
  powerCycle(); advance(1); tick(true);
  assert(attempts==2 && accepted==1);
  powerCycle();tick(true);
  assert(accepted==1 && !app.alarmActive && upcoming().due==mon+7*86400+60);
  wire(R"({"quiet":{"hide_labels":false},"local_reminders":true,"alarms":[{"id":4,"time":"00:01","days":[0],"label":"New","legacy_fired_date":"2023-12-04"}]})");
  tick(true);assert(attempts==2 && !strcmp(upcoming().label,"New"));
  wire(R"({"local_reminders":false,"alarms":[{"id":9,"time":"00:01"}],"next_reminder":{"kind":"alarm","id":9,"label":"Private","due":1701648180}})");
  tick(true);assert(!schedule.local && upcoming().due==mon+180 && upcoming().label[0]==0 && attempts==2);
  wire("{}");assert(!schedule.local && upcoming().kind==Kind::None);
  // Sunday 23:59 on a Monday-morning reboot falls within the grace window.
  fresh(); wire(R"({"local_reminders":true,"alarms":[{"id":8,"time":"23:59","days":[6]}]})");
  utc=mon+59; tick(true);assert(accepted==1 && app.alarmTime=="23:59");
  fresh(); wire(R"({"local_reminders":true,"alarms":[{"id":8,"time":"23:59","days":[6]}]})");
  utc=mon+60; tick(true);assert(!accepted);
}
static void timersAndQuiet() {
  fresh();utc=mon+23*3600;
  wire(R"({"local_reminders":true,"quiet":{"enabled":true,"start":"22:00","end":"07:00","allow_severe":true},"timers":[{"id":31,"running":true,"deadline":1701730805,"total_sec":100}]})");
  assert(!allowed() && allowed(true) && allowed(false,true));
  powerCycle();assert(app.timerRunning && app.timerRemain==5);
  advance(5);hasSpace=false;tick(true);
  assert(app.alarmActive && noticeQuiet && !attempts && ledger.head==1);
  wire(R"({"local_reminders":true,"timers":[{"id":31,"running":false,"completed_deadline":1701730805}]})");
  hasSpace=true;tick(true);assert(!attempts);
  advance(31);tick(true);assert(!app.alarmActive);
  wire(R"({"local_reminders":true,"timers":[{"id":31,"running":false,"completed_deadline":1701730830}]})");
  assert(accepted==1 && app.alarmActive);
  wire(R"({"local_reminders":true,"timers":[{"id":31,"running":false,"completed_deadline":1701730830}]})");
  assert(accepted==1);
  app.volume=0;
  wire(R"({"local_reminders":true,"timers":[{"id":32,"running":false,"completed_deadline":1701730830}]})");
  app.volume=50;tick(true);assert(accepted==1 && ledger.head==3);
  wire(R"({"local_reminders":true,"quiet":{"enabled":true,"start":"22:00","end":"07:00","allow_severe":false,"meeting_until":1701651600}})");
  utc=mon;assert(!allowed() && !allowed(false,true) && allowed(true));
  utc=mon+7*3600;assert(allowed());
  app.tzOffset=-3600;assert(!allowed());
  utc=0;assert(!allowed() && !upcoming().due);
}
static void focusSessions() {
  fresh();ms=UINT32_MAX-5000;
  touchFocus();assert(focus.left(ms)==1500 && focus.saved.due==mon+1500);
  advance(6);touchFocus();assert(focus.saved.phase==Phase::Paused && focus.left(ms)==1494);
  advance(100);powerCycle();assert(focus.left(ms)==1494);
  touchFocus();advance(1494);reject=true;tick(true);
  assert(focusDisplayed && noticeKind==Kind::Focus && attempts==1 && !accepted);
  powerCycle();tick(true);assert(focus.saved.phase==Phase::Done && accepted==1);
  powerCycle();tick(true);assert(accepted==1);
  touchFocus();utc=0;powerCycle();assert(focus.waiting);
  utc=mon+10000;tick(true);assert(!focus.waiting && focus.saved.phase==Phase::Done && accepted==1);
  // New session without UTC uses uptime, checkpoints and recovers paused after cold loss.
  fresh();utc=0;touchFocus();advance(60);tick(true);powerCycle();
  assert(focus.saved.phase==Phase::Paused && focus.left(ms)==1440);
  touchFocus();advance(20);utc=mon;tick(true);
  assert(focus.saved.due==mon+1420);
  utc+=100;tick(true);assert(focus.saved.due==utc+1420);
  fresh();utc=0;touchFocus();advance(1500);hasSpace=false;tick(true);
  assert(focusDisplayed && !accepted);
  advance(120);hasSpace=true;tick(true);
  assert(focus.saved.phase==Phase::Done && !accepted);
}
static void modularTileTexts() {
  char label[32],value[12];
  Event e{Kind::Alarm,9,0,mon+59*60,"private label"};
  assert(modularTile(e,mon,3600,false,label,value));
  assert(!strcmp(label,"闹钟59分") && !strcmp(value,"01:59"));
  e.kind=Kind::Timer;e.due=mon+7200;
  assert(modularTile(e,mon,-4*3600,true,label,value));
  assert(!strcmp(label,"Tmr 2h") && !strcmp(value,"22:00"));
  e.kind=Kind::Focus;e.due=mon+86400;
  assert(modularTile(e,mon,0,true,label,value));
  assert(!strcmp(label,"Foc 1d") && !strcmp(value,"00:00"));
  wire(R"({"local_reminders":true,"timers":[{"id":9,"running":true,"deadline":2701647999}]})");
  auto far=reminders::next(schedule,mon,ledger,0);
  assert(far.due==2701647999LL && modularTile(far,mon,0,true,label,value));
  assert(!strcmp(label,"Tmr 99d+"));
  e.kind=Kind::None;assert(!modularTile(e,mon,0,true,label,value));
}
int main() {
  alarms();timersAndQuiet();focusSessions();modularTileTexts();
  puts("Offline snapshot, receipts, retry, clock, privacy, quiet hours and focus passed.");
}
