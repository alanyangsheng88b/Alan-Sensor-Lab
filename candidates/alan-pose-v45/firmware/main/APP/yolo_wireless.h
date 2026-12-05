#pragma once
#include <stdbool.h>
void yw_init(void);
void yw_poll(void); /* Only on the LVGL task. */
void yw_show_settings(void);
void sg_network_status(const char *text, bool online);

#include <stdint.h>
bool yw_control(const char *op,const char *name,uint32_t id);
void yw_relayout(void);
