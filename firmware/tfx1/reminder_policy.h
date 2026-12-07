#pragma once
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <time.h>
#include <stdlib.h>

namespace reminders {
constexpr int grace = 120, focusSeconds = 25 * 60;
inline bool clockReady(int64_t now) { return now > 1600000000; }
enum class Kind : uint8_t { None, Alarm, Timer, Focus };
enum class Phase : uint8_t { Idle, Running, Paused, Done };
struct Alarm { uint64_t id; int minute, weekdays; int32_t legacyDay; char label[49]; };
struct Timer { uint64_t id; int64_t due; char label[49]; };
struct Quiet { bool enabled, allowSevere, hideLabels; int start, end; int64_t meetingUntil; };
struct Schedule {
  uint32_t schema;
  bool local, english, voice, chimeOn;
  int zone, volume, chimeVolume, alarmCount, timerCount;
  char preset[16];
  Quiet quiet;
  Alarm alarms[16];
  Timer timers[16]; // 8 running plus the most recent completions in the grace window
  int displayTotal, displayPaused;
  int64_t displayDue;
  char displayLabel[49];
  Timer serverNext; Kind serverKind;
};
struct Event { Kind kind; uint64_t id; int64_t stamp, due; const char *label; };

// Use a capped day count to keep distant deadlines legible in the modular tile.
inline bool modularTile(const Event &event,int64_t now,int offset,bool english,
                        char (&label)[32],char (&value)[12]) {
  if(!clockReady(now) || event.kind==Kind::None || event.due<=now) return false;
  int64_t minutes=(event.due-now+59)/60;
  int count=(int)(minutes>=1440 ? minutes/1440 : minutes>=60 ? minutes/60 : minutes);
  const char *unit=english ? (minutes>=1440?"d":minutes>=60?"h":"m")
                           : (minutes>=1440?"天":minutes>=60?"时":"分");
  bool capped=minutes>=100*1440;
  const char *kind;
  if(english) kind=event.kind==Kind::Alarm?"Alm":event.kind==Kind::Timer?"Tmr":"Foc";
  else kind=event.kind==Kind::Alarm?"闹钟":event.kind==Kind::Timer?"计时":"专注";
  snprintf(label,sizeof label,"%s%s%d%s%s",kind,english?" ":"",capped?99:count,unit,capped?"+":"");
  int minute=(event.due+offset)%86400/60;
  snprintf(value,sizeof value,"%02d:%02d",minute/60,minute%60);
  return true;
}

inline bool quietNow(const Quiet &q, int64_t now, int offset) {
  if (!clockReady(now)) return q.enabled || q.meetingUntil > 0;
  if (q.meetingUntil > now) return true;
  if (!q.enabled || q.start == q.end) return false;
  int m=(now+offset)%86400/60;
  return q.start<q.end ? m>=q.start && m<q.end : m>=q.start || m<q.end;
}

inline bool permitted(const Quiet &q,int64_t now,int zone,bool preview,bool severe) {
  return preview || (severe && q.allowSevere) || !quietNow(q,now,zone);
}

struct Receipt { uint64_t id; int64_t stamp; Kind kind; };
struct Ledger {
  Receipt items[64]{}; uint8_t head=0;
  bool seen(const Event &e) const {
    for (const auto &r : items)
      if (r.kind==e.kind && r.id==e.id && r.stamp==e.stamp) return true;
    return false;
  }
  void record(const Event &e) {
    items[head]={e.id,e.stamp,e.kind};
    head=(head+1)%64;
  }
};

inline bool weekdayMatches(const Alarm &a,int64_t day) {
  return (a.weekdays & (1<<((day+3)%7))) && a.legacyDay!=day;
}
template<class Visitor> void dueEvents(const Schedule &s,int64_t now,const Ledger &ledger,Visitor visit) {
  if (!s.local || !clockReady(now)) return;
  int64_t today=(now+s.zone)/86400;
  for(int i=0;i<s.alarmCount;++i) {
    const Alarm &a=s.alarms[i];
    // Allow a 23:59 alarm to be delivered just after midnight.
    for(int64_t day=today-1;day<=today;++day) {
      int64_t due=day*86400+a.minute*60-s.zone;
      Event e{Kind::Alarm,a.id,day,due,a.label};
      if (weekdayMatches(a,day) && now>=due && now-due<grace && !ledger.seen(e)) visit(e);
    }
  }
  for(int i=0;i<s.timerCount;++i) {
    const Timer &t=s.timers[i];
    Event e{Kind::Timer,t.id,t.due,t.due,t.label};
    if (now>=e.due && now-e.due<grace && !ledger.seen(e)) visit(e);
  }
}

inline Event next(const Schedule &s,int64_t now,const Ledger &ledger,int64_t focusDue) {
  Event best{};
  if (!clockReady(now)) return best;
  auto candidate=[&](Event e) {
    if(e.due>now && (!best.due || e.due<best.due) && !ledger.seen(e)) best=e;
  };
  if (focusDue) candidate({Kind::Focus,0,focusDue,focusDue,""});
  if (!s.local) {
    const Timer &r=s.serverNext;
    if(r.due) candidate({s.serverKind,r.id,r.due,r.due,r.label});
    return best;
  }
  int64_t today=(now+s.zone)/86400;
  for (int i=0;i<s.alarmCount;++i) {
    const auto &a=s.alarms[i];
    for(int64_t day=today;day<=today+7;++day)
      if (weekdayMatches(a,day)) candidate({Kind::Alarm,a.id,day,day*86400+a.minute*60-s.zone,a.label});
  }
  for(int i=0;i<s.timerCount;++i) {
    const auto &t=s.timers[i]; candidate({Kind::Timer,t.id,t.due,t.due,t.label});
  }
  return best;
}

struct FocusRecord { Phase phase=Phase::Idle; int remaining=focusSeconds; int64_t due=0; };
struct Focus {
  FocusRecord saved;
  uint32_t began=0;
  bool waiting=false;
  int left(uint32_t ms) const {
    if(saved.phase!=Phase::Running || waiting) return saved.remaining;
    uint32_t elapsed=(ms-began)/1000;
    return elapsed>=(unsigned)saved.remaining ? 0 : saved.remaining-elapsed;
  }
  void restore(FocusRecord row,int64_t utc,uint32_t ms) {
    saved=row; began=ms; waiting=false;
    if(saved.phase!=Phase::Running) return;
    if(!saved.due) { saved.phase=Phase::Paused; return; }
    waiting=!clockReady(utc);
    if(!waiting) saved.remaining=(int)(saved.due>utc ? (saved.due-utc>focusSeconds?focusSeconds:saved.due-utc) : 0);
  }
  bool align(int64_t utc,uint32_t ms) {
    if(saved.phase!=Phase::Running || !clockReady(utc)) return false;
    if(waiting) {restore(saved,utc,ms); return true;}
    int remaining=left(ms);
    // Keep the monotonic session duration through a correction to wall time.
    if(remaining && (!saved.due || llabs(saved.due-(utc+remaining))>5)) {
      saved.remaining=remaining; saved.due=utc+remaining; began=ms; return true;
    }
    return false;
  }
  void toggle(int64_t utc,uint32_t ms) {
    if(saved.phase==Phase::Running) {
      saved.remaining=left(ms); saved.phase=Phase::Paused; saved.due=0;
    } else {
      if(saved.phase!=Phase::Paused || !saved.remaining) saved.remaining=focusSeconds;
      saved.phase=Phase::Running; saved.due=clockReady(utc)?utc+saved.remaining:0;
    }
    waiting=false; began=ms;
  }
};
} // namespace reminders
