#pragma once
// Included after cfg/app and audio wrappers. All state changes are serialized by AppGuard.
#include "reminder_policy.h"
namespace local_reminders {
using namespace reminders;
static Schedule schedule{};
static Ledger ledger, displayed;
static bool focusDisplayed=false;
static Focus focus;
static Kind noticeKind=Kind::None;
static uint32_t noticeAt=0;
static bool noticeQuiet=false, savePending=false;
static uint32_t lastSaveTry=0;
static bool remoteWaiting=false;
static const uint32_t schema=0x04000002;

template<typename T> bool get(const char *key,T &value) {
  Preferences n;
  return n.begin("tfx-rem",true) && n.getBytesLength(key)==sizeof(T) &&
         n.getBytes(key,&value,sizeof(T))==sizeof(T);
}
template<typename T> bool put(const char *key,const T &value) {
  Preferences n;
  return n.begin("tfx-rem",false) && n.putBytes(key,&value,sizeof(T))==sizeof(T);
}
inline void restoreTimer(int64_t now) {
  app.timerTotal=schedule.displayTotal;
  app.timerLabel=schedule.displayLabel;
  app.timerAnchor=millis();
  remoteWaiting=schedule.displayDue>0 && !clockReady(now);
  app.timerRunning=schedule.displayDue>now && !remoteWaiting;
  app.timerRemain=schedule.displayDue ? (app.timerRunning?(int)(schedule.displayDue-now):0) : schedule.displayPaused;
}
inline void restore() {
  if(!get("schedule1",schedule) || schedule.schema!=schema || schedule.alarmCount<0 ||
     schedule.alarmCount>16 || schedule.timerCount<0 || schedule.timerCount>16) {
    memset(&schedule,0,sizeof schedule);
    schedule.quiet.hideLabels=true; schedule.quiet.allowSevere=true;
  } else {
    app.tzOffset=schedule.zone; app.volume=schedule.volume; app.chimeVol=schedule.chimeVolume;
    app.chimeOn=schedule.chimeOn; app.voiceMode=schedule.voice; app.chimePreset=schedule.preset;
    app.localeEn=schedule.english;
    restoreTimer(time(nullptr));
  }
  if(!get("fired1",ledger) || ledger.head>=64) ledger=Ledger{};
  FocusRecord row;
  if(get("focus1",row) && row.phase<=Phase::Done && row.remaining>=0 && row.remaining<=focusSeconds) {
    focus.restore(row,time(nullptr),millis());
    if(focus.saved.phase!=row.phase) put("focus1",focus.saved);
  }
}

inline bool offlineHome() {
  AppGuard lk;
  return schedule.schema==schema || focus.saved.phase!=Phase::Idle;
}
inline bool allowed(bool preview=false,bool severe=false) {
  return permitted(schedule.quiet,time(nullptr),app.tzOffset,preview,severe);
}
inline const char *name(Kind k) {
  return k==Kind::Focus ? "Focus" : k==Kind::Timer ? "Timer" : k==Kind::Alarm ? "Alarm" : "";
}
inline const char *stateName() {
  switch(focus.saved.phase) {
    case Phase::Running:return "running"; case Phase::Paused:return "paused";
    case Phase::Done:return "done"; default:return "idle";
  }
}
inline bool audibleQueueFree() { return audioQueue && uxQueueSpacesAvailable(audioQueue)>0; }

inline void notice(Kind kind,const char *label,int64_t utc,bool quiet) {
  app.alarmActive=true; noticeKind=kind; noticeAt=millis(); noticeQuiet=quiet;
  app.alarmLabel=(!schedule.quiet.hideLabels && label)?label:"";
  app.alarmTime="";
  if(clockReady(utc)) {
    int minute=(utc+app.tzOffset)%86400/60;
    char hhmm[8]; snprintf(hhmm,sizeof hhmm,"%02d:%02d",minute/60,minute%60);
    app.alarmTime=hhmm;
  }
  g_needRender=true;
}
inline void dismiss() {
  noticeKind=Kind::None; app.alarmActive=false;
  app.alarmLabel=""; app.alarmTime=""; g_needRender=true;
}
inline bool sound(Kind kind) {
  AudioKind audio=app.voiceMode ? (kind==Kind::Alarm?AudioKind::Alarm:AudioKind::Timer) : AudioKind::Tone;
  return queueAudio(audio,1,app.volume,"beep","","",speech::Format::Pcm8,nullptr,AudioUse::Routine);
}

// The queue-space check avoids needless flash writes; only an accepted send is final.
inline void deliver(const Event &e,bool quiet) {
  if(ledger.seen(e)) return;
  if(!displayed.seen(e)) {
    notice(e.kind,e.label,e.due,quiet);
    displayed.record(e);
  }
  bool audible=!quiet && app.volume>0;
  if(audible && !audibleQueueFree()) return;
  const uint8_t slot=ledger.head;
  const Receipt previous=ledger.items[slot];
  ledger.record(e);
  if(!put("fired1",ledger)) {
    ledger.head=slot; ledger.items[slot]=previous; return;
  }
  if(audible && !sound(e.kind)) {
    ledger.head=slot; ledger.items[slot]=previous;
    put("fired1",ledger);
  }
}

inline void tick(bool force=false) {
  static uint32_t checked=0;
  uint32_t ms=millis();
  if(!force && ms-checked<150) return;
  checked=ms;
  int64_t utc=time(nullptr);
  if(remoteWaiting && clockReady(utc)) {restoreTimer(utc);g_needRender=true;}
  if(noticeKind!=Kind::None && ms-noticeAt>=30000) dismiss();
  if(savePending && ms-lastSaveTry>=10000) {lastSaveTry=ms; savePending=!put("schedule1",schedule);}
  bool quiet=!allowed();
  dueEvents(schedule,utc,ledger,[&](const Event &e){
    deliver(e,quiet);
  });
  if(focus.align(utc,ms)) put("focus1",focus.saved);
  if(focus.saved.phase!=Phase::Running || focus.waiting) return;
  int remaining=focus.left(ms);
  if(!remaining) {
    bool recent=focus.saved.due && clockReady(utc) ? utc-focus.saved.due<grace
               : (ms-focus.began)/1000 < (uint32_t)(focus.saved.remaining+grace);
    if(recent && !focusDisplayed) {
      notice(Kind::Focus,"",utc,quiet);
      focusDisplayed=true;
    }
    bool audible=recent && !quiet && app.volume>0;
    if(audible && !audibleQueueFree()) return;
    auto done=focus.saved; done.phase=Phase::Done; done.remaining=0; done.due=0;
    if(!put("focus1",done)) return;
    if(audible && !sound(Kind::Focus)) {
      put("focus1",focus.saved);
      return;
    }
    focus.saved=done; g_needRender=true;
  } else if(!focus.saved.due && focus.saved.remaining-remaining>=60) {
    // No UTC yet. Bound progress loss in a cold power failure to one minute.
    auto checkpoint=focus.saved; checkpoint.remaining=remaining;
    if(put("focus1",checkpoint)) {focus.saved=checkpoint;focus.began=ms;}
  }
}
inline void touchFocus() {
  tick(true);
  Focus next=focus;
  next.toggle(time(nullptr),millis());
  if(put("focus1",next.saved)) {focus=next; focusDisplayed=false; g_needRender=true;}
}
inline int clockMinute(const char *s,int fallback) {
  if(!s || strlen(s)!=5 || s[2]!=':' || !isdigit((unsigned char)s[0]) ||
     !isdigit((unsigned char)s[1]) || !isdigit((unsigned char)s[3]) || !isdigit((unsigned char)s[4])) return fallback;
  int h=atoi(s), m=atoi(s+3);return h<24 && m<60 ? h*60+m : fallback;
}
inline uint64_t identity(JsonVariantConst id) {
  if(id.isNull()) return 0;
  String raw=id.as<String>();
  if(!raw.length()) return 0;
  uint64_t hash=14695981039346656037ULL;
  for(size_t i=0;i<raw.length();++i) hash=(hash^(uint8_t)raw[i])*1099511628211ULL;
  return hash?hash:1;
}
template<size_t N> void copy(char (&out)[N],const char *s) {
  size_t n=strnlen(s,N);
  if(n==N) {--n;while(n && ((unsigned char)s[n]&0xc0)==0x80) --n;}
  memcpy(out,s,n);out[n]=0;
}
inline int32_t legacyDay(const char *iso) {
  int y,m,d;
  if(!iso || strlen(iso)!=10 || sscanf(iso,"%4d-%2d-%2d",&y,&m,&d)!=3 ||
     y<2020 || m<1 || m>12 || d<1 || d>31) return -1;
  y-=m<=2;
  return 365*y+y/4-y/100+y/400+(153*(m+(m>2?-3:9))+2)/5+d-1-719468;
}
inline void snapshot(JsonObjectConst doc) {
  // Static scratch keeps the full rule list off the network task stack.
  static Schedule next;
  memset(&next,0,sizeof next);
  next.schema=schema; next.local=doc["local_reminders"]|false;
  next.zone=app.tzOffset; next.english=app.localeEn; next.voice=app.voiceMode;
  next.chimeOn=app.chimeOn; next.volume=app.volume; next.chimeVolume=app.chimeVol;
  copy(next.preset,app.chimePreset.c_str());
  JsonObjectConst q=doc["quiet"];
  next.quiet.enabled=q["enabled"]|false; next.quiet.hideLabels=q["hide_labels"]|true;
  next.quiet.allowSevere=q["allow_severe"]|true;
  next.quiet.start=clockMinute(q["start"]|"22:00",1320);
  next.quiet.end=clockMinute(q["end"]|"07:00",420);
  next.quiet.meetingUntil=q["meeting_until"]|0UL;
  remoteWaiting=false;
  JsonArrayConst wireTimers=doc["timers"];
  if(wireTimers.size()) {
    JsonObjectConst display=wireTimers[wireTimers.size()-1];
    next.displayTotal=display["total_sec"]|0;
    if(display["running"]|false)
      next.displayDue=display["deadline"]|0UL;
    else next.displayPaused=display["live_remain"]|(display["remain_sec"]|0);
    if(!next.quiet.hideLabels) copy(next.displayLabel,display["label"]|"");
  }
  if(next.local) {
    for(JsonObjectConst item:doc["alarms"].as<JsonArrayConst>()) {
      if(!(item["enabled"]|true)) continue;
      uint64_t id=identity(item["id"]); int minute=clockMinute(item["time"]|"",-1);
      if(!id || minute<0) continue;
      if(next.alarmCount>=16) {next.local=false;break;}
      auto &a=next.alarms[next.alarmCount++]; a.id=id;a.minute=minute;
      JsonArrayConst days=item["days"];
      a.weekdays=days.size()?0:127;
      for(JsonVariantConst day:days) {int n=day|(-1);if(n>=0 && n<7) a.weekdays|=1<<n;}
      a.legacyDay=legacyDay(item["legacy_fired_date"]|"");
      if(!next.quiet.hideLabels) copy(a.label,item["label"]|"");
    }
    // Include running timers first. Newly completed entries can fill spare slots.
    for(int pass=0;pass<2;++pass) {
      for(JsonObjectConst item:doc["timers"].as<JsonArrayConst>()) {
        bool running=item["running"]|false;
        if(running!=(pass==0)) continue;
        int64_t due=running ? (item["deadline"]|0UL):(item["completed_deadline"]|0UL);
        uint64_t id=identity(item["id"]);
        if(!id || !clockReady(due)) continue;
        if((running && next.timerCount>=8) || next.timerCount>=16) {if(running) next.local=false; break;}
        auto &t=next.timers[next.timerCount++];t.id=id;t.due=due;
        if(!next.quiet.hideLabels) copy(t.label,item["label"]|"");
      }
    }
  }
  if(!next.local) {
    JsonObjectConst r=doc["next_reminder"];const char *kind=r["kind"]|"";
    next.serverKind=!strcmp(kind,"alarm")?Kind::Alarm:!strcmp(kind,"timer")?Kind::Timer:Kind::None;
    if(next.serverKind!=Kind::None) {
      next.serverNext.due=r["due"]|0UL;next.serverNext.id=identity(r["id"]);
      if(!next.quiet.hideLabels) copy(next.serverNext.label,r["label"]|"");
    }
  }
  if(memcmp(&next,&schedule,sizeof next)) {
    schedule=next; savePending=!put("schedule1",schedule);lastSaveTry=millis();
    if(schedule.quiet.hideLabels) app.alarmLabel="";
  }
  int64_t utc=time(nullptr);
  if(next.local && clockReady(utc)) {
    for(JsonObjectConst t:wireTimers) {
      int64_t due=t["completed_deadline"]|0UL;
      if(!clockReady(due) || utc<due || utc-due>=grace) continue;
      uint64_t id=identity(t["id"]);
      if(id) deliver({Kind::Timer,id,due,due,t["label"]|""},!allowed());
    }
  }
}
inline reminders::Event upcoming() {
  int64_t due=(focus.saved.phase==Phase::Running && !focus.waiting && clockReady(time(nullptr)))
               ? time(nullptr)+focus.left(millis()) : 0;
  return next(schedule,time(nullptr),ledger,due);
}
} // namespace local_reminders
