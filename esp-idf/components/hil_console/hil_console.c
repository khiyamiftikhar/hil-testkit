#include "hil_console.h"

#include <stdarg.h>
#include <stdbool.h>
#include <stdio.h>
#include <string.h>

#include "sdkconfig.h"

#if CONFIG_HIL_CONSOLE_ENABLE && CONFIG_HIL_RELEASE_BUILD
#error "hil_console: the development console cannot be built into a release image"
#endif

#if !CONFIG_HIL_CONSOLE_ENABLE

/* Console disabled: everything is a no-op. */
void hil_kv_u32(hil_kv_t *kv, const char *key, uint32_t value) { (void)kv; (void)key; (void)value; }
void hil_kv_i32(hil_kv_t *kv, const char *key, int32_t value) { (void)kv; (void)key; (void)value; }
void hil_kv_str(hil_kv_t *kv, const char *key, const char *value) { (void)kv; (void)key; (void)value; }
esp_err_t hil_console_add_ver(hil_kv_fn_t fn, void *ctx) { (void)fn; (void)ctx; return ESP_OK; }
esp_err_t hil_console_add_stat(hil_kv_fn_t fn, void *ctx) { (void)fn; (void)ctx; return ESP_OK; }
esp_err_t hil_console_start(void) { return ESP_ERR_NOT_SUPPORTED; }
void hil_reply(const char *fmt, ...) { (void)fmt; }
void hil_reply_err(const char *fmt, ...) { (void)fmt; }
esp_err_t hil_input_register(const char *name, int id) { (void)name; (void)id; return ESP_OK; }
bool hil_input_apply(int id, bool real_active) { (void)id; return real_active; }
esp_err_t hil_output_register(const char *name, int id) { (void)name; (void)id; return ESP_OK; }
void hil_output_set(int id, bool on) { (void)id; (void)on; }

#else

#include "esp_app_desc.h"
#include "esp_console.h"
#include "esp_idf_version.h"
#include "esp_log.h"

#define MAX_PROVIDERS 8
#define PREFIX        "T> "
#define HIL_CONSOLE_VERSION "0.4.0"

static const char *TAG = "hil_console";

struct hil_kv {
    char  *buf;
    size_t cap;
    size_t len;
    bool   truncated;
};

typedef struct {
    hil_kv_fn_t fn;
    void       *ctx;
} provider_t;

typedef enum { IN_OFF = 0, IN_PRESS, IN_RELEASE } in_mode_t;

typedef struct {
    char              name[16];
    int               id;
    volatile uint8_t  mode;     /* in_mode_t; written by the console task, read by the input's task */
} input_t;

#define MAX_INPUTS 8
static input_t    s_inputs[MAX_INPUTS];
static volatile size_t s_n_inputs;

typedef struct {
    char             name[16];
    int              id;
    volatile uint8_t level;     /* written by the project's tasks, read by the console task */
} output_t;

#define MAX_OUTPUTS 16
static output_t   s_outputs[MAX_OUTPUTS];
static volatile size_t s_n_outputs;

static provider_t s_ver[MAX_PROVIDERS], s_stat[MAX_PROVIDERS];
static size_t     s_n_ver, s_n_stat;
static bool       s_started;

/* Commands run one at a time on the console task, so one line buffer is enough. */
static char s_line[CONFIG_HIL_CONSOLE_LINE_MAX];

/* ------------------------------------------------------------------ line builder */

static void kv_append(hil_kv_t *kv, const char *text, bool spaces_to_underscore)
{
    for (const char *p = text; *p != '\0'; p++) {
        if (kv->len + 1 >= kv->cap) {
            kv->truncated = true;
            return;
        }
        char c = *p;
        if (spaces_to_underscore && (c == ' ' || c == '=' || c == '\n' || c == '\r')) {
            c = '_';
        }
        kv->buf[kv->len++] = c;
    }
    kv->buf[kv->len] = '\0';
}

