#include <Arduino.h>
#include <atomic>
#include <esp_ota_ops.h>
#include <esp_image_format.h>
#include <hal/wdt_hal.h>
#include <soc/rtc.h>
#include "ota_health.h"

#if !CONFIG_BOOTLOADER_APP_ROLLBACK_ENABLE || !CONFIG_APP_ROLLBACK_ENABLE
#error "TF-X1 requires ESP-IDF bootloader and application rollback support"
#endif

namespace {
std::atomic<bool> trial{false}, accepted{false}, workerReady{false};
wdt_hal_context_t watchdog{};

void reject(const char *reason) {
  Serial.printf("OTA_TRIAL:REJECT reason=%s\n", reason);
  // Keep the independent hardware watchdog armed if the SDK cannot switch slots.
  esp_ota_mark_app_invalid_rollback_and_reboot();
  esp_restart();
}
}

// Arduino 2.0.12 calls this weak C hook before setup()/PSRAM/driver init.
// Returning true leaves the running slot PENDING_VERIFY through the trial.
extern "C" bool verifyRollbackLater() {
  const esp_partition_t *running = esp_ota_get_running_partition();
  esp_ota_img_states_t state;
  if (running && esp_ota_get_state_partition(running, &state) == ESP_OK) {
    accepted = state == ESP_OTA_IMG_VALID;
    if (state == ESP_OTA_IMG_PENDING_VERIFY) {
      trial = true;
      const uint32_t hz = rtc_clk_slow_freq_get_hz();
      if (!hz) esp_restart();
      wdt_hal_init(&watchdog, WDT_RWDT, 0, false);
      wdt_hal_write_protect_disable(&watchdog);
      wdt_hal_config_stage(&watchdog, WDT_STAGE0, hz * 60U, WDT_STAGE_ACTION_RESET_RTC);
      wdt_hal_feed(&watchdog);
      wdt_hal_enable(&watchdog);
      wdt_hal_write_protect_enable(&watchdog);
    }
  }
  return true;
}

namespace ota_health {
bool pending() { return trial.load(); }
bool validated() { return accepted.load(); }
bool hasFallbackForUpdate() {
  const esp_partition_t *running = esp_ota_get_running_partition();
  const esp_partition_t *selected = esp_ota_get_boot_partition();
  if (pending() || !running || !selected || running->address != selected->address) return false;
  esp_partition_pos_t pos{running->address, running->size};
  esp_image_metadata_t metadata{};
  if (esp_image_verify(ESP_IMAGE_VERIFY_SILENT, &pos, &metadata) != ESP_OK) return false;
  esp_ota_img_states_t state;
  esp_err_t err = esp_ota_get_state_partition(running, &state);
  if (err == ESP_ERR_NOT_FOUND) {
    // A USB factory install may have erased OTA data. Anchor the verified
    // running image so that the bootloader can actually select it on failure.
    if (esp_ota_set_boot_partition(running) != ESP_OK ||
        esp_ota_mark_app_valid_cancel_rollback() != ESP_OK) return false;
    err = esp_ota_get_state_partition(running, &state);
  }
  return err == ESP_OK && (state == ESP_OTA_IMG_VALID || state == ESP_OTA_IMG_UNDEFINED);
}
void workerStarted() { workerReady = true; }
void require(bool usable, const char *component) {
  if (pending() && !usable) reject(component);
}
void printStatus() {
  const esp_partition_t *running = esp_ota_get_running_partition();
  esp_ota_img_states_t state;
  int value = running && esp_ota_get_state_partition(running, &state) == ESP_OK ? int(state) : -1;
  Serial.printf("OTA_TRIAL:slot=%s state=%d validated=%d\n",
                running ? running->label : "unknown", value, int(validated()));
}
void afterFrame(bool drawn) {
  static uint32_t firstFrame = 0;
  static unsigned loops = 0;
  if (!pending() || !drawn || !workerReady.load()) return;
  if (loops++ == 0) firstFrame = millis();
  if (loops < 3 || millis() - firstFrame < 3000) return;
  if (esp_ota_mark_app_valid_cancel_rollback() != ESP_OK) reject("commit");
  wdt_hal_write_protect_disable(&watchdog);
  wdt_hal_disable(&watchdog);
  wdt_hal_write_protect_enable(&watchdog);
  accepted = true;
  trial = false;
  printStatus();
}
}
