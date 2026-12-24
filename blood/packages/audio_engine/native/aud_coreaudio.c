// Guarded native audio output shim for `classicuo.audio_engine`.
//
// macOS: CoreAudio AudioQueue over 16-bit signed LE PCM. A C-only output
// callback drains a ring buffer filled by `aud_native_write`; the callback
// never calls into Blood, so no foreign-thread runtime entry is needed.
// Linux: ALSA `default` PCM with non-blocking interleaved S16_LE writes,
// `snd_pcm_recover` on underrun and drain/close on shutdown.
// Other platforms compile the same symbols as guarded stubs returning 0.

#if defined(__APPLE__)
#include <AudioToolbox/AudioToolbox.h>
#include <CoreAudio/CoreAudio.h>
#include <pthread.h>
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
} AudCoreAudio;

static int64_t g_last_error = 0;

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

// Starts playback once enough audio is queued to cover initial buffer fill and
// callback jitter, so startup silence is not counted as callback underruns.
static void aud_core_start_locked(AudCoreAudio *ctx) {
    if (ctx->started || ctx->failed || ctx->queue == NULL) {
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
        size_t n = ctx->ring_count < cap ? ctx->ring_count : cap;
        if (n > 0) {
            aud_core_copy_out(ctx, (uint8_t *)buffer->mAudioData, n);
            ctx->bytes_consumed += (uint64_t)n;
        }
        if (n < cap) {
            memset((uint8_t *)buffer->mAudioData + n, 0, cap - n);
        }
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
    if (!ctx->open || ctx->failed) {
        pthread_mutex_unlock(&ctx->lock);
        return;
    }
    size_t n = ctx->ring_count < cap ? ctx->ring_count : cap;
    if (n > 0) {
        aud_core_copy_out(ctx, (uint8_t *)buffer->mAudioData, n);
        ctx->bytes_consumed += (uint64_t)n;
    }
    if (n < cap) {
        memset((uint8_t *)buffer->mAudioData + n, 0, cap - n);
        if (ctx->bytes_per_frame > 0) {
            ctx->callback_underrun_frames += (uint64_t)((cap - n) / ctx->bytes_per_frame);
        }
        ctx->callback_underruns += 1;
    }
    ctx->callbacks += 1;
    pthread_mutex_unlock(&ctx->lock);
    buffer->mAudioDataByteSize = (UInt32)cap;
    OSStatus st = AudioQueueEnqueueBuffer(queue, buffer, 0, NULL);
    if (st != noErr && st != -66633) {
        pthread_mutex_lock(&ctx->lock);
        ctx->last_error = (int64_t)st;
        g_last_error = (int64_t)st;
        ctx->failed = 1;
        pthread_mutex_unlock(&ctx->lock);
    }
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
    ctx->bytes_per_frame = channels * 2;
    ctx->buffer_frames = buffer_frames;
    ctx->ring_cap = ring_bytes == 0 ? 262144u : (size_t)ring_bytes;
    size_t min_ring = (size_t)ctx->bytes_per_frame * (size_t)buffer_frames * 4u;
    size_t min_frames_ring = (size_t)ctx->bytes_per_frame * 64u;
    if (min_ring < min_frames_ring) {
        min_ring = min_frames_ring;
    }
    if (ctx->ring_cap < min_ring) {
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

    AudioStreamBasicDescription asbd;
    memset(&asbd, 0, sizeof(asbd));
    asbd.mSampleRate = sample_rate;
    asbd.mFormatID = kAudioFormatLinearPCM;
    asbd.mFormatFlags = kLinearPCMFormatFlagIsSignedInteger | kLinearPCMFormatFlagIsPacked;
    asbd.mBytesPerPacket = ctx->bytes_per_frame;
    asbd.mFramesPerPacket = 1;
    asbd.mBytesPerFrame = ctx->bytes_per_frame;
    asbd.mChannelsPerFrame = channels;
    asbd.mBitsPerChannel = 16;
    asbd.mReserved = 0;

    OSStatus st = AudioQueueNewOutput(
        &asbd,
        aud_core_callback,
        ctx,
        NULL,
        NULL,
        0,
        &ctx->queue
    );
    if (st != noErr || ctx->queue == NULL) {
        g_last_error = (int64_t)st;
        pthread_mutex_destroy(&ctx->lock);
        free(ctx->ring);
        free(ctx);
        return 0;
    }

    UInt32 buffer_bytes = buffer_frames * ctx->bytes_per_frame;
    for (int i = 0; i < 2; i++) {
        st = AudioQueueAllocateBuffer(ctx->queue, buffer_bytes, &ctx->buffers[i]);
        if (st != noErr || ctx->buffers[i] == NULL) {
            g_last_error = (int64_t)st;
            AudioQueueDispose(ctx->queue, true);
            pthread_mutex_destroy(&ctx->lock);
            free(ctx->ring);
            free(ctx);
            return 0;
        }
        memset(ctx->buffers[i]->mAudioData, 0, buffer_bytes);
        ctx->buffers[i]->mAudioDataByteSize = buffer_bytes;
    }
    pthread_mutex_lock(&ctx->lock);
    ctx->open = 1;
    ctx->started = 0;
    ctx->failed = 0;
    pthread_mutex_unlock(&ctx->lock);
    return (int64_t)(intptr_t)ctx;
}

uint64_t aud_native_write(int64_t handle, const uint8_t *pcm, size_t len) {
    if (handle == 0 || pcm == NULL || len == 0) {
        return 0;
    }
    AudCoreAudio *ctx = (AudCoreAudio *)(intptr_t)handle;
    pthread_mutex_lock(&ctx->lock);
    if (!ctx->open || ctx->failed) {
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
        size_t threshold = (size_t)ctx->buffer_frames * (size_t)ctx->bytes_per_frame * 4u;
        if (threshold > ctx->ring_cap) {
            threshold = ctx->ring_cap;
        }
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
    pthread_mutex_unlock(&ctx->lock);
    if (ctx->queue != NULL) {
        if (was_started) {
            AudioQueueStop(ctx->queue, true);
        }
        AudioQueueDispose(ctx->queue, true);
        ctx->queue = NULL;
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

#endif
