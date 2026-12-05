#pragma once
#include "lvgl.h"
#include <stdbool.h>
#define PR_PAGE 4
void pr_start(void);
bool pr_ready(void);
const lv_font_t *pr_font(void);
void pr_query(const char *pinyin,unsigned page);
bool pr_result(char words[PR_PAGE][64],unsigned *count,unsigned *total,unsigned *consumed);
unsigned pr_generation(void);
