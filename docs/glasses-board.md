# Draft schematic plan: the board inside the glasses

December 24, 2026. **A draft to design from, not a finished schematic. Nothing here has been built or tested.** It prepares step 5 of [GLASSES.md](../GLASSES.md), and runs alongside the work with the DK-E8 kit.

**Rule for this board:** draw it now, but don't order it until the [checks on the kit](#what-has-to-wait) are done.

**Decided December 24:** the radio, the camera and USB data are on the first board. Each has its own power switch or reset and is off at start, so the sound path can be brought up alone.

Labels: **confirmed** means read in a datasheet, **proposed** means a choice that can still change, **assumed** means not checked.

## What we know already

| Finding | Consequence |
|---|---|
| The larger E4 package (FBGA194) is 10 × 10 mm. The arm's front section is about 10 mm high on the *outside* | It can't fit. The glasses need the small package, WLCSP216, 6.8 × 5.6 × 0.5 mm |
| The kit carries an E8 in the larger package. All 136 configurable pins have the same functions on the E8 and the E4, in both packages | The pin choices below can be tried on the kit. The board layout doesn't carry over |
| The E8 has two extra application cores. With those off, its datasheet gives the same 18 mA for the main core as the E4's | Power measured on the kit counts for the E4 **only with those cores off**. They alone add tens of mA |
| Alif warns that WLCSP216 may need blind or buried vias, via-in-pad or laser-drilled holes | Get a quote for board and assembly before starting the layout |
| The E4 has no radio | A radio is a second processor, with its own firmware |
| The E4's main core alone draws about 18 mA at 3.3 V running a standard benchmark at 400 MHz, about 59 mW | That is already twice the 30 mW that 14 hours on 120 mAh allows |

## Block diagram

```mermaid
flowchart LR
  subgraph left["Left arm"]
    BAT["Battery with its own<br/>protection circuit + thermistor"]
    ML["2 microphones"]
  end
  subgraph center["Above the nose"]
    MC["1 microphone"]
  end
  subgraph corner["Right front corner"]
    CAM["Camera + recording light"]
  end
  subgraph right["Right arm"]
    USB["USB-C"] -->|5 V| CHG["Charger with power path"]
    USB <-->|"USB data"| E4
    CHG -->|"SYS, about 3.0 to 4.5 V"| E4["Alif E4"]
    CHG -->|SYS| BUCK["1.8 V converter"]
    CHG -->|SYS| AMP["Speaker amplifier"]
    CHG -->|SYS| SUP["Reset supervisor"]
    BUCK -->|"1.8 V"| E4
    SUP -->|POR_N| E4
    E4 -->|I2S| AMP
    E4 -->|enable| SW["Mute switch"]
    SW -->|"SD_MODE, pulled low"| AMP
    AMP --> R["Series resistors"] --> SPK["Speaker"]
    MR["2 microphones"] -->|PDM 0| E4
    IMU["Motion sensor + compass"] -->|I2C| E4
    RAD["Bluetooth module"] <-->|UART| E4
    BUCK -->|"1.8 V"| RAD
    CHG -->|SYS| LDO["Switched supplies:<br/>3.3 V USB, 2.7 V and 1.2 V camera"]
    LDO -->|"3.3 V"| E4
    PADS["Programming pads"] --- E4
  end
  BAT --- CHG
  ML -->|PDM 1| E4
  MC -->|PDM 2| E4
  CAM -->|"MIPI CSI"| E4
  LDO --> CAM
```

The board goes in the **right** arm, because the speaker we keep, the USB opening and the button are there. The battery stays in the left arm.

## Candidate parts

