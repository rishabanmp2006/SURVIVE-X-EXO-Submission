#pragma once
#include <stdint.h>
#include <string.h>

// Compile-time size is advertised before Linux opens spidev.
#ifndef EXO_SPI_BLOCK
#define EXO_SPI_BLOCK 512
#endif
#ifndef EXO_SPI_DEFER
#define EXO_SPI_DEFER (EXO_SPI_BLOCK == 960)
#endif
#ifndef SX3_TICK
#define SX3_TICK() 0u
#define SX3_ELAPSED(a,b) ((a)-(b))
#endif
namespace sx3 {
constexpr unsigned Block = EXO_SPI_BLOCK, Header = 36, Payload = Block - Header - 4;
static_assert(Block==512 || Block==960, "Unsupported SPI3 size");
constexpr uint8_t Version = Block==512 ? 1 : 2;
constexpr unsigned Small = 120*90;
constexpr unsigned Pixels = 160 * 120, Raw = Pixels * 2;
constexpr unsigned bound(unsigned n) { return n + n/255 + 16; }
constexpr unsigned MaxWire = bound(Raw);
constexpr uint32_t Timeout = 500;
enum Status : uint8_t { Ready, More, Complete, BadCRC, Gap, Invalid, Expired, Busy, IO };
inline uint32_t read32(const uint8_t *p) {
    return uint32_t(p[0]) | uint32_t(p[1])<<8 | uint32_t(p[2])<<16 | uint32_t(p[3])<<24;
}
inline void put(uint8_t *p, uint32_t n) {
    for (unsigned i=0; i<4; ++i) p[i] = n >> (8*i);
}
struct CrcTable {
    uint32_t values[256]{};
    constexpr CrcTable() {
        for (unsigned i=0;i<256;++i) {
            uint32_t x=i;
            for (int j=0;j<8;++j) x=(x>>1) ^ ((x&1) ? 0xedb88320u : 0);
            values[i]=x;
        }
    }
};
inline uint32_t crc(const uint8_t *p, unsigned n, uint32_t seed=0) {
    // Generated at compile time. No first-use initialization in the RX loop.
    static constexpr CrcTable table{};
    uint32_t c = ~seed;
    while (n--) c = table.values[(c ^ *p++) & 255] ^ (c>>8);
    return ~c;
}

// One independent LZ4 block, no dictionaries. Require exact output length.
inline bool length(const uint8_t *&p, const uint8_t *end, unsigned &n) {
    if (n != 15) return true;
    for (;;) {
        if (p == end) return false;
        unsigned b = *p++;
        n += b;
        if (n > Raw) return false;
        if (b != 255) return true;
    }
}
inline bool unpack(const uint8_t *p, unsigned size, uint8_t *dst, unsigned cap) {
    const uint8_t *end = p + size;
    unsigned pos = 0;
    while (p < end) {
        unsigned tag = *p++, literals = tag >> 4;
        if (!length(p,end,literals) || literals > unsigned(end-p) || literals > cap-pos) return false;
        memcpy(dst+pos,p,literals);
        pos += literals;
        p += literals;
        if (p == end) return pos == cap;
        if (end-p < 2) return false;
        unsigned distance = p[0] | (p[1]<<8), run = tag & 15;
        p += 2;
        if (!distance || distance > pos || !length(p,end,run) || run+4 > cap-pos) return false;
        for (unsigned i=0; i<run+4; ++i,++pos) dst[pos] = dst[pos-distance];
    }
    return false;
}

struct Metric {
    uint32_t sum=0, count=0, peak=0;
    void add(uint32_t us) { sum+=us; ++count; if (us>peak) peak=us; }
};
enum Stage { Driver, Rearm, ChunkCRC, FrameCRC, Decode, AckPrep, Stages };
struct Surface {
    const uint8_t *data=nullptr, *palette=nullptr;
    uint32_t token=0, at=0;
    unsigned width=160;
    uint32_t seq=0;
    uint16_t pixel(unsigned x, unsigned y) const {
        unsigned i=(y*width/320)*width + x*width/320;
        const uint8_t *p=palette ? palette+2*data[i] : data+2*i;
        return uint16_t(p[0]) | uint16_t(p[1])<<8;
    }
    void expandRow(unsigned y, const uint8_t *xMap, uint16_t *dst) const {
        unsigned sy = (y * width) / 320u;
        const uint8_t *row = data + sy * width * (palette ? 1u : 2u);
        if (palette) {
            for (unsigned x = 0; x < 320u; ++x) {
                unsigned idx = row[xMap[x]];
                const uint8_t *p = palette + 2u * idx;
                dst[x] = uint16_t(p[0]) | (uint16_t(p[1]) << 8);
            }
        } else {
            for (unsigned x = 0; x < 320u; ++x) {
                const uint8_t *p = row + 2u * xMap[x];
                dst[x] = uint16_t(p[0]) | (uint16_t(p[1]) << 8);
            }
        }
    }
};
struct Receiver {
    uint8_t wire[MaxWire];
    alignas(4) uint8_t image[Raw];
    uint32_t key=0, seq=0, token=0, total=0, next=0, digest=0, last=0;
    uint32_t completed=0, errors=0, gaps=0, timeouts=0, faults=0;
    uint8_t codec=0;
    bool seen=false, active=false, pending=false, painting=false;
    Status status=Ready;

    // Raw and lossless own both halves. Indexed owns one half plus its palette.
    uint8_t palettes[2][512];
    Surface published{}, work{}, held{};
    Metric stats[Stages];
    bool decoding=false;
    unsigned slot=0;
    uint32_t decodedSeq=0, pendingSeq=0, paintingSeq=0, presentedSeq=0, discarded=0;
    uint32_t presentCompleted=0, presentUs=0, presentPeakUs=0, spi2PeakUs=0;

