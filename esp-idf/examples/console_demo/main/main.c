/* console_demo: how a project uses hil_console. */
#include <inttypes.h>
#include "esp_log.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "hil_console.h"

static uint32_t s_ticks;

static void ver_fields(hil_kv_t *kv, void *ctx)
{
    (void)ctx;
    hil_kv_str(kv, "role", "demo");
}

static void counters(hil_kv_t *kv, void *ctx)
{
    (void)ctx;
    hil_kv_u32(kv, "ticks", s_ticks);
    hil_kv_u32(kv, "uptime_s", (uint32_t)(esp_timer_get_time() / 1000000));
}

void app_main(void)
{
    hil_console_add_ver(ver_fields, NULL);
    hil_console_add_stat(counters, NULL);
    esp_err_t err = hil_console_start();
    ESP_LOGI("demo", "hil_console_start: %s", esp_err_to_name(err));
    for (;;) {
        s_ticks++;
        if (s_ticks % 10 == 0) {
            ESP_LOGI("demo", "alive %" PRIu32, s_ticks);
        }
        vTaskDelay(pdMS_TO_TICKS(1000));
    }
}
