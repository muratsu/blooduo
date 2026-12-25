// Guarded native audio output shim for `classicuo.audio_engine`.
//
// macOS: CoreAudio AudioQueue over 16-bit signed LE PCM. A C-only output
// callback drains a ring buffer filled by `aud_native_write`; the callback
// never calls into Blood, so no foreign-thread runtime entry is needed.
// CoreAudio property listeners watch the default output device, device list,
// service restarts, and the default device's alive/nominal-sample-rate/stream
// configuration properties. Listeners only set atomic flags/counters and never
// re-enter Blood. `aud_native_rebuild` recreates the AudioQueue on the current
// default output device and resamples source PCM to the device nominal rate
// (linear interpolation) when the device rate differs from the source format.
// Linux: ALSA `default` PCM with non-blocking interleaved S16_LE writes,
// `snd_pcm_recover` on underrun and drain/close on shutdown.
// Other platforms compile the same symbols as guarded stubs returning 0.

#if defined(__APPLE__)
#include <AudioToolbox/AudioToolbox.h>
#include <CoreAudio/CoreAudio.h>
#include <CoreFoundation/CoreFoundation.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

typedef struct AudCoreAudio {
    AudioQueueRef queue;
    AudioQueueBufferRef buffers[2];
    pthread_mutex_t lock;
    uint8_t *ring;
    size_t ring_cap;
    size_t ring_r;
    size_t ring_w;
    size_t ring_count;
    uint32_t bytes_per_frame;
    uint32_t buffer_frames;
    double source_rate;
    uint64_t device_rate;
    AudioDeviceID device_id;
    double resample_step;
    double resample_phase;
    int resampling;
    uint64_t route_generation;
    uint64_t route_events;
    uint64_t rebuilds;
    uint64_t rebuild_failures;
    uint64_t callbacks;
    uint64_t callback_underruns;
    uint64_t callback_underrun_frames;
    uint64_t bytes_written;
    uint64_t bytes_consumed;
    uint64_t bytes_dropped;
    int64_t last_error;
    int started;
    int failed;
    int open;
    int recovering;
} AudCoreAudio;

static int64_t g_last_error = 0;

// Process-wide CoreAudio watcher. Listeners have no per-handle client pointer,
// so they remain safe even while a handle is being rebuilt or closed.
static pthread_mutex_t g_watch_lock = PTHREAD_MUTEX_INITIALIZER;
static int g_watcher_installed = 0;
static int g_watch_initialized = 0;
static AudioDeviceID g_watched_device = kAudioObjectUnknown;
static AudioDeviceID g_current_device = kAudioObjectUnknown;
static double g_current_rate = 0.0;
static int g_current_alive = 0;
static _Atomic uint64_t g_route_generation = 0;
static _Atomic uint64_t g_route_changes = 0;
static _Atomic unsigned int g_watch_event = 0;

#define AUD_WATCH_EVENT_DEVICE 1u
#define AUD_WATCH_EVENT_SERVICE 2u

static OSStatus aud_core_property_listener(
    AudioObjectID in_object,
    UInt32 in_number_addresses,
    const AudioObjectPropertyAddress in_addresses[],
    void *in_client_data
) {
    (void)in_object;
    (void)in_client_data;
    unsigned int event = 0;
    for (UInt32 i = 0; i < in_number_addresses; i++) {
        AudioObjectPropertySelector selector = in_addresses[i].mSelector;
        if (selector == kAudioHardwarePropertyServiceRestarted) {
            event |= AUD_WATCH_EVENT_SERVICE;
        } else if (
            selector == kAudioHardwarePropertyDefaultOutputDevice
            || selector == kAudioHardwarePropertyDefaultSystemOutputDevice
            || selector == kAudioHardwarePropertyDevices
            || selector == kAudioDevicePropertyDeviceIsAlive
            || selector == kAudioDevicePropertyNominalSampleRate
        ) {
            event |= AUD_WATCH_EVENT_DEVICE;
        }
    }
    // Foreign CoreAudio thread: only touch atomics, never Blood.
    if (event != 0u) {
        atomic_fetch_or(&g_watch_event, event);
    }
    return noErr;
}

static void aud_core_add_prop_listener(
    AudioObjectID object,
    AudioObjectPropertySelector selector,
    AudioObjectPropertyScope scope
) {
    AudioObjectPropertyAddress addr;
    addr.mSelector = selector;
    addr.mScope = scope;
    addr.mElement = kAudioObjectPropertyElementMain;
    (void)AudioObjectAddPropertyListener(object, &addr, aud_core_property_listener, NULL);
}

static void aud_core_remove_prop_listener(
    AudioObjectID object,
    AudioObjectPropertySelector selector,
    AudioObjectPropertyScope scope
) {
    AudioObjectPropertyAddress addr;
    addr.mSelector = selector;
    addr.mScope = scope;
    addr.mElement = kAudioObjectPropertyElementMain;
    (void)AudioObjectRemovePropertyListener(object, &addr, aud_core_property_listener, NULL);
}

static AudioDeviceID aud_core_query_default_device(void) {
    AudioDeviceID dev = kAudioObjectUnknown;
    AudioObjectPropertyAddress addr;
    addr.mSelector = kAudioHardwarePropertyDefaultOutputDevice;
    addr.mScope = kAudioObjectPropertyScopeGlobal;
    addr.mElement = kAudioObjectPropertyElementMain;
    UInt32 size = (UInt32)sizeof(dev);
    if (AudioObjectGetPropertyData(kAudioObjectSystemObject, &addr, 0, NULL, &size, &dev) != noErr) {
        return kAudioObjectUnknown;
    }
    return dev;
}

static double aud_core_query_device_rate(AudioDeviceID dev) {
    if (dev == kAudioObjectUnknown) {
        return 0.0;
    }
    Float64 rate = 0.0;
    AudioObjectPropertyAddress addr;
    addr.mSelector = kAudioDevicePropertyNominalSampleRate;
    addr.mScope = kAudioObjectPropertyScopeGlobal;
    addr.mElement = kAudioObjectPropertyElementMain;
    UInt32 size = (UInt32)sizeof(rate);
    if (AudioObjectGetPropertyData(dev, &addr, 0, NULL, &size, &rate) != noErr) {
        return 0.0;
    }
    if (rate < 1.0 || rate > 768000.0) {
        return 0.0;
    }
    return (double)rate;
}

static int aud_core_query_device_alive(AudioDeviceID dev) {
    if (dev == kAudioObjectUnknown) {
        return 0;
    }
    UInt32 alive = 0;
    AudioObjectPropertyAddress addr;
    addr.mSelector = kAudioDevicePropertyDeviceIsAlive;
    addr.mScope = kAudioObjectPropertyScopeGlobal;
    addr.mElement = kAudioObjectPropertyElementMain;
    UInt32 size = (UInt32)sizeof(alive);
    if (AudioObjectGetPropertyData(dev, &addr, 0, NULL, &size, &alive) != noErr) {
        return 0;
    }
    return alive != 0 ? 1 : 0;
}

