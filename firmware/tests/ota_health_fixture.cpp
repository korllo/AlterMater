// Build with test_ota_health.py. Only the SDK calls and hardware state are simulated.
#include <cassert>
#include <cstdint>
#include <string>

#define CONFIG_BOOTLOADER_APP_ROLLBACK_ENABLE 1
#define CONFIG_APP_ROLLBACK_ENABLE 1

using esp_err_t = int;
enum { ESP_OK = 0, ESP_ERR_NOT_FOUND = 0x105, ESP_IMAGE_VERIFY_SILENT = 2 };
enum esp_ota_img_states_t {
  ESP_OTA_IMG_NEW, ESP_OTA_IMG_PENDING_VERIFY, ESP_OTA_IMG_VALID,
  ESP_OTA_IMG_INVALID, ESP_OTA_IMG_UNDEFINED = 0xff
};
struct esp_partition_t { const char *label; uint32_t address, size; };
struct esp_partition_pos_t { uint32_t offset, size; };
struct esp_image_metadata_t {};
struct wdt_hal_context_t {};
enum { WDT_RWDT = 2, WDT_STAGE0 = 0, WDT_STAGE_ACTION_RESET_RTC = 4 };
struct { template<class... T> void printf(const char *, T...) {} } Serial;

static esp_partition_t app{"app1", 0x340000, 0x330000}, other{"app0", 0x10000, 0x330000};
static const esp_partition_t *boot = &app;
static esp_ota_img_states_t state = ESP_OTA_IMG_PENDING_VERIFY;
static bool absent = false, corrupt = false, commitError = false, clockMissing = false;
static bool armed = false, locked = true;
static unsigned anchors = 0, commits = 0, feeds = 0;
static uint32_t now = 0;
enum class Reset { Restart, Rollback };

uint32_t millis() { return now; }
void esp_restart() { throw Reset::Restart; }
const esp_partition_t *esp_ota_get_running_partition() { return &app; }
const esp_partition_t *esp_ota_get_boot_partition() { return boot; }
int esp_ota_get_state_partition(const esp_partition_t *p, esp_ota_img_states_t *out) {
  assert(p == &app);
  if (absent) return ESP_ERR_NOT_FOUND;
  *out = state;
  return ESP_OK;
}
int esp_ota_set_boot_partition(const esp_partition_t *p) {
  assert(p == &app);
  ++anchors;
  absent = false;
  state = ESP_OTA_IMG_NEW;
  return ESP_OK;
}
int esp_image_verify(int kind, const esp_partition_pos_t *p, esp_image_metadata_t *) {
  assert(kind == ESP_IMAGE_VERIFY_SILENT && p->offset == app.address && p->size == app.size);
  return corrupt ? -1 : ESP_OK;
}
int esp_ota_mark_app_valid_cancel_rollback() {
  ++commits;
  if (commitError) return -1;
  state = ESP_OTA_IMG_VALID;
  return ESP_OK;
}
void esp_ota_mark_app_invalid_rollback_and_reboot() { throw Reset::Rollback; }
uint32_t rtc_clk_slow_freq_get_hz() { return clockMissing ? 0 : 32768; }
void wdt_hal_init(wdt_hal_context_t *, int instance, int prescale, bool interrupt) {
  assert(instance == WDT_RWDT && !prescale && !interrupt);
}
void wdt_hal_write_protect_disable(wdt_hal_context_t *) { assert(locked); locked = false; }
void wdt_hal_write_protect_enable(wdt_hal_context_t *) { assert(!locked); locked = true; }
void wdt_hal_enable(wdt_hal_context_t *) { assert(!locked && feeds == 1); armed = true; }
void wdt_hal_disable(wdt_hal_context_t *) { assert(!locked); armed = false; }
void wdt_hal_feed(wdt_hal_context_t *) { assert(!locked); ++feeds; }
void wdt_hal_config_stage(wdt_hal_context_t *, int stage, uint32_t ticks, int action) {
  assert(!locked && stage == WDT_STAGE0 && ticks == 60 * 32768 && action == WDT_STAGE_ACTION_RESET_RTC);
}

#include "../tfx1/ota_health.cpp"

static void checkFallback(const std::string &mode) {
  state = mode == "fallback_invalid" ? ESP_OTA_IMG_INVALID : ESP_OTA_IMG_VALID;
  if (mode == "fallback_unselected") boot = &other;
  corrupt = mode == "fallback_corrupt";
  absent = mode == "fallback_blank";
  assert(ota_health::hasFallbackForUpdate() == (mode == "fallback_blank" || mode == "fallback_good"));
  assert(anchors == (mode == "fallback_blank") && commits == anchors);
  if (anchors) assert(!absent && state == ESP_OTA_IMG_VALID);
}

static void checkTrial(const std::string &mode) {
  if (mode == "existing") state = ESP_OTA_IMG_VALID;
  clockMissing = mode == "missing_clock";
  try {
    assert(verifyRollbackLater() && !clockMissing);
  } catch (Reset reset) {
    assert(reset == Reset::Restart && clockMissing && locked && !armed);
    return;
  }
  if (mode == "existing") {
    assert(ota_health::validated() && !ota_health::pending() && !armed && !commits);
    return;
  }
  assert(locked && armed && ota_health::pending() && !ota_health::validated());
  if (mode == "display") {
    try {
      ota_health::require(false, "display");
      assert(false);
    } catch (Reset reset) {
      assert(reset == Reset::Rollback && armed && !commits);
    }
    return;
  }

  ota_health::afterFrame(true);
  now = 5000;
  ota_health::afterFrame(true);
  assert(!commits);
  ota_health::workerStarted();
  ota_health::afterFrame(false);
  now = 9000;
  ota_health::afterFrame(false);
  assert(!commits);

  now = UINT32_MAX - 1000;
  ota_health::afterFrame(true);
  now += 2800;
  ota_health::afterFrame(true);
  now += 199;
  ota_health::afterFrame(true);
  assert(!commits && armed);
  commitError = mode == "commit_error";
  ++now;
  try {
    ota_health::afterFrame(true);
  } catch (Reset reset) {
    assert(reset == Reset::Rollback && commitError && commits == 1 && armed);
    return;
  }
  assert(!commitError && commits == 1 && locked && !armed && ota_health::validated() && !ota_health::pending());
  ota_health::afterFrame(true);
  assert(commits == 1);
}

int main(int argc, char **argv) {
  assert(argc == 2);
  std::string mode = argv[1];
  if (mode.rfind("fallback_", 0) == 0) checkFallback(mode);
  else checkTrial(mode);
}
