// C ABI bridge for ClassicUO.Bootstrap HostBindings/ClientBindings.
//
// The Blood side cannot call arbitrary function pointers directly, so this shim:
// - fills HostBindings with C trampolines that forward into registered Blood @c_fn
//   callbacks with an opaque host token as the first argument;
// - invokes the native client's exported `Initialize(argv, argc, HostBindings*)` and
//   copies the ClientBindings export table supplied from `HostBindings.InitializeFn`;
// - invokes ClientBindings callbacks on behalf of the Blood host model.
//
// All ABI struct field offsets are asserted in cuo_abi.h.

#include "cuo_abi.h"

#include <stdint.h>
#include <stddef.h>
#include <stdlib.h>
#include <string.h>

typedef void (*BloodHostInitializeFn)(uint64_t token, const uint64_t *ptrs, size_t count);
typedef void (*BloodHostLoadPluginFn)(uint64_t token, const uint8_t *path, size_t path_len,
                                      uint64_t version, const uint8_t *assets, size_t assets_len,
                                      uint64_t window);
typedef void (*BloodHostNoArgFn)(uint64_t token);
typedef int64_t (*BloodHostHotkeyFn)(uint64_t token, int32_t key, int32_t mod, int64_t pressed);
typedef void (*BloodHostMouseFn)(uint64_t token, int32_t button, int32_t wheel);
typedef int64_t (*BloodHostCmdListFn)(uint64_t token, uint8_t *out, size_t out_cap);
typedef int64_t (*BloodHostSdlEventFn)(uint64_t token, uint64_t event);
typedef void (*BloodHostUpdatePosFn)(uint64_t token, int32_t x, int32_t y, int32_t z);
typedef int64_t (*BloodHostPacketFn)(uint64_t token, const uint8_t *input, size_t input_len,
                                     uint8_t *out, size_t out_cap);

typedef uint64_t (*CuoThunkResolvePath)(const uint8_t *, size_t);
typedef void (*CuoThunkNoArg)(uint64_t);
typedef int32_t (*CuoThunkHotkey)(uint64_t, int32_t, int32_t, int32_t);
typedef void (*CuoThunkMouse)(uint64_t, int32_t, int32_t);
typedef void (*CuoThunkUpdatePos)(uint64_t, int32_t, int32_t, int32_t);
typedef int32_t (*CuoThunkWndProc)(uint64_t, int64_t);
typedef int64_t (*CuoThunkPacket)(uint64_t, const uint8_t *, size_t, uint8_t *, size_t);
typedef int64_t (*CuoThunkCmdList)(uint64_t, uint8_t *, size_t);

typedef struct CuoAbiState {
    CuoHostBindings host;
    CuoClientBindings client;
    int client_present;
    uint64_t state_token;

    BloodHostInitializeFn cb_initialize;
    BloodHostLoadPluginFn cb_load_plugin;
    BloodHostNoArgFn cb_tick;
    BloodHostNoArgFn cb_closing;
    BloodHostNoArgFn cb_focus_gained;
    BloodHostNoArgFn cb_focus_lost;
    BloodHostNoArgFn cb_connected;
    BloodHostNoArgFn cb_disconnected;
    BloodHostHotkeyFn cb_hotkey;
    BloodHostMouseFn cb_mouse;
    BloodHostCmdListFn cb_command_list;
    BloodHostSdlEventFn cb_sdl_event;
    BloodHostUpdatePosFn cb_update_player_pos;
    BloodHostPacketFn cb_packet_in;
    BloodHostPacketFn cb_packet_out;

    uint8_t *in_buf;
    size_t in_cap;
    uint8_t *out_buf;
    size_t out_cap;

    CuoThunkResolvePath thunk_resolve_path;
    CuoThunkNoArg thunk_initialize;
    CuoThunkNoArg thunk_tick;
    CuoThunkNoArg thunk_closing;
    CuoThunkNoArg thunk_connected;
    CuoThunkNoArg thunk_disconnected;
    CuoThunkNoArg thunk_focus_gained;
    CuoThunkNoArg thunk_focus_lost;
    CuoThunkHotkey thunk_hotkey;
    CuoThunkMouse thunk_mouse;
    CuoThunkUpdatePos thunk_update_player_pos;
    CuoThunkWndProc thunk_wnd_proc;
    CuoThunkPacket thunk_packet_in;
    CuoThunkPacket thunk_packet_out;
    CuoThunkCmdList thunk_command_list;
} CuoAbiState;

