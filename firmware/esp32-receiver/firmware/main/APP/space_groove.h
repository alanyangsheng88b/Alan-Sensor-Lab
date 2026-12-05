#pragma once
#include <stdint.h>
#include <stdbool.h>
typedef struct { unsigned people, avg_stay_s; const char *activity, *atmosphere; bool simulated; } sg_space_state_t;
typedef struct { unsigned bpm; bool playing, fx; unsigned style; bool steps[16]; } sg_music_state_t;
void sg_create(void);
/* Call on LVGL task only. Strings copied into labels immediately. */
void sg_apply_space(const sg_space_state_t *state);
const sg_music_state_t *sg_music_state(void);
/* Override to enqueue outgoing state; do not block the UI task. */
void sg_on_music_change(const sg_music_state_t *state);
