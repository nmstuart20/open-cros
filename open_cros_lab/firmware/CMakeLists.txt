cmake_minimum_required(VERSION 3.20)
find_package(Zephyr REQUIRED HINTS $ENV{ZEPHYR_BASE})
project(cros_kit C)

# The part in Rust, for a Cortex-M55 with its vector unit.
set(CORE ${CMAKE_BINARY_DIR}/rust/thumbv8m.main-none-eabihf/release/libcros_kit.a)
if(CONFIG_KIT_B6)
  set(FEATURES --features b6)
elseif(CONFIG_KIT_B8 AND CONFIG_KIT_EMULATED)
  set(FEATURES --features b8,software-unit)
elseif(CONFIG_KIT_B8)
  set(FEATURES --features b8)
endif()
add_custom_target(core
  COMMAND ${CMAKE_COMMAND} -E env "RUSTFLAGS=-Ctarget-cpu=cortex-m55 --emit=asm"
    cargo rustc --locked --release --package cros-kit --lib --crate-type staticlib
    --target thumbv8m.main-none-eabihf --target-dir ${CMAKE_BINARY_DIR}/rust ${FEATURES}
  COMMAND ${CMAKE_CURRENT_SOURCE_DIR}/check_rust.sh
    ${CMAKE_BINARY_DIR}/rust/thumbv8m.main-none-eabihf/release/deps
  WORKING_DIRECTORY ${CMAKE_CURRENT_SOURCE_DIR}/..
  BYPRODUCTS ${CORE}
  USES_TERMINAL)
add_dependencies(app core)
target_link_libraries(app PUBLIC ${CORE})

target_sources(app PRIVATE src/main.c)
if(CONFIG_KIT_EMULATED)
  target_sources(app PRIVATE src/audio_emulated.c)
  zephyr_linker_sources(SECTIONS src/emulated.ld)
else()
  target_sources(app PRIVATE src/audio.c src/codec.c)
  if(CONFIG_KIT_B8)
    # Written by python/npu.py.
    set(STEP ${CMAKE_CURRENT_SOURCE_DIR}/../cache/npu/u55/kit)
    target_include_directories(app PRIVATE ${STEP})
    target_compile_definitions(app PRIVATE STEP="${STEP}")
    target_sources(app PRIVATE src/unit.c)
  endif()
endif()