typedef struct CuoArgv {
    char **items;
    size_t count;
} CuoArgv;

static CuoAbiState *g_active = NULL;

static CuoAbiState *cuo_abi_state(uint64_t handle) {
    return (CuoAbiState *)(uintptr_t)handle;
}

static int cuo_abi_ensure_in(CuoAbiState *s, size_t want) {
    if (want == 0u) {
        want = 1u;
    }
    if (s->in_cap >= want) {
        return 1;
    }
    uint8_t *next = (uint8_t *)realloc(s->in_buf, want);
    if (next == NULL) {
        return 0;
    }
    s->in_buf = next;
    s->in_cap = want;
    return 1;
}

static int cuo_abi_ensure_out(CuoAbiState *s, size_t want) {
    if (want == 0u) {
        want = 1u;
    }
    if (s->out_cap >= want) {
        return 1;
    }
    uint8_t *next = (uint8_t *)realloc(s->out_buf, want);
    if (next == NULL) {
        return 0;
    }
    s->out_buf = next;
    s->out_cap = want;
    return 1;
}

static size_t cuo_abi_cstr_len(const void *ptr) {
    if (ptr == NULL) {
        return 0u;
    }
    return strlen((const char *)ptr);
}

static char *cuo_abi_dup_bytes(const uint8_t *bytes, size_t len) {
    char *out = (char *)malloc(len + 1u);
    if (out == NULL) {
        return NULL;
    }
    if (len > 0u && bytes != NULL) {
        memcpy(out, bytes, len);
    }
    out[len] = '\0';
    return out;
}

// ── HostBindings trampolines (client -> bootstrap host) ──────────────────────

static void cuo_host_trampoline_initialize(void *exportedFuncs) {
    CuoAbiState *s = g_active;
    if (s == NULL) {
        return;
    }
    if (exportedFuncs != NULL) {
        s->client = *(const CuoClientBindings *)exportedFuncs;
        s->client_present = 1;
    } else {
        memset(&s->client, 0, sizeof(s->client));
        s->client_present = 0;
    }
    if (s->cb_initialize == NULL) {
        return;
    }
    uint64_t ptrs[9];
    ptrs[0] = (uint64_t)(uintptr_t)s->client.PluginRecvFn;
    ptrs[1] = (uint64_t)(uintptr_t)s->client.PluginSendFn;
    ptrs[2] = (uint64_t)(uintptr_t)s->client.PacketLengthFn;
    ptrs[3] = (uint64_t)(uintptr_t)s->client.CastSpellFn;
    ptrs[4] = (uint64_t)(uintptr_t)s->client.SetWindowTitleFn;
    ptrs[5] = (uint64_t)(uintptr_t)s->client.GetClilocFn;
    ptrs[6] = (uint64_t)(uintptr_t)s->client.RequestMoveFn;
    ptrs[7] = (uint64_t)(uintptr_t)s->client.GetPlayerPositionFn;
    ptrs[8] = (uint64_t)(uintptr_t)s->client.ReflectionCmdFn;
    s->cb_initialize(s->state_token, ptrs, 9u);
}

static void cuo_host_trampoline_load_plugin(void *pluginPathPtr, uint32_t clientVersion,
                                            void *assetsPathPtr, void *sdlWindow) {
    CuoAbiState *s = g_active;
    if (s == NULL || s->cb_load_plugin == NULL) {
        return;
    }
    size_t path_len = cuo_abi_cstr_len(pluginPathPtr);
    size_t assets_len = cuo_abi_cstr_len(assetsPathPtr);
    s->cb_load_plugin(
        s->state_token,
        (const uint8_t *)pluginPathPtr,
        path_len,
        (uint64_t)clientVersion,
        (const uint8_t *)assetsPathPtr,
        assets_len,
        (uint64_t)(uintptr_t)sdlWindow
    );
}

static void cuo_host_trampoline_tick(void) {
    CuoAbiState *s = g_active;
    if (s != NULL && s->cb_tick != NULL) {
        s->cb_tick(s->state_token);
    }
}

static void cuo_host_trampoline_closing(void) {
    CuoAbiState *s = g_active;
    if (s != NULL && s->cb_closing != NULL) {
        s->cb_closing(s->state_token);
    }
}

