/*
 * hil_console: hil-testkit's development console (docs/workflow.md §8).
 *
 * A serial console on the board's console port, so PC tests can ask for state
 * and run test commands. Exists only with CONFIG_HIL_CONSOLE_ENABLE, which
 * cannot be set together with the project's release option (Kconfig:
 * HIL_RELEASE_BUILD). Without it every function here is a no-op and
 * hil_console_start() returns ESP_ERR_NOT_SUPPORTED, so callers need no #if.
 *
 * Reply format, one line per reply:
 *     T> <command> <payload>
 *     T> ERR <command> <reason>
 * The "T> " prefix lets a test pick replies out from log lines on the same port.
 *
 * Base commands:
 *     ver    T> ver app=<app version> idf=<IDF version> target=<chip> <project fields>
 *     stat   T> stat <key>=<value> ...   (all counters registered by the project)
 *     in     T> in <name> <press|release|off>   (input override, below)
 *            T> in list <name>=<mode> ...
 *     out    T> out <name>=<0|1> ...           (output observer, below)
 *
 * Usage:
 *     hil_console_add_ver(my_ver_fields, NULL);     // optional, before start
 *     hil_console_add_stat(my_counters, NULL);      // optional, before start
 *     hil_console_start();                          // after the app is up
 *     // project commands: esp_console_cmd_register() after start, reply with hil_reply()
 */
#pragma once

#include <stdbool.h>
#include <stdint.h>
#include "esp_err.h"

#ifdef __cplusplus
extern "C" {
#endif

/* Line builder passed to ver and stat providers. */
typedef struct hil_kv hil_kv_t;

/* Append key=value. Keys and values must not contain spaces or '='; a value's
 * spaces are written as '_'. Use a dotted prefix for per-instance values, for
 * example "peer1.rx_ok". */
void hil_kv_u32(hil_kv_t *kv, const char *key, uint32_t value);
void hil_kv_i32(hil_kv_t *kv, const char *key, int32_t value);
void hil_kv_str(hil_kv_t *kv, const char *key, const char *value);

typedef void (*hil_kv_fn_t)(hil_kv_t *kv, void *ctx);

/* Register a provider of extra `ver` fields or of `stat` counters. Up to 8 of
 * each, called in registration order. Call before hil_console_start(). */
esp_err_t hil_console_add_ver(hil_kv_fn_t fn, void *ctx);
esp_err_t hil_console_add_stat(hil_kv_fn_t fn, void *ctx);

/* Start the console task on the port ESP-IDF uses for its console (UART,
 * USB-Serial-JTAG or USB-CDC) and register ver and stat. Call once. */
esp_err_t hil_console_start(void);

/* ------------------------------------------------------------------ input override
 *
 * Lets a PC test press and release the project's digital inputs (buttons)
 * without bypassing the project's own input handling (docs/workflow.md §9).
 *
 * The project registers each input with a name of its choosing and an id it
 * can look the input up by (for example its GPIO number). Where it reads the
 * input, it passes the real "active" level through hil_input_apply(), which
 * returns the effective level:
 *     mode off      (default)  the real level
 *     mode press               active, whatever the pin says
 *     mode release             inactive, whatever the pin says
 * Everything after that (debounce, hold timing, state machines) is unchanged.
 *
 * The PC sets the mode with:  in <name> <press|release|off>
 * Without CONFIG_HIL_CONSOLE_ENABLE, registration does nothing and
 * hil_input_apply() returns the real level.
 */

/* Register an input. Up to 8; call before or after hil_console_start(). */
esp_err_t hil_input_register(const char *name, int id);

/* The effective active level of input ``id`` given its real active level. */
bool hil_input_apply(int id, bool real_active);

/* ------------------------------------------------------------------ output observer
 *
 * Lets a PC test see the level the firmware drives on its digital outputs
 * (LEDs), to check the logic that decides them (docs/workflow.md §9). It does
 * not check the output physically works: that stays a manual check.
 *
 * The project registers each output with a name and an id (for example its
 * GPIO number), and wherever it sets the output it also calls
 * hil_output_set(id, on). `out` prints the last level of every output, and 0
 * for one never set. Without CONFIG_HIL_CONSOLE_ENABLE both are no-ops.
 */

/* Register an output. Up to 16; call before or after hil_console_start(). */
esp_err_t hil_output_register(const char *name, int id);

/* Record the level just driven on output ``id``. Unregistered ids are ignored. */
void hil_output_set(int id, bool on);

/* One reply line: "T> " followed by the formatted text and a newline.
 * By convention the text starts with the command name. */
void hil_reply(const char *fmt, ...) __attribute__((format(printf, 1, 2)));

/* One error reply line: "T> ERR " followed by the formatted text. */
void hil_reply_err(const char *fmt, ...) __attribute__((format(printf, 1, 2)));

#ifdef __cplusplus
}
#endif