static uint64_t aud_core_query_device_name(
    AudioDeviceID dev,
    uint8_t *out,
    size_t len
) {
    if (out == NULL || len == 0) {
        return 0;
    }
    memset(out, 0, len);
    if (dev == kAudioObjectUnknown) {
        return 0;
    }
    CFStringRef name = NULL;
    AudioObjectPropertyAddress addr;
    addr.mSelector = kAudioObjectPropertyName;
    addr.mScope = kAudioObjectPropertyScopeGlobal;
    addr.mElement = kAudioObjectPropertyElementMain;
    UInt32 size = (UInt32)sizeof(name);
    if (AudioObjectGetPropertyData(dev, &addr, 0, NULL, &size, &name) != noErr || name == NULL) {
        return 0;
    }
    char scratch[512];
    scratch[0] = '\0';
    Boolean ok = CFStringGetCString(name, scratch, (CFIndex)sizeof(scratch), kCFStringEncodingUTF8);
    CFRelease(name);
    if (!ok) {
        return 0;
    }
    size_t n = strlen(scratch);
    if (n >= len) {
        n = len - 1;
    }
    if (n > 0) {
        memcpy(out, scratch, n);
    }
    out[n] = '\0';
    return (uint64_t)n;
}

static void aud_core_install_watcher_locked(void) {
    if (g_watcher_installed) {
        return;
    }
    aud_core_add_prop_listener(
        kAudioObjectSystemObject,
        kAudioHardwarePropertyDefaultOutputDevice,
        kAudioObjectPropertyScopeGlobal
    );
    aud_core_add_prop_listener(
        kAudioObjectSystemObject,
        kAudioHardwarePropertyDefaultSystemOutputDevice,
        kAudioObjectPropertyScopeGlobal
    );
    aud_core_add_prop_listener(
        kAudioObjectSystemObject,
        kAudioHardwarePropertyDevices,
        kAudioObjectPropertyScopeGlobal
    );
    aud_core_add_prop_listener(
        kAudioObjectSystemObject,
        kAudioHardwarePropertyServiceRestarted,
        kAudioObjectPropertyScopeGlobal
    );
    g_watcher_installed = 1;
}

static void aud_core_watch_device_locked(AudioDeviceID dev) {
    if (g_watched_device == dev) {
        return;
    }
    if (g_watched_device != kAudioObjectUnknown) {
        aud_core_remove_prop_listener(
            g_watched_device,
            kAudioDevicePropertyDeviceIsAlive,
            kAudioObjectPropertyScopeGlobal
        );
        aud_core_remove_prop_listener(
            g_watched_device,
            kAudioDevicePropertyNominalSampleRate,
            kAudioObjectPropertyScopeGlobal
        );
    }
    if (dev != kAudioObjectUnknown) {
        aud_core_add_prop_listener(
            dev,
            kAudioDevicePropertyDeviceIsAlive,
            kAudioObjectPropertyScopeGlobal
        );
        aud_core_add_prop_listener(
            dev,
            kAudioDevicePropertyNominalSampleRate,
            kAudioObjectPropertyScopeGlobal
        );
    }
    g_watched_device = dev;
}

// Queries the live default device and refreshes the watcher. Fast-paths to a
// single atomic/lock check when no CoreAudio listener raised an event; bumps
// the route generation once when the device/rate/alive state changed or the
// audio service restarted.
static void aud_core_sync_watcher(void) {
    pthread_mutex_lock(&g_watch_lock);
    aud_core_install_watcher_locked();
    unsigned int event = atomic_exchange(&g_watch_event, 0u);
    if (!g_watch_initialized) {
        event |= AUD_WATCH_EVENT_DEVICE;
    }
    if (event == 0u) {
        pthread_mutex_unlock(&g_watch_lock);
        return;
    }
    AudioDeviceID dev = aud_core_query_default_device();
    double rate = 0.0;
    int alive = 0;
    if (dev != kAudioObjectUnknown) {
        rate = aud_core_query_device_rate(dev);
        alive = aud_core_query_device_alive(dev);
    }
    int changed = dev != g_current_device ? 1 : 0;
    if (!changed) {
        double diff = rate - g_current_rate;
        if (diff > 0.5 || diff < -0.5) {
            changed = 1;
        }
    }
    if (!changed && alive != g_current_alive) {
        changed = 1;
    }
    aud_core_watch_device_locked(dev);
    g_current_device = dev;
    g_current_rate = rate;
    g_current_alive = alive;
    g_watch_initialized = 1;
    if (changed || (event & AUD_WATCH_EVENT_SERVICE) != 0u) {
        atomic_fetch_add(&g_route_generation, 1);
        atomic_fetch_add(&g_route_changes, 1);
    }
    pthread_mutex_unlock(&g_watch_lock);
}

static void aud_core_snapshot(
    AudioDeviceID *out_device,
    double *out_rate,
    int *out_alive
) {
    pthread_mutex_lock(&g_watch_lock);
    if (out_device != NULL) {
        *out_device = g_current_device;
    }
    if (out_rate != NULL) {
        *out_rate = g_current_rate;
    }
    if (out_alive != NULL) {
        *out_alive = g_current_alive;
    }
    pthread_mutex_unlock(&g_watch_lock);
}

static void aud_core_copy_out(AudCoreAudio *ctx, uint8_t *dst, size_t n) {
    size_t first = ctx->ring_cap - ctx->ring_r;
    if (first > n) {
        first = n;
    }
    memcpy(dst, ctx->ring + ctx->ring_r, first);
    if (n > first) {
        memcpy(dst + first, ctx->ring, n - first);
    }
    ctx->ring_r = (ctx->ring_r + n) % ctx->ring_cap;
    ctx->ring_count -= n;
}

static void aud_core_copy_in(AudCoreAudio *ctx, const uint8_t *src, size_t n) {
    size_t first = ctx->ring_cap - ctx->ring_w;
    if (first > n) {
        first = n;
    }
    memcpy(ctx->ring + ctx->ring_w, src, first);
    if (n > first) {
        memcpy(ctx->ring, src + first, n - first);
    }
    ctx->ring_w = (ctx->ring_w + n) % ctx->ring_cap;
    ctx->ring_count += n;
}

static void aud_core_peek_frame(AudCoreAudio *ctx, size_t frame_index, uint8_t *dst) {
    size_t bpf = (size_t)ctx->bytes_per_frame;
    size_t start = (ctx->ring_r + frame_index * bpf) % ctx->ring_cap;
    size_t first = ctx->ring_cap - start;
    if (first >= bpf) {
        memcpy(dst, ctx->ring + start, bpf);
        return;
    }
    memcpy(dst, ctx->ring + start, first);
    memcpy(dst + first, ctx->ring, bpf - first);
}