static void cuo_host_trampoline_focus_gained(void) {
    CuoAbiState *s = g_active;
    if (s != NULL && s->cb_focus_gained != NULL) {
        s->cb_focus_gained(s->state_token);
    }
}

static void cuo_host_trampoline_focus_lost(void) {
    CuoAbiState *s = g_active;
    if (s != NULL && s->cb_focus_lost != NULL) {
        s->cb_focus_lost(s->state_token);
    }
}

static void cuo_host_trampoline_connected(void) {
    CuoAbiState *s = g_active;
    if (s != NULL && s->cb_connected != NULL) {
        s->cb_connected(s->state_token);
    }
}

static void cuo_host_trampoline_disconnected(void) {
    CuoAbiState *s = g_active;
    if (s != NULL && s->cb_disconnected != NULL) {
        s->cb_disconnected(s->state_token);
    }
}

static int cuo_host_trampoline_hotkey(int key, int mod, int pressed) {
    CuoAbiState *s = g_active;
    if (s == NULL || s->cb_hotkey == NULL) {
        return 1;
    }
    int64_t result = s->cb_hotkey(
        s->state_token,
        (int32_t)key,
        (int32_t)mod,
        ((pressed & 0xFF) != 0) ? 1 : 0
    );
    return result != 0 ? 1 : 0;
}

static void cuo_host_trampoline_mouse(int button, int wheel) {
    CuoAbiState *s = g_active;
    if (s != NULL && s->cb_mouse != NULL) {
        s->cb_mouse(s->state_token, (int32_t)button, (int32_t)wheel);
    }
}

static void cuo_host_trampoline_cmd_list(void **list, int *len) {
    if (list != NULL) {
        *list = NULL;
    }
    if (len != NULL) {
        *len = 0;
    }
    CuoAbiState *s = g_active;
    if (s == NULL || s->cb_command_list == NULL || list == NULL || len == NULL) {
        return;
    }
    const size_t cap = 65536u;
    if (!cuo_abi_ensure_out(s, cap)) {
        return;
    }
    int64_t bytes = s->cb_command_list(s->state_token, s->out_buf, s->out_cap);
    if (bytes <= 0) {
        return;
    }
    size_t n = (size_t)bytes;
    if (n > s->out_cap) {
        n = s->out_cap;
    }
    *list = s->out_buf;
    // Real plugins return an array of 216-byte BatchCommand records; preserve the
    // command-count contract while keeping small model byte lists observable.
    *len = (n % 216u == 0u && n >= 216u) ? (int)(n / 216u) : (int)n;
}

static int cuo_host_trampoline_sdl_event(void *ev) {
    CuoAbiState *s = g_active;
    if (s == NULL || s->cb_sdl_event == NULL) {
        return 0;
    }
    int64_t result = s->cb_sdl_event(s->state_token, (uint64_t)(uintptr_t)ev);
    return (int)result;
}

static void cuo_host_trampoline_update_player_pos(int x, int y, int z) {
    CuoAbiState *s = g_active;
    if (s != NULL && s->cb_update_player_pos != NULL) {
        s->cb_update_player_pos(s->state_token, (int32_t)x, (int32_t)y, (int32_t)z);
    }
}

static int cuo_host_trampoline_packet(void *data, int *length, int is_out) {
    CuoAbiState *s = g_active;
    if (s == NULL || length == NULL) {
        return 1;
    }
    if (data == NULL || *length <= 0) {
        return 1;
    }
    BloodHostPacketFn cb = is_out ? s->cb_packet_out : s->cb_packet_in;
    if (cb == NULL) {
        return 1;
    }
    size_t in_len = (size_t)(*length);
    size_t out_cap = in_len + 4096u;
    if (out_cap < 4096u) {
        out_cap = 4096u;
    }
    if (!cuo_abi_ensure_in(s, in_len) || !cuo_abi_ensure_out(s, out_cap)) {
        return 1;
    }
    memcpy(s->in_buf, data, in_len);
    int64_t result = cb(s->state_token, s->in_buf, in_len, s->out_buf, s->out_cap);
    int keep = result >= 0 ? 1 : 0;
    int64_t new_len = keep ? result : (-1 - result);
    if (new_len < 0) {
        new_len = 0;
    }
    if ((size_t)new_len > s->out_cap) {
        new_len = (int64_t)s->out_cap;
    }
    if (new_len > 0) {
        memcpy(data, s->out_buf, (size_t)new_len);
    }
    *length = (int)new_len;
    return keep;
}