| Function | Candidate | Why | Status |
|---|---|---|---|
| Processor | Alif AE402FA0E5597BE0 (WLCSP216) | Camera input and all three neural units | Confirmed in the datasheet. Price and stock unknown |
| Microphones, 5 | Infineon IM72D128V01 | Same part as the first wearable | Confirmed: 1.62 to 3.6 V, about 1 mA each at 3.072 MHz |
| Charger | TI BQ25180, 1.6 × 1.1 mm | Runs the glasses and charges at once, reads the thermistor. Starts at 4.2 V and only 10 mA, which is safe if the firmware fails | Proposed |
| 1.8 V converter | TI TPS62840, 0.97 × 1.47 mm | 60 nA idle current, 1.8 to 6.5 V in | Proposed |
| Reset supervisor | ST STM1061N, open-drain, about 2.9 V version | Alif recommends the 1.7 V version of this part. See below for why ours is higher | Family confirmed, availability of 2.9 V not checked |
| Speaker amplifier | Analog Devices MAX98357A, 1.35 × 1.44 mm | I2S in, no setup needed, off by default, lowest gain 3 dB | Proposed. Draws 2.4 mA idle, about 9 mW |
| Motion sensor | Bosch BMI323 | Appears on an earlier Alif kit's schematic, so a wiring example exists | Proposed |
| Radio | KAGA FEI ES4L15BA1, 3.25 × 8.55 × 1 mm | Bluetooth LE module with antenna, around Nordic's nRF54L15. Runs from 1.8 V. The maker states FCC approval | Proposed. DigiKey gives 15 weeks lead time. Backup: Ezurio BL54L15µ, 6.3 × 7.9 mm |
| Camera | onsemi ARX3A0, 560 × 560, black and white | Alif's own earlier kits use it. The module on their schematic has a 5 × 5 × 2.5 mm head and sees 66° | Proposed. Where to buy the module not checked |
| 3.3 V, 2.7 V and 1.2 V supplies | three TI TLV755P, 1 × 1 mm | Up to 5.5 V in, and they pull their output to ground when off | Proposed. Versions for these voltages not checked |
| USB-C socket and surge protection | not chosen | Alif uses Würth 82400102 for protection, which may be too big here | Open |
| Compass | not chosen | Wanted for choosing the target (SPEC, open question 4). The speaker's magnet may disturb it | Open |
| Crystals | 38.4 MHz and 32.768 kHz, both 6 pF | Alif's values. No loading capacitors needed | Confirmed |
| Core inductor | Murata DFE252012F-2R2M=P2, 2.2 µH | Alif's preferred part | Confirmed |

**Don't use the TI TPS3839G18 as supervisor.** It can trip as low as 1.628 V, and the E4 may be damaged below 1.65 V without a reset. Its output is also push-pull, and Alif asks for open-drain.

## Power

**Proposed: feed the E4's main supplies straight from SYS, and make 1.8 V only for the I/O, microphones and sensors.**

| Rail | Source | Feeds |
|---|---|---|
| SYS, about 3.0 to 4.5 V | Charger | E4 `VDD_BATT`, `VDD_MAIN`, `VDD_BUCK`; amplifier; 1.8 V converter; supervisor; the switched supplies below |
| 1V8 | TPS62840 | E4 `VDD_IO_1V8`, microphones, sensors, radio, camera I/O, all pull-ups |
| 3.3 V, only with USB plugged in | Switched supply from SYS | E4 `VDD_USB_3V3` |
| 2.7 V and 1.2 V, only while the camera is on | Switched supplies, from SYS and 1V8 | Camera |
| 0.8 V | Made inside the E4 | E4 only |

Why not run everything from 1.8 V, which Alif also shows: with its recommended supervisor, that rail may never fall below 1.78 V. The TPS62840 is accurate to 1.5%, so its 1.8 V can be 1.773 V. The next step, 1.9 V, can exceed the E4's 1.9 V limit for that arrangement.