// Linear-interpolation resampler from the source-rate ring to the device-rate
// AudioQueue. Advances the ring head by whole source frames and carries the
// fractional source phase to the next callback.
static size_t aud_core_fill_resampled_locked(
    AudCoreAudio *ctx,
    uint8_t *dst,
    size_t out_frames
) {
    size_t bpf = (size_t)ctx->bytes_per_frame;
    size_t avail = ctx->ring_count / bpf;
    double pos = ctx->resample_phase;
    double step = ctx->resample_step;
    uint8_t f0[16];
    uint8_t f1[16];
    uint8_t tmp[16];
    size_t filled = 0;
    while (filled < out_frames) {
        size_t idx = (size_t)pos;
        double frac = pos - (double)idx;
        int need_next = frac > 1e-9 ? 1 : 0;
        if (idx >= avail || (need_next && idx + 1 >= avail)) {
            break;
        }
        aud_core_peek_frame(ctx, idx, f0);
        if (need_next) {
            aud_core_peek_frame(ctx, idx + 1, f1);
            memcpy(tmp, f0, bpf);
            uint32_t channels = ctx->bytes_per_frame / 2u;
            for (uint32_t ch = 0; ch < channels; ch++) {
                int16_t s0 = (int16_t)(
                    (uint16_t)f0[ch * 2u]
                    | ((uint16_t)f0[ch * 2u + 1u] << 8)
                );
                int16_t s1 = (int16_t)(
                    (uint16_t)f1[ch * 2u]
                    | ((uint16_t)f1[ch * 2u + 1u] << 8)
                );
                double v = (double)s0 + ((double)s1 - (double)s0) * frac;
                int32_t iv = (int32_t)(v >= 0.0 ? v + 0.5 : v - 0.5);
                if (iv > 32767) {
                    iv = 32767;
                }
                if (iv < -32768) {
                    iv = -32768;
                }
                tmp[ch * 2u] = (uint8_t)((uint32_t)iv & 0xffu);
                tmp[ch * 2u + 1u] = (uint8_t)(((uint32_t)iv >> 8) & 0xffu);
            }
            memcpy(dst + filled * bpf, tmp, bpf);
        } else {
            memcpy(dst + filled * bpf, f0, bpf);
        }
        pos += step;
        filled += 1;
    }
    if (filled < out_frames) {
        memset(dst + filled * bpf, 0, (out_frames - filled) * bpf);
    }
    size_t consume_frames = (size_t)pos;
    if (consume_frames > avail) {
        consume_frames = avail;
    }
    if (consume_frames > 0) {
        size_t bytes = consume_frames * bpf;
        ctx->ring_r = (ctx->ring_r + bytes) % ctx->ring_cap;
        ctx->ring_count -= bytes;
        ctx->bytes_consumed += (uint64_t)bytes;
    }
    ctx->resample_phase = pos - (double)consume_frames;
    if (ctx->resample_phase < 0.0) {
        ctx->resample_phase = 0.0;
    }
    return out_frames - filled;
}

static void aud_core_fill_buffer_locked(
    AudCoreAudio *ctx,
    uint8_t *dst,
    size_t cap,
    int count_underrun
) {
    size_t bpf = (size_t)ctx->bytes_per_frame;
    if (bpf == 0 || cap == 0) {
        return;
    }
    size_t out_frames = cap / bpf;
    size_t useful = out_frames * bpf;
    if (out_frames == 0) {
        memset(dst, 0, cap);
        return;
    }
    if (!ctx->resampling) {
        size_t n = ctx->ring_count < useful ? ctx->ring_count : useful;
        if (n > 0) {
            aud_core_copy_out(ctx, dst, n);
            ctx->bytes_consumed += (uint64_t)n;
        }
        if (n < useful) {
            memset(dst + n, 0, useful - n);
            if (count_underrun) {
                ctx->callback_underrun_frames += (uint64_t)((useful - n) / bpf);
                ctx->callback_underruns += 1;
            }
        }
    } else {
        size_t missing = aud_core_fill_resampled_locked(ctx, dst, out_frames);
        if (missing > 0 && count_underrun) {
            ctx->callback_underrun_frames += (uint64_t)missing;
            ctx->callback_underruns += 1;
        }
    }
    if (cap > useful) {
        memset(dst + useful, 0, cap - useful);
    }
}

// Starts playback once enough audio is queued to cover initial buffer fill and
// callback jitter, so startup silence is not counted as callback underruns.
static void aud_core_start_locked(AudCoreAudio *ctx) {
    if (ctx->started || ctx->failed || ctx->recovering || ctx->queue == NULL) {
        return;
    }
    for (int i = 0; i < 2; i++) {
        AudioQueueBufferRef buffer = ctx->buffers[i];
        if (buffer == NULL) {
            ctx->last_error = -50;
            ctx->failed = 1;
            return;
        }
        size_t cap = (size_t)buffer->mAudioDataBytesCapacity;
        aud_core_fill_buffer_locked(ctx, (uint8_t *)buffer->mAudioData, cap, 0);
        buffer->mAudioDataByteSize = (UInt32)cap;
        OSStatus st = AudioQueueEnqueueBuffer(ctx->queue, buffer, 0, NULL);
        if (st != noErr && st != -66633) { // kAudioQueueErr_EnqueueDuringReset tolerated
            ctx->last_error = (int64_t)st;
            g_last_error = (int64_t)st;
            ctx->failed = 1;
            return;
        }
    }
    OSStatus st = AudioQueueStart(ctx->queue, NULL);
    if (st != noErr) {
        ctx->last_error = (int64_t)st;
        g_last_error = (int64_t)st;
        ctx->failed = 1;
        return;
    }
    ctx->started = 1;
}

static size_t aud_core_start_threshold_frames(AudCoreAudio *ctx) {
    size_t base = (size_t)ctx->buffer_frames * 4u;
    size_t frames = base;
    if (ctx->resampling && ctx->device_rate > 0u && ctx->source_rate > 0.0) {
        double ratio = (double)base * ctx->source_rate / (double)ctx->device_rate;
        size_t scaled = (size_t)(ratio + 0.5);
        if (scaled > frames) {
            frames = scaled;
        }
    }
    size_t max_frames = ctx->bytes_per_frame > 0
        ? ctx->ring_cap / (size_t)ctx->bytes_per_frame
        : 0u;
    if (frames > max_frames) {
        frames = max_frames;
    }
    if (frames == 0u) {
        frames = 1u;
    }
    return frames;
}

static void aud_core_callback(
    void *user,
    AudioQueueRef queue,
    AudioQueueBufferRef buffer
) {
    AudCoreAudio *ctx = (AudCoreAudio *)user;
    if (ctx == NULL) {
        return;
    }
    size_t cap = (size_t)buffer->mAudioDataBytesCapacity;
    pthread_mutex_lock(&ctx->lock);
    if (!ctx->open || ctx->failed || ctx->recovering) {
        pthread_mutex_unlock(&ctx->lock);
        return;
    }
    aud_core_fill_buffer_locked(ctx, (uint8_t *)buffer->mAudioData, cap, 1);
    ctx->callbacks += 1;
    pthread_mutex_unlock(&ctx->lock);
    buffer->mAudioDataByteSize = (UInt32)cap;
    OSStatus st = AudioQueueEnqueueBuffer(queue, buffer, 0, NULL);
    if (st != noErr && st != -66633) {
        pthread_mutex_lock(&ctx->lock);
        if (ctx->open && !ctx->recovering) {
            ctx->last_error = (int64_t)st;
            g_last_error = (int64_t)st;
            ctx->failed = 1;
        }
        pthread_mutex_unlock(&ctx->lock);
    }
}

