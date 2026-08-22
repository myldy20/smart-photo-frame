#pragma once

// Copy this file to config.h. config.h is gitignored.
#define WIFI_SSID "YOUR_WIFI_SSID"
#define WIFI_PASSWORD "YOUR_WIFI_PASSWORD"
#define SERVER_BASE "http://192.168.1.100:8765"

// POSIX TZ string used by configTzTime(). Examples:
//   UTC:       "UTC0"
//   Moscow:    "MSK-3"
//   Berlin:    "CET-1CEST,M3.5.0,M10.5.0/3"
#define FRAME_TZ "UTC0"

#define NIGHT_HOUR 3
#define NIGHT_MINUTE 0

// Calibrate against a multimeter for your board/divider.
#define BAT_CAL 1.0000f

// Set to 120 while testing timer wake, then back to 0 for nightly scheduling.
#define DEBUG_TIMER_SECONDS 0
