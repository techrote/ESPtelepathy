#pragma once
#include "freertos/FreeRTOS.h"
BaseType_t xTaskCreate(void (*)(void *), const char *, uint32_t, void *, UBaseType_t, void *);
void vTaskDelay(TickType_t);