static int aud_core_build_queue(
    AudCoreAudio *ctx,
    double device_rate,
    AudioQueueRef *out_queue,
    AudioQueueBufferRef out_buffers[2],
    double *out_queue_rate,
    int64_t *out_error
) {
    double queue_rate = device_rate > 0.0 ? device_rate : ctx->source_rate;
    if (queue_rate < 1.0) {
        queue_rate = ctx->source_rate;
    }
    if (queue_rate < 1.0) {
        *out_error = -50;
        return 0;
    }
    AudioStreamBasicDescription asbd;
    memset(&asbd, 0, sizeof(asbd));
    asbd.mSampleRate = queue_rate;
    asbd.mFormatID = kAudioFormatLinearPCM;
    asbd.mFormatFlags = kLinearPCMFormatFlagIsSignedInteger | kLinearPCMFormatFlagIsPacked;
    asbd.mBytesPerPacket = ctx->bytes_per_frame;
    asbd.mFramesPerPacket = 1;
    asbd.mBytesPerFrame = ctx->bytes_per_frame;
    asbd.mChannelsPerFrame = ctx->bytes_per_frame / 2u;
    asbd.mBitsPerChannel = 16;
    asbd.mReserved = 0;

    AudioQueueRef queue = NULL;
    OSStatus st = AudioQueueNewOutput(
        &asbd,
        aud_core_callback,
        ctx,
        NULL,
        NULL,
        0,
        &queue
    );
    if (st != noErr || queue == NULL) {
        *out_error = (int64_t)st;
        return 0;
    }
    UInt32 buffer_bytes = ctx->buffer_frames * ctx->bytes_per_frame;
    for (int i = 0; i < 2; i++) {
        st = AudioQueueAllocateBuffer(queue, buffer_bytes, &out_buffers[i]);
        if (st != noErr || out_buffers[i] == NULL) {
            *out_error = (int64_t)st;
            AudioQueueDispose(queue, true);
            out_buffers[0] = NULL;
            out_buffers[1] = NULL;
            return 0;
        }
        memset(out_buffers[i]->mAudioData, 0, buffer_bytes);
        out_buffers[i]->mAudioDataByteSize = buffer_bytes;
    }
    *out_queue = queue;
    *out_queue_rate = queue_rate;
    return 1;
}

int64_t aud_native_available(void) {
    return 1;
}

int64_t aud_native_last_error(void) {
    return g_last_error;
}

int64_t aud_native_open(
    double sample_rate,
    uint32_t channels,
    uint32_t buffer_frames,
    uint32_t ring_bytes
) {
    g_last_error = 0;
    if (sample_rate <= 0.0 || (channels != 1 && channels != 2) || buffer_frames == 0) {
        g_last_error = -50; // paramErr
        return 0;
    }
    AudCoreAudio *ctx = (AudCoreAudio *)calloc(1, sizeof(AudCoreAudio));
    if (ctx == NULL) {
        g_last_error = -108; // memFullErr
        return 0;
    }
    ctx->bytes_per_frame = channels * 2u;
    ctx->buffer_frames = buffer_frames;
    ctx->source_rate = sample_rate;
    ctx->resample_step = 1.0;
    ctx->ring_cap = ring_bytes == 0 ? 262144u : (size_t)ring_bytes;
    size_t min_ring = (size_t)ctx->bytes_per_frame * (size_t)buffer_frames * 4u;
    size_t min_frames_ring = (size_t)ctx->bytes_per_frame * 64u;
    if (min_ring < min_frames_ring) {
        min_ring = min_frames_ring;
    }
    if (ctx->ring_cap < min_ring) {
        ctx->ring_cap = min_ring;
    }
    ctx->ring_cap -= ctx->ring_cap % (size_t)ctx->bytes_per_frame;
    if (ctx->ring_cap == 0) {
        ctx->ring_cap = min_ring;
    }
    ctx->ring = (uint8_t *)calloc(1, ctx->ring_cap);
    if (ctx->ring == NULL) {
        free(ctx);
        g_last_error = -108;
        return 0;
    }
    if (pthread_mutex_init(&ctx->lock, NULL) != 0) {
        free(ctx->ring);
        free(ctx);
        g_last_error = -108;
        return 0;
    }

    aud_core_sync_watcher();
    AudioDeviceID dev = kAudioObjectUnknown;
    double device_rate = 0.0;
    int alive = 0;
    aud_core_snapshot(&dev, &device_rate, &alive);
    if (device_rate <= 0.0) {
        device_rate = sample_rate;
    }

    AudioQueueRef queue = NULL;
    AudioQueueBufferRef buffers[2] = {NULL, NULL};
    double queue_rate = sample_rate;
    int64_t build_error = 0;
    if (!aud_core_build_queue(ctx, device_rate, &queue, buffers, &queue_rate, &build_error)) {
        g_last_error = build_error;
        pthread_mutex_destroy(&ctx->lock);
        free(ctx->ring);
        free(ctx);
        return 0;
    }
    pthread_mutex_lock(&ctx->lock);
    ctx->queue = queue;
    ctx->buffers[0] = buffers[0];
    ctx->buffers[1] = buffers[1];
    ctx->device_id = dev;
    ctx->device_rate = (uint64_t)(queue_rate + 0.5);
    double diff = queue_rate - ctx->source_rate;
    if (diff > 0.5 || diff < -0.5) {
        ctx->resampling = 1;
        ctx->resample_step = ctx->source_rate / queue_rate;
    } else {
        ctx->resampling = 0;
        ctx->resample_step = 1.0;
    }
    ctx->resample_phase = 0.0;
    ctx->route_generation = atomic_load(&g_route_generation);
    ctx->open = 1;
    ctx->started = 0;
    ctx->failed = 0;
    ctx->recovering = 0;
    ctx->last_error = 0;
    pthread_mutex_unlock(&ctx->lock);
    return (int64_t)(intptr_t)ctx;
}

uint64_t aud_native_write(int64_t handle, const uint8_t *pcm, size_t len) {
    if (handle == 0 || pcm == NULL || len == 0) {
        return 0;
    }
    AudCoreAudio *ctx = (AudCoreAudio *)(intptr_t)handle;
    pthread_mutex_lock(&ctx->lock);
    if (!ctx->open || ctx->failed || ctx->recovering) {
        pthread_mutex_unlock(&ctx->lock);
        return 0;
    }
    size_t want = len;
    size_t avail = ctx->ring_cap - ctx->ring_count;
    if (want > avail) {
        want = avail;
    }
    if (ctx->bytes_per_frame > 0) {
        want -= want % ctx->bytes_per_frame;
    }
    if (want > 0) {
        aud_core_copy_in(ctx, pcm, want);
        ctx->bytes_written += want;
    }
    if (want < len) {
        ctx->bytes_dropped += len - want;
    }
    if (!ctx->started && want > 0) {
        size_t threshold = aud_core_start_threshold_frames(ctx)
            * (size_t)ctx->bytes_per_frame;
        if (threshold == 0) {
            threshold = (size_t)ctx->bytes_per_frame;
        }
        if (ctx->ring_count >= threshold) {
            aud_core_start_locked(ctx);
        }
    }
    pthread_mutex_unlock(&ctx->lock);
    return (uint64_t)want;
}

