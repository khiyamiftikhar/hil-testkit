/* console_demo: how a project uses hil_console. */
#include <inttypes.h>
#include <stdbool.h>
#include "esp_log.h"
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
    hil_kv_u32(kv, "uptime_ticks", (uint32_t)xTaskGetTickCount());
}

void app_main(void)
{
    hil_console_add_ver(ver_fields, NULL);
    hil_console_add_stat(counters, NULL);
    hil_input_register("btn", 0);      /* a button the demo "reads" as id 0 */
    hil_output_register("led", 1);     /* an LED the demo "drives" as id 1 */
    esp_err_t err = hil_console_start();
    ESP_LOGI("demo", "hil_console_start: %s", esp_err_to_name(err));
    bool was = false;
    for (;;) {
        /* A real project reads its pin here; the demo's pin is never pressed. */
        const bool now = hil_input_apply(0, false);
        if (now != was) {
            ESP_LOGI("demo", "btn %s", now ? "pressed" : "released");
            was = now;
        }
        hil_output_set(1, now);        /* the LED follows the button */
        s_ticks++;
        if (s_ticks % 100 == 0) {
            ESP_LOGI("demo", "alive %" PRIu32, s_ticks);
        }
        vTaskDelay(pdMS_TO_TICKS(100));
    }
}
