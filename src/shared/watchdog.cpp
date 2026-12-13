#include "watchdog.h"

namespace watchdog {

namespace {

// WDOG3_CS bits (i.MX RT1060 reference manual, RTWDOG chapter).
constexpr uint32_t kCsUpdate = 1u << 5;
constexpr uint32_t kCsEn = 1u << 7;
constexpr uint32_t kCsClkLpo = 1u << 8;  // CLK = 01: LPO, about 32 kHz
constexpr uint32_t kCsRcs = 1u << 10;
constexpr uint32_t kCsUlk = 1u << 11;
constexpr uint32_t kCsCmd32En = 1u << 13;
constexpr uint32_t kCsFlg = 1u << 14;

constexpr uint32_t kUnlockKey = 0xD928C520u;
constexpr uint32_t kRefreshKey = 0xB480A602u;
constexpr uint32_t kLpoHz = 32000;  // nominal; check timing on the bench
constexpr uint32_t kSpinLimit = 1000000;

bool g_running = false;
uint32_t g_timeout_ms = 0;

}  // namespace

bool takeResetWasWatchdog() {
  const uint32_t srsr = SRC_SRSR;
  SRC_SRSR = srsr;  // write 1 to clear
  return (srsr & (SRC_SRSR_WDOG3_RST_B | SRC_SRSR_WDOG_RST_B)) != 0;
}

bool begin(uint32_t timeout_ms) {
  uint32_t toval = timeout_ms * (kLpoHz / 1000);
  if (toval > 0xFFFF) toval = 0xFFFF;
  if (toval < 32) toval = 32;

  __disable_irq();
  // The unlock must be followed by the new configuration within 128 bus
  // clocks, so interrupts stay off for the whole sequence.
  WDOG3_CNT = kUnlockKey;
  uint32_t spins = 0;
  while (!(WDOG3_CS & kCsUlk) && ++spins < kSpinLimit) {
  }
  if (!(WDOG3_CS & kCsUlk)) {
    __enable_irq();
    return false;
  }
  WDOG3_TOVAL = toval;
  WDOG3_WIN = 0;
  WDOG3_CS = kCsEn | kCsClkLpo | kCsUpdate | kCsCmd32En | kCsFlg;
  spins = 0;
  while (!(WDOG3_CS & kCsRcs) && ++spins < kSpinLimit) {
  }
  const bool ok = (WDOG3_CS & kCsRcs) && (WDOG3_CS & kCsEn);
  __enable_irq();
  g_running = ok;
  g_timeout_ms = ok ? toval * 1000 / kLpoHz : 0;
  if (ok) feed();
  return ok;
}

void feed() {
  if (!g_running) return;
  __disable_irq();
  WDOG3_CNT = kRefreshKey;
  __enable_irq();
}

bool running() { return g_running; }
uint32_t timeoutMs() { return g_timeout_ms; }

}  // namespace watchdog