void aud_native_close(int64_t handle) {
    if (handle == 0) {
        return;
    }
    AudCoreAudio *ctx = (AudCoreAudio *)(intptr_t)handle;
    pthread_mutex_lock(&ctx->lock);
    ctx->open = 0;
    int was_started = ctx->started;
    ctx->started = 0;
    AudioQueueRef queue = ctx->queue;
    ctx->queue = NULL;
    ctx->buffers[0] = NULL;
    ctx->buffers[1] = NULL;
    pthread_mutex_unlock(&ctx->lock);
    if (queue != NULL) {
        if (was_started) {
            AudioQueueStop(queue, true);
        }
        AudioQueueDispose(queue, true);
    }
    pthread_mutex_destroy(&ctx->lock);
    free(ctx->ring);
    ctx->ring = NULL;
    free(ctx);
}

uint64_t aud_native_status(int64_t handle) {
    if (handle == 0) {
        return 0;
    }
    AudCoreAudio *ctx = (AudCoreAudio *)(intptr_t)handle;
    pthread_mutex_lock(&ctx->lock);
    uint64_t open = (ctx->open && !ctx->failed) ? 1u : 0u;
    pthread_mutex_unlock(&ctx->lock);
    return open;
}

uint64_t aud_native_underrun_frames(int64_t handle) {
    if (handle == 0) {
        return 0;
    }
    AudCoreAudio *ctx = (AudCoreAudio *)(intptr_t)handle;
    pthread_mutex_lock(&ctx->lock);
    uint64_t frames = ctx->callback_underrun_frames;
    pthread_mutex_unlock(&ctx->lock);
    return frames;
}

uint64_t aud_native_underrun_events(int64_t handle) {
    if (handle == 0) {
        return 0;
    }
    AudCoreAudio *ctx = (AudCoreAudio *)(intptr_t)handle;
    pthread_mutex_lock(&ctx->lock);
    uint64_t events = ctx->callback_underruns;
    pthread_mutex_unlock(&ctx->lock);
    return events;
}

uint64_t aud_native_queued_bytes(int64_t handle) {
    if (handle == 0) {
        return 0;
    }
    AudCoreAudio *ctx = (AudCoreAudio *)(intptr_t)handle;
    pthread_mutex_lock(&ctx->lock);
    uint64_t bytes = (uint64_t)ctx->ring_count;
    pthread_mutex_unlock(&ctx->lock);
    return bytes;
}

uint64_t aud_native_consumed_bytes(int64_t handle) {
    if (handle == 0) {
        return 0;
    }
    AudCoreAudio *ctx = (AudCoreAudio *)(intptr_t)handle;
    pthread_mutex_lock(&ctx->lock);
    uint64_t bytes = ctx->bytes_consumed;
    pthread_mutex_unlock(&ctx->lock);
    return bytes;
}

uint64_t aud_native_dropped_bytes(int64_t handle) {
    if (handle == 0) {
        return 0;
    }
    AudCoreAudio *ctx = (AudCoreAudio *)(intptr_t)handle;
    pthread_mutex_lock(&ctx->lock);
    uint64_t bytes = ctx->bytes_dropped;
    pthread_mutex_unlock(&ctx->lock);
    return bytes;
}

uint64_t aud_native_callbacks(int64_t handle) {
    if (handle == 0) {
        return 0;
    }
    AudCoreAudio *ctx = (AudCoreAudio *)(intptr_t)handle;
    pthread_mutex_lock(&ctx->lock);
    uint64_t callbacks = ctx->callbacks;
    pthread_mutex_unlock(&ctx->lock);
    return callbacks;
}

uint64_t aud_native_ring_capacity(int64_t handle) {
    if (handle == 0) {
        return 0;
    }
    AudCoreAudio *ctx = (AudCoreAudio *)(intptr_t)handle;
    pthread_mutex_lock(&ctx->lock);
    uint64_t capacity = (uint64_t)ctx->ring_cap;
    pthread_mutex_unlock(&ctx->lock);
    return capacity;
}

uint64_t aud_native_failed(int64_t handle) {
    if (handle == 0) {
        return 0;
    }
    AudCoreAudio *ctx = (AudCoreAudio *)(intptr_t)handle;
    pthread_mutex_lock(&ctx->lock);
    uint64_t failed = ctx->failed ? 1u : 0u;
    pthread_mutex_unlock(&ctx->lock);
    return failed;
}

uint64_t aud_native_error_code(int64_t handle) {
    if (handle == 0) {
        return 0;
    }
    AudCoreAudio *ctx = (AudCoreAudio *)(intptr_t)handle;
    pthread_mutex_lock(&ctx->lock);
    uint64_t code = (uint64_t)ctx->last_error;
    pthread_mutex_unlock(&ctx->lock);
    return code;
}

uint64_t aud_native_default_device_id(void) {
    aud_core_sync_watcher();
    AudioDeviceID dev = kAudioObjectUnknown;
    aud_core_snapshot(&dev, NULL, NULL);
    return (uint64_t)dev;
}

uint64_t aud_native_default_device_rate(void) {
    aud_core_sync_watcher();
    double rate = 0.0;
    aud_core_snapshot(NULL, &rate, NULL);
    if (rate <= 0.0) {
        return 0u;
    }
    return (uint64_t)(rate + 0.5);
}

uint64_t aud_native_default_device_alive(void) {
    aud_core_sync_watcher();
    int alive = 0;
    aud_core_snapshot(NULL, NULL, &alive);
    return alive != 0 ? 1u : 0u;
}

uint64_t aud_native_default_device_name(uint8_t *out, size_t len) {
    aud_core_sync_watcher();
    AudioDeviceID dev = kAudioObjectUnknown;
    aud_core_snapshot(&dev, NULL, NULL);
    return aud_core_query_device_name(dev, out, len);
}

uint64_t aud_native_route_changes(void) {
    aud_core_sync_watcher();
    return atomic_load(&g_route_changes);
}

uint64_t aud_native_device_id(int64_t handle) {
    if (handle == 0) {
        return 0;
    }
    AudCoreAudio *ctx = (AudCoreAudio *)(intptr_t)handle;
    pthread_mutex_lock(&ctx->lock);
    uint64_t id = (uint64_t)ctx->device_id;
    pthread_mutex_unlock(&ctx->lock);
    return id;
}

uint64_t aud_native_device_rate(int64_t handle) {
    if (handle == 0) {
        return 0;
    }
    AudCoreAudio *ctx = (AudCoreAudio *)(intptr_t)handle;
    pthread_mutex_lock(&ctx->lock);
    uint64_t rate = ctx->device_rate;
    pthread_mutex_unlock(&ctx->lock);
    return rate;
}