static int cuo_host_trampoline_packet_in(void *data, int *length) {
    return cuo_host_trampoline_packet(data, length, 0);
}

static int cuo_host_trampoline_packet_out(void *data, int *length) {
    return cuo_host_trampoline_packet(data, length, 1);
}

// ── Host ABI lifecycle ────────────────────────────────────────────────────────

uint64_t cuo_plugin_abi_create(void) {
    CuoAbiState *s = (CuoAbiState *)calloc(1u, sizeof(CuoAbiState));
    if (s == NULL) {
        return 0u;
    }
    s->host.InitializeFn = (void *)&cuo_host_trampoline_initialize;
    s->host.LoadPluginFn = (void *)&cuo_host_trampoline_load_plugin;
    s->host.TickFn = (void *)&cuo_host_trampoline_tick;
    s->host.ClosingFn = (void *)&cuo_host_trampoline_closing;
    s->host.FocusGainedFn = (void *)&cuo_host_trampoline_focus_gained;
    s->host.FocusLostFn = (void *)&cuo_host_trampoline_focus_lost;
    s->host.ConnectedFn = (void *)&cuo_host_trampoline_connected;
    s->host.DisconnectedFn = (void *)&cuo_host_trampoline_disconnected;
    s->host.HotkeyFn = (void *)&cuo_host_trampoline_hotkey;
    s->host.MouseFn = (void *)&cuo_host_trampoline_mouse;
    s->host.CmdListFn = (void *)&cuo_host_trampoline_cmd_list;
    s->host.SdlEventFn = (void *)&cuo_host_trampoline_sdl_event;
    s->host.UpdatePlayerPosFn = (void *)&cuo_host_trampoline_update_player_pos;
    s->host.PacketInFn = (void *)&cuo_host_trampoline_packet_in;
    s->host.PacketOutFn = (void *)&cuo_host_trampoline_packet_out;
    g_active = s;
    return (uint64_t)(uintptr_t)s;
}

void cuo_plugin_abi_free(uint64_t handle) {
    CuoAbiState *s = cuo_abi_state(handle);
    if (s == NULL) {
        return;
    }
    if (g_active == s) {
        g_active = NULL;
    }
    free(s->in_buf);
    free(s->out_buf);
    free(s);
}

void cuo_plugin_abi_set_state_token(uint64_t handle, uint64_t token) {
    CuoAbiState *s = cuo_abi_state(handle);
    if (s != NULL) {
        s->state_token = token;
    }
}

void cuo_plugin_abi_set_callbacks(
    uint64_t handle,
    void *initialize_fn,
    void *load_plugin_fn,
    void *tick_fn,
    void *closing_fn,
    void *focus_gained_fn,
    void *focus_lost_fn,
    void *connected_fn,
    void *disconnected_fn,
    void *hotkey_fn,
    void *mouse_fn,
    void *command_list_fn,
    void *sdl_event_fn,
    void *update_player_pos_fn,
    void *packet_in_fn,
    void *packet_out_fn
) {
    CuoAbiState *s = cuo_abi_state(handle);
    if (s == NULL) {
        return;
    }
    s->cb_initialize = (BloodHostInitializeFn)initialize_fn;
    s->cb_load_plugin = (BloodHostLoadPluginFn)load_plugin_fn;
    s->cb_tick = (BloodHostNoArgFn)tick_fn;
    s->cb_closing = (BloodHostNoArgFn)closing_fn;
    s->cb_focus_gained = (BloodHostNoArgFn)focus_gained_fn;
    s->cb_focus_lost = (BloodHostNoArgFn)focus_lost_fn;
    s->cb_connected = (BloodHostNoArgFn)connected_fn;
    s->cb_disconnected = (BloodHostNoArgFn)disconnected_fn;
    s->cb_hotkey = (BloodHostHotkeyFn)hotkey_fn;
    s->cb_mouse = (BloodHostMouseFn)mouse_fn;
    s->cb_command_list = (BloodHostCmdListFn)command_list_fn;
    s->cb_sdl_event = (BloodHostSdlEventFn)sdl_event_fn;
    s->cb_update_player_pos = (BloodHostUpdatePosFn)update_player_pos_fn;
    s->cb_packet_in = (BloodHostPacketFn)packet_in_fn;
    s->cb_packet_out = (BloodHostPacketFn)packet_out_fn;
}

