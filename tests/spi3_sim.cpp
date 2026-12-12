#include "../unoq_sketch/exo_spi_frame.h"
static sx3::Receiver rx;
extern "C" void reset_rx() {
    rx=sx3::Receiver{};
    rx.key=123;
}
extern "C" void exchange_rx(const uint8_t *packet, uint8_t *reply, uint32_t ms, int mode) {
    rx.ack(reply,mode);
    rx.accept(packet,ms,mode==2);
}
extern "C" void decoded(uint8_t *out) { memcpy(out,rx.image,sx3::Raw); }
extern "C" int pending() { return rx.pending; }
extern "C" int complete_rx(int mode) {
    if (!rx.decoding) return 0;
    uint32_t verify,decode;
    auto result=rx.process(verify,decode);
    rx.finish(result,verify,decode,mode==2);
    return result;
}
extern "C" int hold_rx() {
    if (!rx.pending || rx.painting) return 0;
    rx.held=rx.published;
    rx.painting=true;
    rx.pending=false;
    return 1;
}
extern "C" int pixel_rx(unsigned x,unsigned y,int held) {
    if (x>=320 || y>=240) return -1;
    return (held ? rx.held : rx.published).pixel(x,y);
}
extern "C" void release_rx() { rx.painting=false; }