void hil_kv_str(hil_kv_t *kv, const char *key, const char *value)
{
    if (kv == NULL || key == NULL || kv->truncated) {
        return;
    }
    /* Reserve room for " truncated=1" so a cut line still says so. */
    const size_t before = kv->len;
    const size_t need = 1 + strlen(key) + 1 + strlen(value ? value : "");
    if (kv->len + need + sizeof(" truncated=1") >= kv->cap) {
        kv->truncated = true;
        return;
    }
    kv_append(kv, " ", false);
    kv_append(kv, key, true);
    kv_append(kv, "=", false);
    kv_append(kv, value ? value : "", true);
    if (kv->truncated) {
        kv->len = before;
        kv->buf[before] = '\0';
    }
}

void hil_kv_u32(hil_kv_t *kv, const char *key, uint32_t value)
{
    char num[12];
    snprintf(num, sizeof num, "%lu", (unsigned long)value);
    hil_kv_str(kv, key, num);
}

void hil_kv_i32(hil_kv_t *kv, const char *key, int32_t value)
{
    char num[12];
    snprintf(num, sizeof num, "%ld", (long)value);
    hil_kv_str(kv, key, num);
}

static void kv_begin(hil_kv_t *kv, const char *command)
{
    kv->buf = s_line;
    kv->cap = sizeof s_line;
    kv->len = 0;
    kv->truncated = false;
    kv_append(kv, PREFIX, false);
    kv_append(kv, command, false);
}

static void kv_send(hil_kv_t *kv)
{
    if (kv->truncated) {
        kv_append(kv, " truncated=1", false);
    }
    kv_append(kv, "\n", false);
    /* One write, so log lines from other tasks cannot split the reply. */
    fwrite(kv->buf, 1, kv->len, stdout);
    fflush(stdout);
}

/* ------------------------------------------------------------------ replies */

static void reply(const char *head, const char *fmt, va_list ap)
{
    char line[256];
    int n = snprintf(line, sizeof line, "%s", head);
    n += vsnprintf(line + n, sizeof line - (size_t)n - 1, fmt, ap);
    if (n > (int)sizeof line - 2) {
        n = (int)sizeof line - 2;
    }
    line[n++] = '\n';
    fwrite(line, 1, (size_t)n, stdout);
    fflush(stdout);
}

void hil_reply(const char *fmt, ...)
{
    va_list ap;
    va_start(ap, fmt);
    reply(PREFIX, fmt, ap);
    va_end(ap);
}

void hil_reply_err(const char *fmt, ...)
{
    va_list ap;
    va_start(ap, fmt);
    reply(PREFIX "ERR ", fmt, ap);
    va_end(ap);
}

/* ------------------------------------------------------------------ providers */

static esp_err_t add(provider_t *list, size_t *n, hil_kv_fn_t fn, void *ctx)
{
    if (fn == NULL) {
        return ESP_ERR_INVALID_ARG;
    }
    if (s_started) {
        return ESP_ERR_INVALID_STATE;
    }
    if (*n >= MAX_PROVIDERS) {
        return ESP_ERR_NO_MEM;
    }
    list[*n].fn = fn;
    list[*n].ctx = ctx;
    (*n)++;
    return ESP_OK;
}

esp_err_t hil_console_add_ver(hil_kv_fn_t fn, void *ctx)  { return add(s_ver, &s_n_ver, fn, ctx); }
esp_err_t hil_console_add_stat(hil_kv_fn_t fn, void *ctx) { return add(s_stat, &s_n_stat, fn, ctx); }

/* ------------------------------------------------------------------ inputs */

