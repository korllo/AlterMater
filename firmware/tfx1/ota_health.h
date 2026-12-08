#pragma once

namespace ota_health {
bool pending();
bool validated();
bool hasFallbackForUpdate();
void workerStarted();
void require(bool usable, const char *component);
void afterFrame(bool drawn);
void printStatus();
}
