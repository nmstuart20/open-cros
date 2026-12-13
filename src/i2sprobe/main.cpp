// Temporary diagnostic firmware: raw 32-bit I2S2 words, no Audio library DMA.
//
// Configures SAI2 exactly as AudioInputI2S2 does (same clocks, same frame
// format), then polls the receive FIFO and prints whole frames so we can see
// where each mic's bits land in the left and right words. Repeats with the
// clock pins (3 = WS, 4 = BCLK) driven progressively softer, to test whether
// edge ringing on the breadboard wiring is upsetting the right-slot mic.
//
// Flash: pio run -e i2sprobe -t upload   Monitor: pio device monitor -e i2sprobe
#include <Arduino.h>
#include <Audio.h>

namespace {

// config_i2s() is protected; a derived class can call it without ever
// constructing an AudioOutputI2S2 (which would start output DMA).
struct I2s2Config : public AudioOutputI2S2 {
  static void run() { config_i2s(); }
};

constexpr int kFrames = 32;   // captured per test
constexpr int kPrintFrames = 10;  // printed per test
uint32_t g_default_pad3 = 0;
uint32_t g_default_pad4 = 0;
uint32_t g_words[kFrames * 2];

uint32_t fifoCount() {
  const uint32_t rfr = I2S2_RFR0;
  return ((rfr >> 16) - rfr) & 0x3F;  // write pointer - read pointer
}

void stopReceiver() {
  I2S2_RCSR &= ~I2S_RCSR_RE;
  while (I2S2_RCSR & I2S_RCSR_RE) {
  }
}

// Starts the receiver with an empty FIFO so the first word is a left word,
// captures kFrames frames, and returns the RCSR flags seen.
uint32_t capture(bool sample_rising) {
  stopReceiver();
  if (sample_rising) {
    I2S2_RCR2 |= I2S_RCR2_BCP;   // library default
  } else {
    I2S2_RCR2 &= ~I2S_RCR2_BCP;  // other edge
  }
  // Clear sticky error flags (write 1 to clear), reset FIFO, enable.
  I2S2_RCSR = I2S_RCSR_FR | I2S_RCSR_FEF | I2S_RCSR_SEF | I2S_RCSR_WSF;
  I2S2_RCSR = I2S_RCSR_RE | I2S_RCSR_BCE;

  __disable_irq();
  int n = 0;
  const uint32_t start = ARM_DWT_CYCCNT;
  while (n < kFrames * 2) {
    if (fifoCount() > 0) {
      g_words[n++] = I2S2_RDR0;
    } else if (ARM_DWT_CYCCNT - start > F_CPU_ACTUAL / 10) {
      break;  // 100 ms timeout: no data arriving
    }
  }
  const uint32_t flags = I2S2_RCSR;
  __enable_irq();
  stopReceiver();
  if (n < kFrames * 2) {
    for (int i = n; i < kFrames * 2; ++i) g_words[i] = 0xDEADDEAD;
  }
  return flags;
}

// Most common value of (word >> shift) among the left or right words, and
// how many words share it. A locked mic varies only in its low bits, so its
// top 12 bits repeat; a mic that keeps losing lock does not.
int consistency(int slot, int shift) {
  int best = 0;
  for (int i = 0; i < kFrames; ++i) {
    const uint32_t v = g_words[2 * i + slot] >> shift;
    int n = 0;
    for (int j = 0; j < kFrames; ++j) n += (g_words[2 * j + slot] >> shift) == v;
    if (n > best) best = n;
  }
  return best;
}

// Clock pins 3 (WS) and 4 (BCLK): pad drive strength and speed.
void setClockPads(uint32_t pad) {
  CORE_PIN3_PADCONFIG = pad;
  CORE_PIN4_PADCONFIG = pad;
  delay(20);  // let the mics re-settle on the new edges before capturing
}

void printCapture(const char* title, bool sample_rising) {
  const uint32_t flags = capture(sample_rising);
  Serial.printf("--- %s | pad %05lX | L top-4 consistent %d/%d | R top-12 "
                "consistent %d/%d%s%s ---\n",
                title, static_cast<unsigned long>(CORE_PIN4_PADCONFIG),
                consistency(0, 28), kFrames, consistency(1, 20), kFrames,
                (flags & I2S_RCSR_FEF) ? " FIFO-OVERRUN" : "",
                (flags & I2S_RCSR_SEF) ? " SYNC-ERROR" : "");
  for (int f = 0; f < kPrintFrames; ++f) {
    const uint32_t l = g_words[2 * f];
    const uint32_t r = g_words[2 * f + 1];
    Serial.printf("  %2d  L %08lX  R %08lX\n", f, static_cast<unsigned long>(l),
                  static_cast<unsigned long>(r));
  }
}

}  // namespace

void setup() {
  Serial.begin(115200);
  ARM_DEMCR |= ARM_DEMCR_TRCENA;
  ARM_DWT_CTRL |= ARM_DWT_CTRL_CYCCNTENA;

  I2s2Config::run();                  // clocks + frame format, as the library
  CORE_PIN5_CONFIG = 2;               // pin 5 = SAI2_RX_DATA0
  IOMUXC_SAI2_RX_DATA0_SELECT_INPUT = 0;
  I2S2_TCSR |= I2S_TCSR_TE | I2S_TCSR_BCE;  // transmitter drives BCLK/WS
  g_default_pad3 = CORE_PIN3_PADCONFIG;
  g_default_pad4 = CORE_PIN4_PADCONFIG;
}

void loop() {
  static uint32_t last = 0;
  if (!Serial || millis() - last < 3000) return;
  last = millis();
  Serial.println();
  Serial.println("=== I2S2 raw probe: 32-bit words, MSB first ===");
  CORE_PIN3_PADCONFIG = g_default_pad3;
  CORE_PIN4_PADCONFIG = g_default_pad4;
  printCapture("A: default clock pins", true);
  // Weaker drive, slowest speed, slow slew: softer edges, less ringing.
  setClockPads(IOMUXC_PAD_DSE(4) | IOMUXC_PAD_SPEED(0));
  printCapture("C: drive 4/7, slow", true);
  setClockPads(IOMUXC_PAD_DSE(2) | IOMUXC_PAD_SPEED(0));
  printCapture("D: drive 2/7, slow", true);
  setClockPads(IOMUXC_PAD_DSE(1) | IOMUXC_PAD_SPEED(0));
  printCapture("E: drive 1/7, slow (weakest)", true);
  CORE_PIN3_PADCONFIG = g_default_pad3;
  CORE_PIN4_PADCONFIG = g_default_pad4;
}
