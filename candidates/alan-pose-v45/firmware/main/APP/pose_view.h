#pragma once
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
/* All entry points run on the existing LVGL task. No Wi-Fi callback touches UI. */
void pv_create(void);
void pv_count(unsigned people);
void pv_network(const char *text, bool online);
/* DGP4 body17/hands42 atomic streams; legacy DGP3 body-only fallback.
 * Caller must verify HMAC, pinned source/session and count-channel freshness first. */
bool pv_receive(const uint8_t *packet, size_t n, uint32_t now_ms);
void pv_reset(void);

void pv_control_status(bool ok,const char *status);
void pv_names_clear(void);
void pv_name(uint32_t id,const char *name,uint32_t profile_id);
void pv_action(const char *label,const char *status);
void pv_learning(bool active);
void pv_rotate(void);