uint64_t cuo_plugin_abi_host_bindings_ptr(uint64_t handle) {
    CuoAbiState *s = cuo_abi_state(handle);
    return s == NULL ? 0u : (uint64_t)(uintptr_t)&s->host;
}

uint64_t cuo_plugin_abi_host_bindings_mask(uint64_t handle) {
    CuoAbiState *s = cuo_abi_state(handle);
    if (s == NULL) {
        return 0u;
    }
    uint64_t mask = 0u;
    if (s->host.InitializeFn) mask |= 1u << 0;
    if (s->host.LoadPluginFn) mask |= 1u << 1;
    if (s->host.TickFn) mask |= 1u << 2;
    if (s->host.ClosingFn) mask |= 1u << 3;
    if (s->host.FocusGainedFn) mask |= 1u << 4;
    if (s->host.FocusLostFn) mask |= 1u << 5;
    if (s->host.ConnectedFn) mask |= 1u << 6;
    if (s->host.DisconnectedFn) mask |= 1u << 7;
    if (s->host.HotkeyFn) mask |= 1u << 8;
    if (s->host.MouseFn) mask |= 1u << 9;
    if (s->host.CmdListFn) mask |= 1u << 10;
    if (s->host.SdlEventFn) mask |= 1u << 11;
    if (s->host.UpdatePlayerPosFn) mask |= 1u << 12;
    if (s->host.PacketInFn) mask |= 1u << 13;
    if (s->host.PacketOutFn) mask |= 1u << 14;
    return mask;
}

uint64_t cuo_plugin_abi_host_bindings_size(void) {
    return (uint64_t)sizeof(CuoHostBindings);
}

uint64_t cuo_plugin_abi_client_bindings_size(void) {
    return (uint64_t)sizeof(CuoClientBindings);
}

uint64_t cuo_plugin_abi_host_field_offset(uint64_t index) {
    if (index >= 15u) {
        return 0xFFFFFFFFFFFFFFFFu;
    }
    return (uint64_t)(index * sizeof(void *));
}

uint64_t cuo_plugin_abi_client_field_offset(uint64_t index) {
    if (index >= 9u) {
        return 0xFFFFFFFFFFFFFFFFu;
    }
    return (uint64_t)(index * sizeof(void *));
}

uint64_t cuo_plugin_abi_activate(uint64_t handle) {
    uint64_t previous = (uint64_t)(uintptr_t)g_active;
    g_active = cuo_abi_state(handle);
    return previous;
}

void cuo_plugin_abi_restore(uint64_t previous) {
    g_active = (CuoAbiState *)(uintptr_t)previous;
}

uint64_t cuo_plugin_abi_argv_new(uint64_t argc) {
    CuoArgv *argv = (CuoArgv *)calloc(1u, sizeof(CuoArgv));
    if (argv == NULL) {
        return 0u;
    }
    argv->count = (size_t)argc;
    if (argc > 0u) {
        argv->items = (char **)calloc((size_t)argc, sizeof(char *));
        if (argv->items == NULL) {
            free(argv);
            return 0u;
        }
    }
    return (uint64_t)(uintptr_t)argv;
}

int32_t cuo_plugin_abi_argv_set(uint64_t handle, uint64_t index, const uint8_t *arg, size_t len) {
    CuoArgv *argv = (CuoArgv *)(uintptr_t)handle;
    if (argv == NULL || index >= argv->count) {
        return 0;
    }
    char *copy = cuo_abi_dup_bytes(arg, len);
    if (copy == NULL) {
        return 0;
    }
    free(argv->items[index]);
    argv->items[index] = copy;
    return 1;
}

void cuo_plugin_abi_argv_free(uint64_t handle) {
    CuoArgv *argv = (CuoArgv *)(uintptr_t)handle;
    if (argv == NULL) {
        return;
    }
    if (argv->items != NULL) {
        for (size_t i = 0u; i < argv->count; i++) {
            free(argv->items[i]);
        }
        free(argv->items);
    }
    free(argv);
}