    // Called under lock. The worker exclusively owns wire until finish().
    bool reserve() {
        bool indexed=Version==2 && codec>=2;
        if (painting && (!indexed || !held.palette)) {
            status=Busy;
            return false;
        }
        if (indexed) slot=(painting ? held : published).data==image ? 1 : 0;
        work={indexed ? image+slot*Pixels : image, indexed ? palettes[slot] : nullptr,
              token,last,codec==3 ? 120u : 160u,seq};
        decoding=true;
        status=Busy;
        return true;
    }
    // No lock needed. The producer cannot change codec, wire, work or size.
    Status process(uint32_t &verifyUs, uint32_t &decodeUs) {
        uint32_t start=SX3_TICK();
        bool good=crc(wire,total)==digest;
        verifyUs=SX3_ELAPSED(SX3_TICK(),start);
        decodeUs=0;
        if (!good) return BadCRC;
        start=SX3_TICK();
        if (!codec) memcpy(image,wire,Raw);
        else if (codec==1) good=unpack(wire,total,image,Raw);
        else if (Version==2) {
            memcpy(palettes[slot],wire,512);
            good=unpack(wire+512,total-512,image+slot*Pixels,codec==3 ? Small : Pixels);
        } else {
            good=unpack(wire+512,total-512,image,Pixels);
            if (good) for (unsigned i=Pixels; i--;) {
                unsigned j=2u*image[i];
                image[2*i]=wire[j];
                image[2*i+1]=wire[j+1];
            }
        }
        decodeUs=SX3_ELAPSED(SX3_TICK(),start);
        return good ? Complete : Invalid;
    }
    void finish(Status result, uint32_t verifyUs, uint32_t decodeUs, bool graphics) {
        stats[FrameCRC].add(verifyUs);
        decoding=false;
        status=result;
        if (result==BadCRC) ++errors;
        if (result!=Complete) return;
        stats[Decode].add(decodeUs);
        if (pending) ++discarded;
        published=work;
        decodedSeq=work.seq;
        pendingSeq=graphics ? work.seq : 0;
        ++completed;
        pending=graphics;
    }
    void expire(uint32_t now) {
        if (active && now-last >= Timeout) {
            active=false;
            ++discarded;
            ++timeouts;
            status=Expired;
        }
    }
    void accept(const uint8_t *b, uint32_t now, bool graphics) {
        expire(now);
        uint32_t start=SX3_TICK();
        bool valid=read32(b+Block-4)==crc(b,Block-4);
        stats[ChunkCRC].add(SX3_ELAPSED(SX3_TICK(),start));
        if (decoding) {
            if (!valid) ++errors;
            else if (b[4]) ++gaps;
            return;
        }
        if (!valid) { ++errors; status=BadCRC; return; }
        if (memcmp(b,"SX3",3) || b[3]!=Version || read32(b+8)!=key || b[6] || b[7]) { status=Invalid; return; }
        if (!b[4]) return; // poll clocks out the previous status
        uint8_t fmt=b[5];
        uint32_t id=read32(b+12), view=read32(b+16), size=read32(b+20);
        uint32_t off=read32(b+24), check=read32(b+28), n=read32(b+32);
        if (b[4]!=1 || fmt>(Version==2 ? 3 : 2) || graphics!=(view!=0) || !size || size>MaxWire ||
            (!fmt && size!=Raw) || (fmt>=2 && (size<=512 || size>512+bound(fmt==3 ? Small : Pixels))) ||
            off>=size || off%Payload || n!=(size-off>Payload ? Payload : size-off)) {
            status=Invalid;
            return;
        }
        if (!seen || id!=seq) {
            if (off || (seen && uint32_t(id-seq)>=0x80000000u)) {
                ++gaps; status=Gap; return;
            }
            if (active) ++discarded;
            if (pending) { ++discarded; pendingSeq=0; }
            if (seen && (active || id-seq!=1)) ++gaps;
            pending=false;
            seen=active=true;
            seq=id; token=view; total=size; codec=fmt; digest=check; next=0;
        }
        if (!active || token!=view || total!=size || fmt!=codec || digest!=check || off!=next) {
            ++gaps; status=Gap; return;
        }
        memcpy(wire+off,b+Header,n);
        next+=n;
        last=now;
        status=More;
        if (next!=total) return;
        active=false;
        if (!reserve() || EXO_SPI_DEFER) return;
        uint32_t verifyUs,decodeUs;
        Status result=process(verifyUs,decodeUs);
        finish(result,verifyUs,decodeUs,graphics);
    }
    void ack(uint8_t *b, uint8_t mode) const {
        memset(b,0,Block);
        memcpy(b,"SA3",3); b[3]=Version;
        b[4]=status; b[5]=mode; b[6]=seen; b[7]=active;
        put(b+8,key); put(b+12,seq); put(b+16,next); put(b+20,completed);
        put(b+24,errors); put(b+28,gaps); put(b+32,timeouts); put(b+36,faults);
        memcpy(b+40,"PR16",4);
        put(b+44,Block);
        put(b+48,EXO_SPI_DEFER);
        for (unsigned i=0;i<Stages;++i) {
            put(b+52+i*12,stats[i].sum);
            put(b+56+i*12,stats[i].count);
            put(b+60+i*12,stats[i].peak);
        }
        if (Block >= 160) {
            memcpy(b+124,"PD17",4);
            put(b+128,painting ? 1u : 0u);
            put(b+132,presentCompleted);
            put(b+136,presentUs);
            put(b+140,presentPeakUs);
            put(b+144,spi2PeakUs);
            put(b+148,presentedSeq);
            put(b+152,discarded);
        }
        put(b+Block-4,crc(b,Block-4));
    }
};
}
