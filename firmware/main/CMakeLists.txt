idf_component_register(SRCS "esptelepathy_main.c" "etp_capture_runtime.c" INCLUDE_DIRS "."
    REQUIRES esp_app_format esp_hw_support esp_timer esp_driver_usb_serial_jtag telemetry board touch_rx experiment led_matrix gpio_probe espnow_link scheduler surface)

execute_process(
    COMMAND git rev-parse HEAD
    WORKING_DIRECTORY "${CMAKE_CURRENT_LIST_DIR}/../.."
    RESULT_VARIABLE ESPTELEPATHY_GIT_RESULT
    OUTPUT_VARIABLE ESPTELEPATHY_GIT_SHA
    OUTPUT_STRIP_TRAILING_WHITESPACE
    ERROR_QUIET
)

if(NOT ESPTELEPATHY_GIT_RESULT EQUAL 0 OR ESPTELEPATHY_GIT_SHA STREQUAL "")
    set(ESPTELEPATHY_GIT_SHA "unknown")
endif()

if(EXISTS "${SDKCONFIG}")
    file(SHA256 "${SDKCONFIG}" ESPTELEPATHY_CONFIG_SHA)
else()
    set(ESPTELEPATHY_CONFIG_SHA "unknown-sdkconfig")
endif()

target_compile_definitions(
    ${COMPONENT_LIB}
    PRIVATE
        ESPTELEPATHY_GIT_SHA="${ESPTELEPATHY_GIT_SHA}"
        ESPTELEPATHY_BUILD_TARGET="${IDF_TARGET}"
        ESPTELEPATHY_BUILD_CONFIG_ID="${ESPTELEPATHY_CONFIG_SHA}"
)