uint64_t aud_native_source_rate(int64_t handle) {
    if (handle == 0) {
        return 0;
    }
    AudCoreAudio *ctx = (AudCoreAudio *)(intptr_t)handle;
    pthread_mutex_lock(&ctx->lock);
    double rate = ctx->source_rate;
    pthread_mutex_unlock(&ctx->lock);
    if (rate <= 0.0) {
        return 0u;
    }
    return (uint64_t)(rate + 0.5);
}

uint64_t aud_native_route_events(int64_t handle) {
    if (handle == 0) {
        return 0;
    }
    AudCoreAudio *ctx = (AudCoreAudio *)(intptr_t)handle;
    pthread_mutex_lock(&ctx->lock);
    uint64_t events = ctx->route_events;
    pthread_mutex_unlock(&ctx->lock);
    return events;
}

uint64_t aud_native_rebuilds(int64_t handle) {
    if (handle == 0) {
        return 0;
    }
    AudCoreAudio *ctx = (AudCoreAudio *)(intptr_t)handle;
    pthread_mutex_lock(&ctx->lock);
    uint64_t count = ctx->rebuilds;
    pthread_mutex_unlock(&ctx->lock);
    return count;
}

uint64_t aud_native_rebuild_failures(int64_t handle) {
    if (handle == 0) {
        return 0;
    }
    AudCoreAudio *ctx = (AudCoreAudio *)(intptr_t)handle;
    pthread_mutex_lock(&ctx->lock);
    uint64_t count = ctx->rebuild_failures;
    pthread_mutex_unlock(&ctx->lock);
    return count;
}

uint64_t aud_native_needs_restart(int64_t handle) {
    if (handle == 0) {
        return 0;
    }
    AudCoreAudio *ctx = (AudCoreAudio *)(intptr_t)handle;
    aud_core_sync_watcher();
    uint64_t generation = atomic_load(&g_route_generation);
    int need = 0;
    AudioQueueRef queue = NULL;
    int started = 0;
    pthread_mutex_lock(&ctx->lock);
    if (!ctx->open || ctx->failed || ctx->recovering) {
        need = 1;
    } else if (ctx->route_generation != generation) {
        need = 1;
    }
    queue = ctx->queue;
    started = ctx->started;
    pthread_mutex_unlock(&ctx->lock);
    if (!need && started && queue != NULL) {
        UInt32 running = 0;
        UInt32 size = (UInt32)sizeof(running);
        OSStatus st = AudioQueueGetProperty(
            queue,
            kAudioQueueProperty_IsRunning,
            &running,
            &size
        );
        if (st == noErr && running == 0) {
            need = 1;
        }
    }
    if (need) {
        pthread_mutex_lock(&ctx->lock);
        if (ctx->open && !ctx->recovering) {
            ctx->recovering = 1;
            ctx->route_events += 1;
        }
        pthread_mutex_unlock(&ctx->lock);
    }
    return need != 0 ? 1u : 0u;
}

uint64_t aud_native_rebuild(int64_t handle) {
    if (handle == 0) {
        return 0;
    }
    AudCoreAudio *ctx = (AudCoreAudio *)(intptr_t)handle;
    aud_core_sync_watcher();
    pthread_mutex_lock(&ctx->lock);
    ctx->rebuilds += 1;
    ctx->recovering = 1;
    int was_started = ctx->started;
    ctx->started = 0;
    ctx->open = 0;
    AudioQueueRef old_queue = ctx->queue;
    ctx->queue = NULL;
    ctx->buffers[0] = NULL;
    ctx->buffers[1] = NULL;
    pthread_mutex_unlock(&ctx->lock);

    if (old_queue != NULL) {
        if (was_started) {
            AudioQueueStop(old_queue, true);
        }
        AudioQueueDispose(old_queue, true);
    }

    AudioDeviceID dev = kAudioObjectUnknown;
    double device_rate = 0.0;
    int alive = 0;
    aud_core_snapshot(&dev, &device_rate, &alive);
    if (dev == kAudioObjectUnknown || !alive) {
        pthread_mutex_lock(&ctx->lock);
        ctx->failed = 1;
        ctx->last_error = -50;
        ctx->recovering = 1;
        ctx->rebuild_failures += 1;
        pthread_mutex_unlock(&ctx->lock);
        g_last_error = -50;
        return 0;
    }
    if (device_rate <= 0.0) {
        device_rate = ctx->source_rate;
    }
    AudioQueueRef queue = NULL;
    AudioQueueBufferRef buffers[2] = {NULL, NULL};
    double queue_rate = ctx->source_rate;
    int64_t build_error = 0;
    if (!aud_core_build_queue(
            ctx,
            device_rate,
            &queue,
            buffers,
            &queue_rate,
            &build_error
        )) {
        pthread_mutex_lock(&ctx->lock);
        ctx->failed = 1;
        ctx->last_error = build_error;
        ctx->recovering = 1;
        ctx->rebuild_failures += 1;
        pthread_mutex_unlock(&ctx->lock);
        g_last_error = build_error;
        return 0;
    }
    pthread_mutex_lock(&ctx->lock);
    ctx->queue = queue;
    ctx->buffers[0] = buffers[0];
    ctx->buffers[1] = buffers[1];
    ctx->device_id = dev;
    ctx->device_rate = (uint64_t)(queue_rate + 0.5);
    double diff = queue_rate - ctx->source_rate;
    if (diff > 0.5 || diff < -0.5) {
        ctx->resampling = 1;
        ctx->resample_step = ctx->source_rate / queue_rate;
    } else {
        ctx->resampling = 0;
        ctx->resample_step = 1.0;
    }
    ctx->resample_phase = 0.0;
    ctx->route_generation = atomic_load(&g_route_generation);
    ctx->started = 0;
    ctx->failed = 0;
    ctx->last_error = 0;
    ctx->recovering = 0;
    ctx->open = 1;
    pthread_mutex_unlock(&ctx->lock);
    return 1;
}

#elif defined(__linux__)

#include <alsa/asoundlib.h>
#include <pthread.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

typedef struct AudAlsa {
    snd_pcm_t *pcm;
    pthread_mutex_t lock;
    uint32_t bytes_per_frame;
    uint32_t buffer_frames;
    uint32_t sample_rate;
    uint64_t callback_underruns;
    uint64_t callback_underrun_frames;
    uint64_t bytes_written;
    uint64_t bytes_dropped;
    uint64_t write_calls;
    uint64_t callbacks;
    int failed;
    int open;
} AudAlsa;

static int64_t g_last_error = 0;

int64_t aud_native_available(void) { return 1; }

int64_t aud_native_last_error(void) { return g_last_error; }

