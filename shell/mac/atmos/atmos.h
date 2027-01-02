// decode/src/lib.rs
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
typedef struct { float x, y, z, gain; bool bass; } Place;
typedef struct Decoder Decoder;
typedef void (*Sink)(void *who, const Place *places, uint32_t count, const float *samples, uint32_t each, uint32_t rate);
Decoder *atmos_new(void);
void atmos_free(Decoder *);
int32_t atmos_push(Decoder *, const uint8_t *bytes, size_t length, Sink, void *who);
