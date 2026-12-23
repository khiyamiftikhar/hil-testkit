# hil_console

hil-testkit's development console for ESP-IDF (`docs/workflow.md` §8). Development builds only.

## Add it to a project

`main/idf_component.yml`:

```yaml
dependencies:
  hil_console:
    git: https://github.com/khiyamiftikhar/hil-testkit.git
    path: esp-idf/components/hil_console
    version: v0.4.0
```

The project's release option must select `HIL_RELEASE_BUILD`:

```
config MY_RELEASE_IMAGE
    bool "Release image"
    select HIL_RELEASE_BUILD
```

Enable it in development builds (`sdkconfig.defaults`): `CONFIG_HIL_CONSOLE_ENABLE=y`.

## Use

```c
#include "hil_console.h"

static void counters(hil_kv_t *kv, void *ctx)
{
    hil_kv_u32(kv, "peer1.rx_ok", get_rx_ok(1));
}

void app_main(void)
{
    /* ... start the application ... */
    hil_console_add_ver(my_ver_fields, NULL);   /* optional */
    hil_console_add_stat(counters, NULL);
    hil_console_start();
}
```

## Input override

Let the PC press the project's buttons (workflow §9):

```c
hil_input_register("talk", TALK_GPIO);            /* once: a name and an id */

/* where the project reads the pin: */
bool active = (gpio_get_level(TALK_GPIO) == 0);
active = hil_input_apply(TALK_GPIO, active);       /* effective level */
```

The PC then sends `in talk press`, `in talk release` or `in talk off` (back to the real pin). Debounce and everything after the effective level are unchanged.

## Output observer

Let the PC see what the firmware drives on its LEDs:

```c
hil_output_register("spk_led", SPK_LED_GPIO);     /* once */

gpio_set_level(SPK_LED_GPIO, on);
hil_output_set(SPK_LED_GPIO, on);                  /* wherever it is driven */
```

`out` replies `T> out spk_led=1 ...`.

Replies: `T> ver app=... idf=... target=... <project fields>`, `T> stat <key>=<value> ...`, `T> in <name> <mode>`, errors `T> ERR <command> <reason>`.

The console uses the port ESP-IDF's console is on (`CONFIG_ESP_CONSOLE_UART_*`, `CONFIG_ESP_CONSOLE_USB_SERIAL_JTAG`, `CONFIG_ESP_CONSOLE_USB_CDC`). Its prompt `hil>` appears in the log; log lines printed while it waits can follow the prompt on the same line.
