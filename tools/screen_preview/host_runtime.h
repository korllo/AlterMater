#pragma once
#include <TFT_eSPI.h>
#include "device_types.h"
#include "reminder_policy.h"
#include <map>
using portMUX_TYPE=int;
constexpr int portMUX_INITIALIZER_UNLOCKED=0;
inline void portENTER_CRITICAL(int*) {}
inline void portEXIT_CRITICAL(int*) {}
#include "weather_playback.h"

struct AppGuard {};
static AppState app;
struct HostNavigation {
  struct {int count=7; int position(int p) const {return p;}} order;
  int current=0;
} navigation;
static TFT_eSPI bus;
struct HostPanel: TFT_eSprite {
  using TFT_eSprite::TFT_eSprite;
  void fillScreen(uint32_t c) {fillSprite(c);}
};
static HostPanel tft(&bus);
static bool g_portalActive=false,g_updating=false;
static String g_apSsid="TFX1-DEMO", g_apPassword="DEMOEXAMPLE2";
enum class SetupPhase { Ready, Testing, Failed, Joined, Cancel };
static SetupPhase setupPhase=SetupPhase::Ready;
struct {struct IP {String toString() const{return "192.168.4.1";}}; IP softAPIP() const{return {};}} WiFi;
struct {int getFreeHeap() const {return 0;}} ESP;
namespace ota_health {inline void require(bool valid,const char*) {if(!valid)std::abort();}}
inline time_t previewTime(time_t*) {return 1796695957;} // 2026-12-08 02:12:37 UTC
inline time_t localEpoch() {return previewTime(nullptr)+app.tzOffset;}
inline int currentTimer() {return app.timerRemain;}
namespace local_reminders {
static reminders::Focus focus;
static reminders::Schedule schedule{};
static reminders::Kind noticeKind=reminders::Kind::None;
static bool noticeQuiet=false,remoteWaiting=false;
inline bool allowed() {return true;}
inline const char *name(reminders::Kind k) {return k==reminders::Kind::Focus?"Focus":k==reminders::Kind::Timer?"Timer":"Alarm";}
inline reminders::Event upcoming() {return {reminders::Kind::Alarm,1,0,previewTime(nullptr)+18*60,"设计评审"};}
}
#include "device_calendar.h"
#include "device_locale.h"
#ifdef _WIN32
inline tm *previewGmtime(const time_t *s,tm *out) {return gmtime_s(out,s)==0?out:nullptr;}
#define gmtime_r previewGmtime
#endif
#define time previewTime