int32_t cuo_plugin_abi_invoke_initialize(uint64_t fn_addr, uint64_t handle, uint64_t argv_handle,
                                         uint64_t argc) {
    CuoAbiState *s = cuo_abi_state(handle);
    CuoArgv *argv = (CuoArgv *)(uintptr_t)argv_handle;
    if (s == NULL || fn_addr == 0u || argv == NULL) {
        return 0;
    }
    CuoAbiState *previous = g_active;
    g_active = s;
    typedef void (*CuoInitializeFn)(char **, int, CuoHostBindings *);
    CuoInitializeFn init = (CuoInitializeFn)(uintptr_t)fn_addr;
    init(argv->items, (int)argc, &s->host);
    g_active = previous;
    return 1;
}

// ── ClientBindings calls (bootstrap host -> client) ──────────────────────────

uint64_t cuo_plugin_abi_client_mask(uint64_t handle) {
    CuoAbiState *s = cuo_abi_state(handle);
    if (s == NULL) {
        return 0u;
    }
    uint64_t mask = 0u;
    if (s->client.PluginRecvFn) mask |= 1u << 0;
    if (s->client.PluginSendFn) mask |= 1u << 1;
    if (s->client.PacketLengthFn) mask |= 1u << 2;
    if (s->client.CastSpellFn) mask |= 1u << 3;
    if (s->client.SetWindowTitleFn) mask |= 1u << 4;
    if (s->client.GetClilocFn) mask |= 1u << 5;
    if (s->client.RequestMoveFn) mask |= 1u << 6;
    if (s->client.GetPlayerPositionFn) mask |= 1u << 7;
    if (s->client.ReflectionCmdFn) mask |= 1u << 8;
    return mask;
}

int32_t cuo_plugin_abi_call_packet_length(uint64_t handle, int32_t packet_id) {
    CuoAbiState *s = cuo_abi_state(handle);
    if (s == NULL || s->client.PacketLengthFn == NULL) {
        return -1;
    }
    typedef int16_t (*Fn)(int);
    Fn fn = (Fn)s->client.PacketLengthFn;
    return (int32_t)fn((int)packet_id);
}

void cuo_plugin_abi_call_cast_spell(uint64_t handle, int32_t index) {
    CuoAbiState *s = cuo_abi_state(handle);
    if (s == NULL || s->client.CastSpellFn == NULL) {
        return;
    }
    typedef void (*Fn)(int);
    ((Fn)s->client.CastSpellFn)((int)index);
}

void cuo_plugin_abi_call_set_window_title(uint64_t handle, const uint8_t *title, size_t len) {
    CuoAbiState *s = cuo_abi_state(handle);
    if (s == NULL || s->client.SetWindowTitleFn == NULL || len == 0u) {
        return;
    }
    char *copy = cuo_abi_dup_bytes(title, len);
    if (copy == NULL) {
        return;
    }
    typedef void (*Fn)(const char *);
    ((Fn)s->client.SetWindowTitleFn)(copy);
    free(copy);
}

int64_t cuo_plugin_abi_call_get_cliloc(uint64_t handle, int32_t cliloc, const uint8_t *args,
                                       size_t args_len, int32_t capitalize, uint8_t *out,
                                       size_t out_cap) {
    CuoAbiState *s = cuo_abi_state(handle);
    if (s == NULL || s->client.GetClilocFn == NULL) {
        return 0;
    }
    char *copy = cuo_abi_dup_bytes(args, args_len);
    if (copy == NULL) {
        return 0;
    }
    typedef void *(*Fn)(int, const void *, int);
    void *result = ((Fn)s->client.GetClilocFn)(
        (int)cliloc,
        (const void *)copy,
        capitalize != 0 ? 1 : 0
    );
    free(copy);
    if (result == NULL) {
        return 0;
    }
    const char *text = (const char *)result;
    size_t n = strlen(text);
    size_t copied = n < out_cap ? n : out_cap;
    if (out != NULL && copied > 0u) {
        memcpy(out, text, copied);
    }
    return (int64_t)copied;
}

int32_t cuo_plugin_abi_call_request_move(uint64_t handle, int32_t dir, int32_t run) {
    CuoAbiState *s = cuo_abi_state(handle);
    if (s == NULL || s->client.RequestMoveFn == NULL) {
        return -1;
    }
    typedef int (*Fn)(int, int);
    int result = ((Fn)s->client.RequestMoveFn)((int)dir, run != 0 ? 1 : 0);
    return result != 0 ? 1 : 0;
}