esp_err_t hil_input_register(const char *name, int id)
{
    if (name == NULL || name[0] == '\0' || strlen(name) >= sizeof s_inputs[0].name || strchr(name, ' ')) {
        return ESP_ERR_INVALID_ARG;
    }
    for (size_t i = 0; i < s_n_inputs; i++) {
        if (strcmp(s_inputs[i].name, name) == 0 || s_inputs[i].id == id) {
            return ESP_ERR_INVALID_STATE;
        }
    }
    if (s_n_inputs >= MAX_INPUTS) {
        return ESP_ERR_NO_MEM;
    }
    input_t *in = &s_inputs[s_n_inputs];
    strcpy(in->name, name);
    in->id = id;
    in->mode = IN_OFF;
    s_n_inputs++;          /* published last: readers see a complete entry */
    return ESP_OK;
}

bool hil_input_apply(int id, bool real_active)
{
    const size_t n = s_n_inputs;
    for (size_t i = 0; i < n; i++) {
        if (s_inputs[i].id == id) {
            switch (s_inputs[i].mode) {
            case IN_PRESS:   return true;
            case IN_RELEASE: return false;
            default:         return real_active;
            }
        }
    }
    return real_active;
}

/* ------------------------------------------------------------------ outputs */

esp_err_t hil_output_register(const char *name, int id)
{
    if (name == NULL || name[0] == '\0' || strlen(name) >= sizeof s_outputs[0].name || strchr(name, ' ')) {
        return ESP_ERR_INVALID_ARG;
    }
    for (size_t i = 0; i < s_n_outputs; i++) {
        if (strcmp(s_outputs[i].name, name) == 0 || s_outputs[i].id == id) {
            return ESP_ERR_INVALID_STATE;
        }
    }
    if (s_n_outputs >= MAX_OUTPUTS) {
        return ESP_ERR_NO_MEM;
    }
    output_t *o = &s_outputs[s_n_outputs];
    strcpy(o->name, name);
    o->id = id;
    o->level = 0;
    s_n_outputs++;
    return ESP_OK;
}

void hil_output_set(int id, bool on)
{
    const size_t n = s_n_outputs;
    for (size_t i = 0; i < n; i++) {
        if (s_outputs[i].id == id) {
            s_outputs[i].level = on ? 1 : 0;
            return;
        }
    }
}

static int cmd_out(int argc, char **argv)
{
    (void)argc; (void)argv;
    hil_kv_t kv;
    kv_begin(&kv, "out");
    for (size_t i = 0; i < s_n_outputs; i++) {
        hil_kv_u32(&kv, s_outputs[i].name, s_outputs[i].level);
    }
    kv_send(&kv);
    return 0;
}

static const char *mode_name(uint8_t m)
{
    return m == IN_PRESS ? "press" : m == IN_RELEASE ? "release" : "off";
}

static int cmd_in(int argc, char **argv)
{
    if (argc == 2 && strcmp(argv[1], "list") == 0) {
        hil_kv_t kv;
        kv_begin(&kv, "in list");
        for (size_t i = 0; i < s_n_inputs; i++) {
            hil_kv_str(&kv, s_inputs[i].name, mode_name(s_inputs[i].mode));
        }
        kv_send(&kv);
        return 0;
    }
    if (argc != 3) {
        hil_reply_err("in usage: in <name> <press|release|off> | in list");
        return 0;
    }
    uint8_t mode;
    if (strcmp(argv[2], "press") == 0) {
        mode = IN_PRESS;
    } else if (strcmp(argv[2], "release") == 0) {
        mode = IN_RELEASE;
    } else if (strcmp(argv[2], "off") == 0) {
        mode = IN_OFF;
    } else {
        hil_reply_err("in unknown mode '%s' (press, release or off)", argv[2]);
        return 0;
    }
    for (size_t i = 0; i < s_n_inputs; i++) {
        if (strcmp(s_inputs[i].name, argv[1]) == 0) {
            s_inputs[i].mode = mode;
            hil_reply("in %s %s", s_inputs[i].name, mode_name(mode));
            return 0;
        }
    }
    hil_reply_err("in no input named '%s'", argv[1]);
    return 0;
}

/* ------------------------------------------------------------------ commands */

