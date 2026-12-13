#pragma once
#include <zephyr/device.h>
#include <zephyr/drivers/spi.h>
#define SX3_TICK() k_cycle_get_32()
#define SX3_ELAPSED(a,b) k_cyc_to_us_floor32(uint32_t((a)-(b)))
#include "exo_spi_frame.h"

namespace sx3 {
static_assert(EXO_SPI3==1 || EXO_SPI3==2, "1 benchmark, 2 ATLAS");
static_assert(DT_SAME_NODE(DT_BUS(DT_COMPAT_GET_ANY_STATUS_OKAY(zephyr_spi_slave)),
                           DT_NODELABEL(spi3)), "Unexpected SPI peripheral");
static_assert(Block <= DT_PROP(DT_NODELABEL(spi3), fifo_max_transfer_size), "SPI3 transaction too large");
static Receiver receiver;
static struct k_thread worker;
K_THREAD_STACK_DEFINE(stack, 3072);
K_MUTEX_DEFINE(lock);
static uint8_t tx[Block], rx[Block];
static atomic_t armed;
static const struct device *const bus = DEVICE_DT_GET(DT_NODELABEL(spi3));
static struct spi_config config;

#if EXO_SPI_DEFER
static struct k_thread decoder;
K_THREAD_STACK_DEFINE(decodeStack, 2048);
K_SEM_DEFINE(jobs,0,1);
static void consume(void *,void *,void *) {
    for (;;) {
        k_sem_take(&jobs,K_FOREVER);
        uint32_t verifyUs,decodeUs;
        Status result=receiver.process(verifyUs,decodeUs);
        k_mutex_lock(&lock,K_FOREVER);
        receiver.finish(result,verifyUs,decodeUs,EXO_SPI3==2);
        k_mutex_unlock(&lock);
    }
}
#endif
static String capability() {
    if (!atomic_get(&armed)) return "WAIT";
    return String("SX3:") + String(unsigned(Version)) + ":" + String(Block) + ":" + String(EXO_SPI3) + ":" + String(receiver.key);
}
static void receive(void *,void *,void *) {
    struct spi_buf out{tx,Block}, in{rx,Block};
    struct spi_buf_set send{&out,1}, take{&in,1};
    uint32_t returned=0;
    for (;;) {
        k_mutex_lock(&lock,K_FOREVER);
        uint32_t prep=SX3_TICK();
        receiver.ack(tx,EXO_SPI3);
        receiver.stats[AckPrep].add(SX3_ELAPSED(SX3_TICK(),prep));
        k_mutex_unlock(&lock);
        uint32_t entered=SX3_TICK();
        if (returned) receiver.stats[Rearm].add(SX3_ELAPSED(entered,returned));
        atomic_set(&armed,1);
        int count=spi_transceive(bus,&config,&send,&take);
        returned=SX3_TICK();
        atomic_set(&armed,0);
        receiver.stats[Driver].add(SX3_ELAPSED(returned,entered));
        k_mutex_lock(&lock,K_FOREVER);
        if (count==int(Block)) {
            // The installed peripheral API reports received 8-bit frames.
            bool running=receiver.decoding;
            receiver.accept(rx,millis(),EXO_SPI3==2);
#if EXO_SPI_DEFER
            if (!running && receiver.decoding) k_sem_give(&jobs);
#else
            (void)running;
#endif
        } else {
            ++receiver.faults;
            if (!receiver.decoding) receiver.status=IO;
            receiver.active=false;
        }
        k_mutex_unlock(&lock);
        if (count<0) k_msleep(20);
    }
}
static void begin() {
    if (!device_is_ready(bus) && device_init(bus)!=0) return;
    if (!device_is_ready(bus)) return;
    config.frequency=1000000;
    config.operation=SPI_WORD_SET(8) | SPI_OP_MODE_SLAVE;
    receiver.key=k_cycle_get_32() | 1u;
#if EXO_SPI_DEFER
    k_thread_create(&decoder,decodeStack,K_THREAD_STACK_SIZEOF(decodeStack),consume,
                    nullptr,nullptr,nullptr,K_PRIO_PREEMPT(6),0,K_NO_WAIT);
#endif
    k_thread_create(&worker,stack,K_THREAD_STACK_SIZEOF(stack),receive,
                    nullptr,nullptr,nullptr,K_PRIO_PREEMPT(5),0,K_NO_WAIT);
}
}
