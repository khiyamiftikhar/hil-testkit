idf_component_register(
    SRCS         "hil_console.c"
    INCLUDE_DIRS "include"
    REQUIRES     esp_common
    PRIV_REQUIRES console esp_app_format
)