int64_t aud_native_open(
    double sample_rate,
    uint32_t channels,
    uint32_t buffer_frames,
    uint32_t ring_bytes
) {
    (void)ring_bytes;
    g_last_error = 0;
    if (sample_rate <= 0.0 || (channels != 1 && channels != 2) || buffer_frames == 0) {
        g_last_error = -22; // EINVAL
        return 0;
    }
    AudAlsa *ctx = (AudAlsa *)calloc(1, sizeof(AudAlsa));
    if (ctx == NULL) {
        g_last_error = -12; // ENOMEM
        return 0;
    }
    ctx->bytes_per_frame = channels * 2u;
    ctx->buffer_frames = buffer_frames;
    ctx->sample_rate = (uint32_t)(sample_rate + 0.5);
    if (pthread_mutex_init(&ctx->lock, NULL) != 0) {
        free(ctx);
        g_last_error = -12;
        return 0;
    }
    snd_pcm_t *pcm = NULL;
    int err = snd_pcm_open(&pcm, "default", SND_PCM_STREAM_PLAYBACK, 0);
    if (err < 0 || pcm == NULL) {
        g_last_error = (int64_t)err;
        pthread_mutex_destroy(&ctx->lock);
        free(ctx);
        return 0;
    }
    unsigned int rate = (unsigned int)(sample_rate + 0.5);
    err = snd_pcm_set_params(
        pcm,
        SND_PCM_FORMAT_S16_LE,
        SND_PCM_ACCESS_RW_INTERLEAVED,
        channels,
        rate,
        1, // allow resampling when the device rate differs
        50000u // 50 ms latency target
    );
    if (err < 0) {
        g_last_error = (int64_t)err;
        snd_pcm_close(pcm);
        pthread_mutex_destroy(&ctx->lock);
        free(ctx);
        return 0;
    }
    snd_pcm_nonblock(pcm, 1);
    err = snd_pcm_prepare(pcm);
    if (err < 0) {
        g_last_error = (int64_t)err;
        snd_pcm_close(pcm);
        pthread_mutex_destroy(&ctx->lock);
        free(ctx);
        return 0;
    }
    ctx->pcm = pcm;
    ctx->open = 1;
    return (int64_t)(intptr_t)ctx;
}

uint64_t aud_native_write(int64_t handle, const uint8_t *pcm, size_t len) {
    if (handle == 0 || pcm == NULL || len == 0) {
        return 0;
    }
    AudAlsa *ctx = (AudAlsa *)(intptr_t)handle;
    pthread_mutex_lock(&ctx->lock);
    if (!ctx->open || ctx->pcm == NULL) {
        pthread_mutex_unlock(&ctx->lock);
        return 0;
    }
    size_t want = len - (len % ctx->bytes_per_frame);
    if (want == 0) {
        pthread_mutex_unlock(&ctx->lock);
        return 0;
    }
    ctx->write_calls += 1;
    ctx->callbacks += 1;
    snd_pcm_sframes_t avail = snd_pcm_avail_update(ctx->pcm);
    if (avail < 0) {
        int rec = snd_pcm_recover(ctx->pcm, (int)avail, 1);
        if (rec < 0) {
            ctx->bytes_dropped += len;
            ctx->failed = 1;
            pthread_mutex_unlock(&ctx->lock);
            return 0;
        }
        ctx->callback_underrun_frames += ctx->buffer_frames;
        ctx->callback_underruns += 1;
        avail = snd_pcm_avail_update(ctx->pcm);
    }
    if (avail <= 0) {
        ctx->bytes_dropped += len;
        pthread_mutex_unlock(&ctx->lock);
        return 0;
    }
    size_t avail_bytes = (size_t)avail * (size_t)ctx->bytes_per_frame;
    if (want > avail_bytes) {
        want = avail_bytes;
    }
    snd_pcm_uframes_t frames = (snd_pcm_uframes_t)(want / ctx->bytes_per_frame);
    snd_pcm_sframes_t wrote = snd_pcm_writei(ctx->pcm, pcm, frames);
    if (wrote < 0) {
        int rec = snd_pcm_recover(ctx->pcm, (int)wrote, 1);
        if (rec < 0) {
            ctx->bytes_dropped += len;
            ctx->failed = 1;
            pthread_mutex_unlock(&ctx->lock);
            return 0;
        }
        ctx->callback_underrun_frames += ctx->buffer_frames;
        ctx->callback_underruns += 1;
        wrote = snd_pcm_writei(ctx->pcm, pcm, frames);
        if (wrote < 0) {
            ctx->bytes_dropped += len;
            ctx->failed = 1;
            pthread_mutex_unlock(&ctx->lock);
            return 0;
        }
    }
    size_t accepted = (size_t)wrote * (size_t)ctx->bytes_per_frame;
    if (accepted > len) {
        accepted = len;
    }
    ctx->bytes_written += accepted;
    if (accepted < len) {
        ctx->bytes_dropped += len - accepted;
    }
    pthread_mutex_unlock(&ctx->lock);
    return (uint64_t)accepted;
}

void aud_native_close(int64_t handle) {
    if (handle == 0) {
        return;
    }
    AudAlsa *ctx = (AudAlsa *)(intptr_t)handle;
    pthread_mutex_lock(&ctx->lock);
    ctx->open = 0;
    snd_pcm_t *pcm = ctx->pcm;
    ctx->pcm = NULL;
    pthread_mutex_unlock(&ctx->lock);
    if (pcm != NULL) {
        snd_pcm_drain(pcm);
        snd_pcm_close(pcm);
    }
    pthread_mutex_destroy(&ctx->lock);
    free(ctx);
}

uint64_t aud_native_status(int64_t handle) {
    if (handle == 0) {
        return 0;
    }
    AudAlsa *ctx = (AudAlsa *)(intptr_t)handle;
    pthread_mutex_lock(&ctx->lock);
    uint64_t open = (ctx->open && !ctx->failed) ? 1u : 0u;
    pthread_mutex_unlock(&ctx->lock);
    return open;
}

uint64_t aud_native_underrun_frames(int64_t handle) {
    if (handle == 0) {
        return 0;
    }
    AudAlsa *ctx = (AudAlsa *)(intptr_t)handle;
    pthread_mutex_lock(&ctx->lock);
    uint64_t frames = ctx->callback_underrun_frames;
    pthread_mutex_unlock(&ctx->lock);
    return frames;
}

uint64_t aud_native_underrun_events(int64_t handle) {
    if (handle == 0) {
        return 0;
    }
    AudAlsa *ctx = (AudAlsa *)(intptr_t)handle;
    pthread_mutex_lock(&ctx->lock);
    uint64_t events = ctx->callback_underruns;
    pthread_mutex_unlock(&ctx->lock);
    return events;
}

uint64_t aud_native_queued_bytes(int64_t handle) {
    if (handle == 0) {
        return 0;
    }
    AudAlsa *ctx = (AudAlsa *)(intptr_t)handle;
    pthread_mutex_lock(&ctx->lock);
    uint64_t bytes = 0;
    if (ctx->open && ctx->pcm != NULL) {
        snd_pcm_sframes_t delay = 0;
        if (snd_pcm_delay(ctx->pcm, &delay) >= 0 && delay > 0) {
            bytes = (uint64_t)delay * (uint64_t)ctx->bytes_per_frame;
        }
    }
    pthread_mutex_unlock(&ctx->lock);
    return bytes;
}

