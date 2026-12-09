#pragma once
#include <stdbool.h>
#include "esp_err.h"

typedef struct {
    const char *uri;
    const char *device_id;
    const char *password;
    const char *ca_pem;
    const char *command;
    bool (*apply)(double value);
    void (*safe)(void);
} alan_node_config_t;

/* Call after Wi-Fi and trusted time sync. Config strings and CA must remain valid.
 * Call poll/publish from a worker task, not an LVGL or hardware interrupt callback.
 * apply/safe callbacks must be nonblocking; safe must also be safe to call on startup.
 */
esp_err_t alan_node_start(const alan_node_config_t *cfg);
bool alan_node_publish(const char *signal,double value);
void alan_node_poll(void);