Rules from the E4 datasheet and [layout guide](https://alifsemi.com/download/AAPN0039). **Breaking most of these can damage the chip:**

- [ ] `VDD_BATT` rises first or together with the others, and falls last or together
- [ ] Every supply rises steadily, in 10 µs to 1 ms. **Check SYS with an oscilloscope,** also when the battery or USB is plugged in
- [ ] An open-drain supervisor on SYS holds `POR_N` low. At about 2.9 V it resets the chip while 1V8 is still good, and that also mutes the amplifier
- [ ] SYS stays at or below 4.8 V. The charger's default is 4.5 V. **Firmware must never select 4.9 V or pass-through**
- [ ] No signal reaches an E4 pin while the E4 is off, including from a programming cable
- [ ] Whatever drives an E4 I/O pin runs from the same 1V8 as `VDD_IO_1V8`. So the microphones don't use the E4's own 1.8 V output
- [ ] No current-sense resistor in series with an E4 supply. Measure with a removable link instead
- [ ] `VREG_AON`: 1 kΩ in series with 1 µF. `VREG_DIG_1V8`: 1 µF
- [ ] `VDD_USB_3V3` comes up after SYS, never before. So its supply runs from SYS, not from the USB cable, and the E4 switches it on
- [ ] `VREG_MIPI_1V8` to `VDD_MIPI_1V8`, with 1 µF and 100 nF. `VREG_MIPI_0V8`: 100 nF
- [ ] `VDD_IO_FLEX` stays unconnected
- [ ] Ball B1 (reserved for factory tests) to ground

### Power budget

| Part | Power | Basis |
|---|---|---|
| E4, main core only | about 59 mW | Datasheet, benchmark at 400 MHz. **B6 will differ** |
| Five microphones at 3.072 MHz | about 9 mW | Datasheet, typical |
| Amplifier, without sound | about 9 mW | Datasheet, at 3.7 V |
| **Total for sound** | **about 77 mW** | Without converter losses, sound and sensors |
| Camera at 30 pictures a second | up to 19 mW more | Distributor's figure, for the camera chip alone. Processing the pictures comes on top |
| Radio | not known | Small if it only holds a connection. Measure it |

The sound part alone gives about 5.7 hours from the original 0.44 Wh. Fourteen hours would take about 290 mAh, or much less power. The biggest lever is the E4's smaller core: about 7 mW at 76.8 MHz. B6 is unlikely to run there as it is, because it needs about 128 million instructions a second and that core stops at 160 MHz. Its network would have to move to a neural unit.

## Microphones

Each PDM input on the E4 takes two microphones and has its own clock output, which matches our layout:

| Pair | Clock | Data | WLCSP balls |
|---|---|---|---|
| Right front, right rear | P0_5 (`PDM_C0_A`) | P0_4 (`PDM_D0_A`) | T3, T5 |
| Left front, left rear | P0_7 (`PDM_C1_A`) | P0_6 (`PDM_D1_A`) | T1, U2 |
| Center | P6_7 (`PDM_C2_A`) | P5_0 (`PDM_D2_A`) | D11, C4 |

- In each pair, one microphone has its L/R pin at ground and the other at 1V8. The center one goes to ground.
- 100 nF and 1 µF at each microphone, and about 100 Ω in series with each data line.
- A footprint for a series resistor at each clock output, starting at 0 Ω. Clock edges must stay within 13 ns at the microphone, and slow or ringing edges already caused trouble on the bench rig.
- Three clocks replace the single shared one planned for the pouch cable. Whether the three stay lined up has to be checked on the kit.

### Wires through the frame

| Crossing | Wires | Count |
|---|---|---|
| Right hinge, sound and battery | Left pair (2), center (2), 1V8, ground, battery +, battery −, thermistor | 9 |
| Right hinge, camera | Picture data and its clock (4), camera clock, control (2), reset, three supplies, three grounds | 14 |
| **Right hinge, total** | | **23** |
| Left hinge | Left pair (2), 1V8, ground, battery +, battery −, thermistor | 7 |

**The camera is what makes this hinge hard.** Twenty-three loose wires won't fit, so the crossing becomes a custom flexible circuit. In one layer at 0.3 mm spacing it would be about 7 mm wide, most of the arm's height. The picture pairs also need a controlled 100 Ω, and the hinge bends them every day.

The camera sits in the right front corner so that it crosses only one hinge. If the crossing fails, sound comes first: leave the camera's flexible circuit out and keep its connector on the board.

Battery − and microphone ground are separate wires that meet only at the board, so that the supply current doesn't add noise.

## Sound output and mute

This part decides whether the board can be safe. It follows [safety.md](safety.md).

| Signal | Pin | Ball |
|---|---|---|
| I2S data | P8_2 (`I2S2_SDO_A`) | A14 |
| I2S bit clock | P8_3 (`I2S2_SCLK_A`) | C14 |
| I2S word select | P8_4 (`I2S2_WS_A`) | G12 |
| Amplifier enable | any free 1.8 V pin | not chosen |

- **Off unless told otherwise.** The amplifier has a 100 kΩ pull-down on `SD_MODE`, and low means off. Add 10 kΩ of our own, so that a reset, a crash or a broken trace leaves it silent.
- **The mute switch is hardware.** It sits in series with the enable line, so it works even if the firmware hangs.
- **The watchdog resets the whole chip,** which releases the enable pin. The state of the pins during reset isn't in the datasheet: measure it on the kit.
- **Lowest gain:** `GAIN_SLOT` to the supply through 100 kΩ, for 3 dB.
- **The hardware limit comes from resistors.** At full scale the amplifier would still put out about 1.8 V RMS, probably far too much this close to the ear. Series resistors in **both** speaker wires bring it to at most 90 dB SPL. Their value has to come from a measurement with the real speaker.
- **Neither speaker wire may touch ground.** The output is bridged.
- **Muted while USB is plugged in,** in firmware, for charging and for data. Don't wear the glasses on a cable.
- **The radio can't unmute.** A phone may mute, or change the volume inside the limits. Unmuting takes the switch on the glasses, and losing the connection changes nothing.

The I2S0 pins on port 4 are avoided on purpose: `P4_4` is also the debugger's clock.

## USB data

| Signal | Ball | Connection |
|---|---|---|
| `USB_DP`, `USB_DM` | AC14, AB13 | To the socket through surge protection. A 90 Ω pair of equal length |
| `USB_VBUS` | AB11 | Senses the cable. **Direct or through a divider: open,** see below |
| `USB_REXT` | AD11 | 200 Ω, 1%, to ground |
| `USB_IO_ID` | AA12 | Unconnected, which makes the E4 the device |
| `VDD_USB_3V3` | AC12 | 3.3 V supply, 1 µF |

- The socket needs 5.1 kΩ from each CC pin to ground, or a USB-C charger gives no power.
- **`USB_VBUS`:** the E4 layout guide allows up to 5.25 V directly. Alif's earlier kit used 20 kΩ and 10 kΩ as a divider. Copy the DK-E8.
- **What it's for:** raw sound from all five microphones is 1.28 Mbit/s, easy for USB. Firmware can also be loaded over it once a loader is written, but the first load always needs `SEUART`.
- **USB alone doesn't allow recording in the field.** An hour of five microphones is about 576 MB, and the board has nowhere to keep it. That needs a memory chip or card, or the first wearable and its pouch.

## Radio

| Signal | E4 pin | Ball |
|---|---|---|
| Data to the E4 | P1_0 (`UART2_RX_A`) | R4 |
| Data to the radio | P1_1 (`UART2_TX_A`) | P5 |
| Flow control | P6_2 (`UART2_CTS_A`), P6_3 (`UART2_RTS_A`) | C8, F9 |
| Radio reset | any free 1.8 V pin | not chosen |

- **What it's for:** settings, battery level, status, and choosing programs from a phone. **Never the sound path.** Bluetooth audio is far slower than our 5 ms limit. Raw sound from five microphones is also too much for it.
- Power it from the same 1V8 as the E4, held in reset at start.
- It has its own firmware, so it needs its own two debug pads, reset, and ground.
- **The antenna needs an end of the board** with no copper, battery or flexible circuit next to it. The maker's drawing gives the exact area. Hair and skin weaken it, so expect short range and test it on a head.
- Keep it away from the speaker wires and microphone lines. Its bursts can be heard as buzzing.

## Camera

| Signal | Ball | Note |
|---|---|---|
| `MIPICSI_C_P`, `MIPICSI_C_N` | W8, Y7 | Clock pair |
| `MIPICSI_0_P`, `MIPICSI_0_N` | AC8, AA8 | Data pair |
| `MIPICSI_1_P`, `MIPICSI_1_N` | AD7, AB7 | Second data pair, unused. The camera can work with one |
| `MIPI_REXT` | V9 | 200 Ω, 1%, to ground |
| Camera clock | P7 | P0_3 (`CAM_XVCLK_A`) |
| Control | D7, B7 | P5_6 (`I2C2_SCL_C`), P5_7 (`I2C2_SDA_C`). Its own bus, so a camera that hangs can't block the charger |
| Reset, supply switch | not chosen | Any free 1.8 V pins, both pulled low |

- **Power-up order,** from the notes on Alif's schematic: reset low, 1.8 V, then after 1 to 500 ms 1.2 V and 2.7 V, then the clock, and after another 1 to 500 ms release reset.
- **The recording light is wired to the camera's 2.7 V supply,** not to the E4. Whenever the camera has power, the light is on, and no firmware can change that.
- Pairs are 100 Ω, and matched in length to 0.4 mm on Alif's board.
- One data pair is enough: 560 × 560 at 30 pictures a second is about 94 Mbit/s. Alif's example code may expect two pairs. Try one on the kit first.
- **What the camera should do is still undecided.** 66° and black and white suit finding who is talking in front of you, but not to the side. If the use changes, the camera changes. So use a connector, not a soldered camera.

## Programming and debugging

Without these the board can't be started or repaired, so they are pads or a small connector on the first board:

| Signal | Ball | Note |
|---|---|---|
| `SEUART_TX`, `SEUART_RX` | E4, F5 | Loads firmware. 1.8 V only. 100 kΩ pull-up on RX |
| `JTAG_TCK`, `JTAG_TMS` (P4_4, P4_5) | G6, K7 | Debugger |
| `NSRST`, `POR_N` | H5, N8 | Pull-ups of 20 kΩ and 100 kΩ to 1V8 |
| 1V8, SYS, ground | | Test points |

The programming adapter must stay disconnected, or be powered from our 1V8, until the board is on.

The radio's debug pads come on top of these. Sensors and charger share one I2C bus: P3_7 (`I2C1_SCL_B`, Y15) and P3_6 (`I2C1_SDA_B`, AA16), with pull-ups to 1V8.

## Space

The biggest parts, against at most 45 × 10 mm in the right arm's front section, measured outside:

| Part | About |
|---|---|
| E4 | 7 × 6 mm |
| Radio module, without its clear area | 3.3 × 8.6 mm |
| USB-C socket | 9 × 7 mm, typical |
| Camera connector on the module in Alif's schematic | 9 × 4.5 mm |

These four alone cover about 170 mm², over a third of one side at its outside size. Both sides will be needed, and it may still not fit. If so, in this order: a smaller camera connector, charging contacts instead of a USB-C socket, then a second small board in the rear section.

## Left out of the first board

| Item | Why |
|---|---|
| External memory | The E4's 5.5 MB is far more than the networks need today. Field recordings would need it, see USB data |

## What has to wait

**For the kit** (step 2 of GLASSES.md):

| Question | What it decides |
|---|---|
| Does B6 fit on the main core, or does its network move to a neural unit? | Core, power, and which microphone pins. The smaller core has its own PDM inputs on **other** pins |
| How much power does B6 really draw, with the E8's application cores off? | Battery, and whether the converter is worth its space |
| Do five microphones on three clocks stay lined up, also with the I2S output? | The microphone pin table |
| How long is the delay from microphone to speaker? | Amplifier. Its own delay isn't given clearly in the datasheet |
| What do the pins do during reset? | The mute circuit |
| Does the camera work with one data pair? | Wires through the hinge |
| Does running the camera disturb the sound, or its timing? | Whether both can run at once |

**For the open glasses** (step 1): inside height and depth of the right arm, room for wires at both hinges, resistance of the speaker, place of the button, whether a USB-C socket fits, and whether a 5 × 5 × 2.5 mm camera fits in the right front corner.

**For a supplier:** price and minimum order of the E4 in WLCSP216, and a quote for a board with 0.4 mm class pitch.

## Order of work

1. **Now:** draw the power, charger, amplifier, mute, microphone, USB, radio and camera sheets in KiCad. Alif offers [symbols and footprints](https://alifsemi.com/support/application-notes-user-guides/view-all/).
2. **First board to order: an add-on for the kit, without an E4.** Charger, converter, supervisor, amplifier with mute and resistors, radio, and microphone connectors, with room to probe. It tests the riskiest analog parts cheaply. The kit already has USB and camera connectors, so try those on the kit itself. Signals to the kit must use the **kit's** 1.8 V.
3. **When the kit's answers are in:** draw the E4 sheet, and fix the pins.
4. **When the arm is measured:** board outline, then layout, following AAPN0039.
5. **Before ordering:** compare every E4 pin with the datasheet a second time, and go through the power rules above one by one.

## Sources

- [Alif E4 datasheet, v1.3](https://alifsemi.com/download/ADTS0015): pins (4.2, 4.3), supplies (5.2), power (Table 5-5), packages (6.2), part numbers (7)
- [Alif E8 datasheet, v1.3](https://alifsemi.com/download/ADTS0013), for the kit's chip: compared pin by pin with the E4
- [Alif layout guide AAPN0039, v1.0](https://alifsemi.com/download/AAPN0039): supplies (4), reset (5), crystals (6), SEUART (8)
- [Alif's earlier Ensemble kit, schematic 220-00301 E](https://alifsemi.com/download/SCHEM0004): USB (sheets 2 and 4), camera (sheet 9). An older kit for older chips, so check it against the DK-E8
- [DK-E8 user guide, v1.3](https://alifsemi.com/download/AUGD0023)
- [Infineon IM72D128 datasheet](https://www.infineon.com/assets/row/public/documents/24/49/infineon-im72d128-datasheet-en.pdf)
- [TI BQ25180](https://www.ti.com/lit/ds/symlink/bq25180.pdf), [TI TPS62840](https://www.ti.com/lit/ds/symlink/tps62840.pdf), [TI TPS3839](https://www.ti.com/lit/ds/symlink/tps3839.pdf), [ST STM1061](https://www.st.com/resource/en/datasheet/stm1061.pdf), [MAX98357A](https://www.analog.com/en/products/max98357a), [TI TLV755P](https://www.ti.com/lit/ds/symlink/tlv755p.pdf)
- Radio: [KAGA FEI ES4L15BA1](https://www.kagafei.com/jp/products/wireless-modules/bluetooth/File/__icsFiles/afieldfile/2026/01/16/KFEI_BLE_ES4L15BA1_Onepaper_V1_2JE_20250626.pdf), [at DigiKey](https://www.digikey.com/en/products/detail/ramxeed/ES4L15BA1/29479816). Read through search results only
- Camera: [onsemi ARX3A0](https://www.onsemi.com/products/sensors/image-sensors/arx3a0), [power figures at Avnet](https://my.avnet.com/silica/products/new-products/npi/onsemi/arx3a0/). Read through search results only

Not read: the DK-E8 kit's own schematic. [Mouser's copy](https://www.mouser.lt/pdfDocs/AlifEnsemble-E8-Dev-Kit-Schematics.pdf) refuses automated downloads, so open it in a browser and compare its power and audio sheets with this plan.
