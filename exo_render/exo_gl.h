#pragma once
#include <stddef.h>
#include <stdint.h>
#ifdef __cplusplus
extern "C" {
#endif
// One renderer per process on a dedicated EGL thread. All angles in degrees, east positive.
typedef struct Exo Exo;
typedef struct { float east, latitude, zoom, sunEast, siteEast, siteLatitude; } View;
typedef struct { double draw_ms, read_ms, pack_ms; } Timing;
typedef struct { float x, altitude, vx, angle, throttle, zone; int32_t cockpit; } Flight;
Exo *exo_open_flight(int w, int h, const uint8_t *gray, size_t bytes,
                     const float *ground, size_t samples);
int exo_flight_frame(Exo *, int w, int h, Flight, uint16_t *, size_t, Timing *);
Exo *exo_open(int w, int h, const uint8_t *gray, size_t bytes,
              const char *vertex, const char *fragment);
int exo_frame_size(Exo *, int width, int height, View, uint16_t *, size_t, Timing *);
int exo_frame(Exo *, View, uint16_t *top_down, size_t pixels, Timing *);
const char *exo_error(void);
void exo_close(Exo *);
#ifdef __cplusplus
}
#endif