int32_t cuo_plugin_abi_call_get_player_position(uint64_t handle, int32_t *out_xyz,
                                                size_t out_count) {
    CuoAbiState *s = cuo_abi_state(handle);
    if (s == NULL || s->client.GetPlayerPositionFn == NULL) {
        return -1;
    }
    int x = 0, y = 0, z = 0;
    typedef int (*Fn)(int *, int *, int *);
    int ok = ((Fn)s->client.GetPlayerPositionFn)(&x, &y, &z);
    if (out_xyz != NULL && out_count >= 3u) {
        out_xyz[0] = (int32_t)x;
        out_xyz[1] = (int32_t)y;
        out_xyz[2] = (int32_t)z;
    }
    return ok != 0 ? 1 : 0;
}

int64_t cuo_plugin_abi_call_packet(uint64_t handle, int32_t is_send, const uint8_t *data,
                                   size_t data_len, uint8_t *out, size_t out_cap) {
    CuoAbiState *s = cuo_abi_state(handle);
    if (s == NULL) {
        return (int64_t)(data_len < out_cap ? data_len : out_cap);
    }
    void *fn_ptr = is_send != 0 ? s->client.PluginSendFn : s->client.PluginRecvFn;
    size_t copy_len = data_len < out_cap ? data_len : out_cap;
    if (out != NULL && copy_len > 0u && data != NULL) {
        memcpy(out, data, copy_len);
    }
    if (fn_ptr == NULL) {
        return (int64_t)copy_len;
    }
    int length = (int)copy_len;
    typedef int (*Fn)(void *, int *);
    int keep = ((Fn)fn_ptr)(out, &length);
    if (length < 0) {
        length = 0;
    }
    if ((size_t)length > out_cap) {
        length = (int)out_cap;
    }
    return keep != 0 ? (int64_t)length : (-1 - (int64_t)length);
}

int32_t cuo_plugin_abi_call_reflection(uint64_t handle, int32_t code, int32_t a, int32_t b,
                                       int32_t c, int32_t d) {
    CuoAbiState *s = cuo_abi_state(handle);
    if (s == NULL || s->client.ReflectionCmdFn == NULL) {
        return 2;
    }
    typedef void *(*Fn)(void *);
    Fn fn = (Fn)s->client.ReflectionCmdFn;
    if (code == 1) {
        int32_t cmd = 1;
        (void)fn(&cmd);
        return 2;
    }
    if (code == 2) {
        int32_t cmd = 2;
        (void)fn(&cmd);
        return 2;
    }
    if (code == 3) {
        struct {
            int32_t code;
            int8_t walking;
        } cmd;
        memset(&cmd, 0, sizeof(cmd));
        cmd.code = 3;
        cmd.walking = (int8_t)a;
        void *result = fn(&cmd);
        if (result == NULL) {
            return 2;
        }
        const uint8_t *flag = (const uint8_t *)result;
        return *flag != 0u ? 1 : 0;
    }
    if (code == 4) {
        int32_t cmd[5];
        cmd[0] = 4;
        cmd[1] = a;
        cmd[2] = b;
        cmd[3] = c;
        cmd[4] = d;
        void *result = fn(&cmd);
        if (result == NULL) {
            return 2;
        }
        const uint8_t *flag = (const uint8_t *)result;
        return *flag != 0u ? 1 : 0;
    }
    return 2;
}


// ── Per-plugin callback thunks (call back into Blood registry by index) ──────

void cuo_plugin_abi_set_plugin_thunks(
    uint64_t handle,
    void *resolve_path,
    void *initialize,
    void *tick,
    void *closing,
    void *connected,
    void *disconnected,
    void *focus_gained,
    void *focus_lost,
    void *hotkey,
    void *mouse,
    void *update_player_pos,
    void *wnd_proc,
    void *packet_in,
    void *packet_out,
    void *command_list
) {
    CuoAbiState *s = cuo_abi_state(handle);
    if (s == NULL) {
        return;
    }
    s->thunk_resolve_path = (CuoThunkResolvePath)resolve_path;
    s->thunk_initialize = (CuoThunkNoArg)initialize;
    s->thunk_tick = (CuoThunkNoArg)tick;
    s->thunk_closing = (CuoThunkNoArg)closing;
    s->thunk_connected = (CuoThunkNoArg)connected;
    s->thunk_disconnected = (CuoThunkNoArg)disconnected;
    s->thunk_focus_gained = (CuoThunkNoArg)focus_gained;
    s->thunk_focus_lost = (CuoThunkNoArg)focus_lost;
    s->thunk_hotkey = (CuoThunkHotkey)hotkey;
    s->thunk_mouse = (CuoThunkMouse)mouse;
    s->thunk_update_player_pos = (CuoThunkUpdatePos)update_player_pos;
    s->thunk_wnd_proc = (CuoThunkWndProc)wnd_proc;
    s->thunk_packet_in = (CuoThunkPacket)packet_in;
    s->thunk_packet_out = (CuoThunkPacket)packet_out;
    s->thunk_command_list = (CuoThunkCmdList)command_list;
}