static int cmd_ver(int argc, char **argv)
{
    (void)argc; (void)argv;
    hil_kv_t kv;
    kv_begin(&kv, "ver");
    hil_kv_str(&kv, "app", esp_app_get_description()->version);
    hil_kv_str(&kv, "idf", esp_get_idf_version());
    hil_kv_str(&kv, "target", CONFIG_IDF_TARGET);
    for (size_t i = 0; i < s_n_ver; i++) {
        s_ver[i].fn(&kv, s_ver[i].ctx);
    }
    kv_send(&kv);
    return 0;
}

static int cmd_stat(int argc, char **argv)
{
    (void)argc; (void)argv;
    hil_kv_t kv;
    kv_begin(&kv, "stat");
    for (size_t i = 0; i < s_n_stat; i++) {
        s_stat[i].fn(&kv, s_stat[i].ctx);
    }
    kv_send(&kv);
    return 0;
}

esp_err_t hil_console_start(void)
{
    if (s_started) {
        return ESP_ERR_INVALID_STATE;
    }
    esp_console_repl_t *repl = NULL;
    esp_console_repl_config_t rc = ESP_CONSOLE_REPL_CONFIG_DEFAULT();
    rc.prompt = "hil>";
    /* At least 1: linenoise rejects 0, and ESP-IDF then tears the console down
     * after redirecting stdout to the UART driver, so the next log line
     * recurses until the stack overflows (seen on doorcom S5). */
    rc.max_history_len = 1;
    rc.task_stack_size = CONFIG_HIL_CONSOLE_TASK_STACK;
    rc.max_cmdline_length = 256;

    esp_err_t err;
#if CONFIG_ESP_CONSOLE_UART_DEFAULT || CONFIG_ESP_CONSOLE_UART_CUSTOM
    esp_console_dev_uart_config_t hw = ESP_CONSOLE_DEV_UART_CONFIG_DEFAULT();
    err = esp_console_new_repl_uart(&hw, &rc, &repl);
    const char *port = "uart";
#elif CONFIG_ESP_CONSOLE_USB_SERIAL_JTAG
    esp_console_dev_usb_serial_jtag_config_t hw = ESP_CONSOLE_DEV_USB_SERIAL_JTAG_CONFIG_DEFAULT();
    err = esp_console_new_repl_usb_serial_jtag(&hw, &rc, &repl);
    const char *port = "usb_serial_jtag";
#elif CONFIG_ESP_CONSOLE_USB_CDC
    esp_console_dev_usb_cdc_config_t hw = ESP_CONSOLE_DEV_CDC_CONFIG_DEFAULT();
    err = esp_console_new_repl_usb_cdc(&hw, &rc, &repl);
    const char *port = "usb_cdc";
#else
    ESP_LOGE(TAG, "no console port configured (ESP_CONSOLE_NONE?)");
    return ESP_ERR_NOT_SUPPORTED;
#endif
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "console on %s: %s", port, esp_err_to_name(err));
        return err;
    }

    const esp_console_cmd_t cmds[] = {
        { .command = "ver",  .help = "build identity and project fields", .func = cmd_ver },
        { .command = "stat", .help = "all counters on one line",          .func = cmd_stat },
        { .command = "in",   .help = "in <name> <press|release|off> | in list: input override",
          .func = cmd_in },
        { .command = "out",  .help = "last level driven on each registered output", .func = cmd_out },
    };
    for (size_t i = 0; i < sizeof cmds / sizeof cmds[0]; i++) {
        if ((err = esp_console_cmd_register(&cmds[i])) != ESP_OK) {
            return err;
        }
    }
    esp_console_register_help_command();

    if ((err = esp_console_start_repl(repl)) != ESP_OK) {
        return err;
    }
    s_started = true;
    ESP_LOGI(TAG, "hil_console %s: development console on %s (ver, stat, in, out, help)", HIL_CONSOLE_VERSION, port);
    return ESP_OK;
}

#endif /* CONFIG_HIL_CONSOLE_ENABLE */