uint64_t aud_native_consumed_bytes(int64_t handle) {
    if (handle == 0) {
        return 0;
    }
    AudAlsa *ctx = (AudAlsa *)(intptr_t)handle;
    pthread_mutex_lock(&ctx->lock);
    uint64_t consumed = ctx->bytes_written;
    if (ctx->open && ctx->pcm != NULL) {
        snd_pcm_sframes_t delay = 0;
        if (snd_pcm_delay(ctx->pcm, &delay) >= 0 && delay > 0) {
            uint64_t queued = (uint64_t)delay * (uint64_t)ctx->bytes_per_frame;
            consumed = queued < consumed ? consumed - queued : 0u;
        }
    }
    pthread_mutex_unlock(&ctx->lock);
    return consumed;
}

uint64_t aud_native_dropped_bytes(int64_t handle) {
    if (handle == 0) {
        return 0;
    }
    AudAlsa *ctx = (AudAlsa *)(intptr_t)handle;
    pthread_mutex_lock(&ctx->lock);
    uint64_t bytes = ctx->bytes_dropped;
    pthread_mutex_unlock(&ctx->lock);
    return bytes;
}

uint64_t aud_native_callbacks(int64_t handle) {
    if (handle == 0) {
        return 0;
    }
    AudAlsa *ctx = (AudAlsa *)(intptr_t)handle;
    pthread_mutex_lock(&ctx->lock);
    uint64_t callbacks = ctx->callbacks;
    pthread_mutex_unlock(&ctx->lock);
    return callbacks;
}

uint64_t aud_native_ring_capacity(int64_t handle) {
    if (handle == 0) {
        return 0;
    }
    AudAlsa *ctx = (AudAlsa *)(intptr_t)handle;
    pthread_mutex_lock(&ctx->lock);
    uint64_t capacity = (uint64_t)ctx->buffer_frames * (uint64_t)ctx->bytes_per_frame;
    pthread_mutex_unlock(&ctx->lock);
    return capacity;
}

uint64_t aud_native_failed(int64_t handle) {
    if (handle == 0) {
        return 0;
    }
    AudAlsa *ctx = (AudAlsa *)(intptr_t)handle;
    pthread_mutex_lock(&ctx->lock);
    uint64_t failed = ctx->failed ? 1u : 0u;
    pthread_mutex_unlock(&ctx->lock);
    return failed;
}

uint64_t aud_native_error_code(int64_t handle) {
    (void)handle;
    return (uint64_t)g_last_error;
}

uint64_t aud_native_default_device_id(void) { return 0; }
uint64_t aud_native_default_device_rate(void) { return 0; }
uint64_t aud_native_default_device_alive(void) { return 0; }
uint64_t aud_native_default_device_name(uint8_t *out, size_t len) {
    (void)out;
    (void)len;
    return 0;
}
uint64_t aud_native_route_changes(void) { return 0; }

uint64_t aud_native_device_id(int64_t handle) {
    (void)handle;
    return 0;
}

uint64_t aud_native_device_rate(int64_t handle) {
    if (handle == 0) {
        return 0;
    }
    AudAlsa *ctx = (AudAlsa *)(intptr_t)handle;
    pthread_mutex_lock(&ctx->lock);
    uint64_t rate = (uint64_t)ctx->sample_rate;
    pthread_mutex_unlock(&ctx->lock);
    return rate;
}

uint64_t aud_native_source_rate(int64_t handle) {
    return aud_native_device_rate(handle);
}

uint64_t aud_native_route_events(int64_t handle) {
    (void)handle;
    return 0;
}

uint64_t aud_native_rebuilds(int64_t handle) {
    (void)handle;
    return 0;
}

uint64_t aud_native_rebuild_failures(int64_t handle) {
    (void)handle;
    return 0;
}

uint64_t aud_native_needs_restart(int64_t handle) {
    if (handle == 0) {
        return 0;
    }
    AudAlsa *ctx = (AudAlsa *)(intptr_t)handle;
    pthread_mutex_lock(&ctx->lock);
    int need = ctx->failed ? 1 : 0;
    pthread_mutex_unlock(&ctx->lock);
    return need != 0 ? 1u : 0u;
}

uint64_t aud_native_rebuild(int64_t handle) {
    (void)handle;
    return 0;
}

#else

#include <stddef.h>
#include <stdint.h>

int64_t aud_native_available(void) { return 0; }
int64_t aud_native_last_error(void) { return 0; }
int64_t aud_native_open(double sample_rate, uint32_t channels, uint32_t buffer_frames, uint32_t ring_bytes) {
    (void)sample_rate;
    (void)channels;
    (void)buffer_frames;
    (void)ring_bytes;
    return 0;
}
uint64_t aud_native_write(int64_t handle, const uint8_t *pcm, size_t len) {
    (void)handle;
    (void)pcm;
    (void)len;
    return 0;
}
void aud_native_close(int64_t handle) { (void)handle; }
uint64_t aud_native_status(int64_t handle) { (void)handle; return 0; }
uint64_t aud_native_underrun_frames(int64_t handle) { (void)handle; return 0; }
uint64_t aud_native_underrun_events(int64_t handle) { (void)handle; return 0; }
uint64_t aud_native_queued_bytes(int64_t handle) { (void)handle; return 0; }
uint64_t aud_native_consumed_bytes(int64_t handle) { (void)handle; return 0; }
uint64_t aud_native_dropped_bytes(int64_t handle) { (void)handle; return 0; }
uint64_t aud_native_callbacks(int64_t handle) { (void)handle; return 0; }
uint64_t aud_native_ring_capacity(int64_t handle) { (void)handle; return 0; }
uint64_t aud_native_failed(int64_t handle) { (void)handle; return 0; }
uint64_t aud_native_error_code(int64_t handle) { (void)handle; return 0; }
uint64_t aud_native_default_device_id(void) { return 0; }
uint64_t aud_native_default_device_rate(void) { return 0; }
uint64_t aud_native_default_device_alive(void) { return 0; }
uint64_t aud_native_default_device_name(uint8_t *out, size_t len) {
    (void)out;
    (void)len;
    return 0;
}
uint64_t aud_native_route_changes(void) { return 0; }
uint64_t aud_native_device_id(int64_t handle) { (void)handle; return 0; }
uint64_t aud_native_device_rate(int64_t handle) { (void)handle; return 0; }
uint64_t aud_native_source_rate(int64_t handle) { (void)handle; return 0; }
uint64_t aud_native_route_events(int64_t handle) { (void)handle; return 0; }
uint64_t aud_native_rebuilds(int64_t handle) { (void)handle; return 0; }
uint64_t aud_native_rebuild_failures(int64_t handle) { (void)handle; return 0; }
uint64_t aud_native_needs_restart(int64_t handle) { (void)handle; return 0; }
uint64_t aud_native_rebuild(int64_t handle) { (void)handle; return 0; }

#endif