uint64_t cuo_plugin_abi_resolve_path(uint64_t handle, const uint8_t *path, size_t path_len) {
    CuoAbiState *s = cuo_abi_state(handle);
    if (s == NULL || s->thunk_resolve_path == NULL) {
        return 0u;
    }
    return s->thunk_resolve_path(path, path_len);
}

void cuo_plugin_abi_plugin_invoke_noarg(uint64_t handle, uint64_t plugin_id, int32_t op) {
    CuoAbiState *s = cuo_abi_state(handle);
    if (s == NULL) {
        return;
    }
    CuoThunkNoArg fn = NULL;
    switch (op) {
        case 0: fn = s->thunk_initialize; break;
        case 1: fn = s->thunk_tick; break;
        case 2: fn = s->thunk_closing; break;
        case 3: fn = s->thunk_connected; break;
        case 4: fn = s->thunk_disconnected; break;
        case 5: fn = s->thunk_focus_gained; break;
        case 6: fn = s->thunk_focus_lost; break;
        default: break;
    }
    if (fn != NULL) {
        fn(plugin_id);
    }
}

int32_t cuo_plugin_abi_plugin_hotkey(uint64_t handle, uint64_t plugin_id, int32_t key,
                                     int32_t mod, int32_t pressed) {
    CuoAbiState *s = cuo_abi_state(handle);
    if (s == NULL || s->thunk_hotkey == NULL) {
        return 1;
    }
    return s->thunk_hotkey(plugin_id, key, mod, pressed) != 0 ? 1 : 0;
}

void cuo_plugin_abi_plugin_mouse(uint64_t handle, uint64_t plugin_id, int32_t button, int32_t wheel) {
    CuoAbiState *s = cuo_abi_state(handle);
    if (s != NULL && s->thunk_mouse != NULL) {
        s->thunk_mouse(plugin_id, button, wheel);
    }
}

void cuo_plugin_abi_plugin_update_pos(uint64_t handle, uint64_t plugin_id, int32_t x, int32_t y,
                                      int32_t z) {
    CuoAbiState *s = cuo_abi_state(handle);
    if (s != NULL && s->thunk_update_player_pos != NULL) {
        s->thunk_update_player_pos(plugin_id, x, y, z);
    }
}

int32_t cuo_plugin_abi_plugin_wnd_proc(uint64_t handle, uint64_t plugin_id, int64_t event) {
    CuoAbiState *s = cuo_abi_state(handle);
    if (s == NULL || s->thunk_wnd_proc == NULL) {
        return 0;
    }
    return s->thunk_wnd_proc(plugin_id, event);
}

int64_t cuo_plugin_abi_plugin_packet(uint64_t handle, uint64_t plugin_id, int32_t is_send,
                                     const uint8_t *data, size_t data_len, uint8_t *out,
                                     size_t out_cap) {
    CuoAbiState *s = cuo_abi_state(handle);
    CuoThunkPacket fn = NULL;
    if (s != NULL) {
        fn = is_send != 0 ? s->thunk_packet_out : s->thunk_packet_in;
    }
    if (fn == NULL) {
        size_t n = data_len < out_cap ? data_len : out_cap;
        if (n > 0u && data != NULL && out != NULL) {
            memcpy(out, data, n);
        }
        return (int64_t)n;
    }
    return fn(plugin_id, data, data_len, out, out_cap);
}

int64_t cuo_plugin_abi_plugin_command_list(uint64_t handle, uint64_t plugin_id, uint8_t *out,
                                           size_t out_cap) {
    CuoAbiState *s = cuo_abi_state(handle);
    if (s == NULL || s->thunk_command_list == NULL) {
        return 0;
    }
    return s->thunk_command_list(plugin_id, out, out_cap);
}
