#pragma once
#include <stddef.h>
#include "freertos/FreeRTOS.h"
typedef struct {
    uint8_t *storage;
    size_t capacity, item_size, count, head, tail;
} StaticQueue_t;
typedef StaticQueue_t *QueueHandle_t;
QueueHandle_t xQueueCreateStatic(UBaseType_t, UBaseType_t, uint8_t *, StaticQueue_t *);
BaseType_t xQueueSend(QueueHandle_t, const void *, TickType_t);
BaseType_t xQueueReceive(QueueHandle_t, void *, TickType_t);
