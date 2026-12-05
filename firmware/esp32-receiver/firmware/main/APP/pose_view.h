#pragma once
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
/* All entry points run on the existing LVGL task. No Wi-Fi callback touches UI. */
void pv_create(void);
void pv_count(unsigned people);
void pv_network(const char *text, bool online);
/* Caller must verify HMAC, pinned source/session and count-channel freshness first. */
bool pv_receive(const uint8_t *packet, size_t n, uint32_t now_ms);
void pv_reset(void);
