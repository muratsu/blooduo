// Deterministic in-binary C fixture for the Bootstrap plugin ABI tests.
//
// `cuo_fixture_initialize(char **argv, int argc, CuoHostBindings *bindings)` has the
// same C signature as the native client's exported `Initialize`: it records argv and
// the HostBindings table, then calls `bindings->InitializeFn(&client)` with a fake
// ClientBindings export table whose callbacks record their inputs/return known values.
// Test helpers invoke saved HostBindings so Blood @c_fn trampolines are exercised end to
// end without needing to compile or load a separate dylib.

#include "cuo_abi.h"

#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef struct FixtureState {
    int init_count;
    int initialize_called;
    int argc;
    char argv[8][128];
    int argv_len[8];
    CuoHostBindings host;
    int host_present;
    CuoClientBindings client;

    int recv_calls;
    int send_calls;
    int packet_length_calls;
    int cast_spell_calls;
    int set_title_calls;
    int cliloc_calls;
    int request_move_calls;
    int position_calls;
    int reflection_calls;

    int last_cast_spell;
    char last_title[256];
    int last_title_len;
    int last_cliloc;
    char last_cliloc_args[256];
    int last_cliloc_args_len;
    char last_cliloc_result[256];
    int last_cliloc_result_len;
    int last_request_dir;
    int last_request_run;
    int last_reflection_code;
    int last_reflection_value;

    int last_packet_keep;
    int last_packet_len;
    int last_packet_out_keep;
    int last_packet_out_len;

    int cmd_called;
    int cmd_len;
    unsigned char cmd_bytes[4096];
    int cmd_byte_count;
} FixtureState;

static FixtureState g_fixture;
static _Bool g_reflection_flag = 0;

static int fixture_plugin_recv(void *data, int *length) {
    g_fixture.recv_calls += 1;
    if (data != NULL && length != NULL && *length >= 0 && *length < 4096) {
        unsigned char *bytes = (unsigned char *)data;
        bytes[*length] = 0x55u;
        *length += 1;
    }
    return 1;
}

static int fixture_plugin_send(void *data, int *length) {
    (void)data;
    (void)length;
    g_fixture.send_calls += 1;
    return 0;
}

static int16_t fixture_packet_length(int id) {
    g_fixture.packet_length_calls += 1;
    return id == 0x11 ? 17 : -2;
}

static void fixture_cast_spell(int index) {
    g_fixture.cast_spell_calls += 1;
    g_fixture.last_cast_spell = index;
}

static void fixture_set_window_title(const char *title) {
    g_fixture.set_title_calls += 1;
    size_t n = title == NULL ? 0u : strlen(title);
    if (n >= sizeof(g_fixture.last_title)) {
        n = sizeof(g_fixture.last_title) - 1u;
    }
    if (n > 0u) {
        memcpy(g_fixture.last_title, title, n);
    }
    g_fixture.last_title[n] = '\0';
    g_fixture.last_title_len = (int)n;
}

static void *fixture_get_cliloc(int cliloc, const void *args, int capitalize) {
    g_fixture.cliloc_calls += 1;
    g_fixture.last_cliloc = cliloc;
    const char *arg_text = args == NULL ? "" : (const char *)args;
    size_t n = strlen(arg_text);
    if (n >= sizeof(g_fixture.last_cliloc_args)) {
        n = sizeof(g_fixture.last_cliloc_args) - 1u;
    }
    if (n > 0u) {
        memcpy(g_fixture.last_cliloc_args, arg_text, n);
    }
    g_fixture.last_cliloc_args[n] = '\0';
    g_fixture.last_cliloc_args_len = (int)n;
    snprintf(
        g_fixture.last_cliloc_result,
        sizeof(g_fixture.last_cliloc_result),
        "%s:%d:%s",
        capitalize != 0 ? "C" : "c",
        cliloc,
        arg_text
    );
    g_fixture.last_cliloc_result_len = (int)strlen(g_fixture.last_cliloc_result);
    return (void *)g_fixture.last_cliloc_result;
}

static int fixture_request_move(int dir, int run) {
    g_fixture.request_move_calls += 1;
    g_fixture.last_request_dir = dir;
    g_fixture.last_request_run = run;
    return (!run && dir >= 0) ? 1 : 0;
}

static int fixture_get_player_position(int *x, int *y, int *z) {
    g_fixture.position_calls += 1;
    if (x != NULL) *x = 10;
    if (y != NULL) *y = 20;
    if (z != NULL) *z = -5;
    return 1;
}

static void *fixture_reflection_cmd(void *cmd) {
    g_fixture.reflection_calls += 1;
    if (cmd == NULL) {
        return NULL;
    }
    int32_t code = *(int32_t *)cmd;
    g_fixture.last_reflection_code = code;
    if (code == 1 || code == 2) {
        return NULL;
    }
    if (code == 3) {
        struct {
            int32_t code;
            int8_t walking;
        } *tuple = (void *)cmd;
        g_reflection_flag = tuple->walking < 0 ? 1 : 0;
        g_fixture.last_reflection_value = tuple->walking;
        return (void *)&g_reflection_flag;
    }
    if (code == 4) {
        int32_t *args = (int32_t *)cmd;
        g_reflection_flag = args[4] > 5 ? 1 : 0;
        g_fixture.last_reflection_value = args[4];
        return (void *)&g_reflection_flag;
    }
    return NULL;
}

void cuo_fixture_initialize(char **argv, int argc, CuoHostBindings *bindings) {
    memset(&g_fixture, 0, sizeof(g_fixture));
    g_fixture.init_count += 1;
    g_fixture.argc = argc;
    if (argc > 8) {
        argc = 8;
    }
    for (int i = 0; i < argc; i++) {
        const char *text = (argv != NULL && argv[i] != NULL) ? argv[i] : "";
        size_t n = strlen(text);
        if (n >= sizeof(g_fixture.argv[i])) {
            n = sizeof(g_fixture.argv[i]) - 1u;
        }
        memcpy(g_fixture.argv[i], text, n);
        g_fixture.argv[i][n] = '\0';
        g_fixture.argv_len[i] = (int)n;
    }
    if (bindings != NULL) {
        g_fixture.host = *bindings;
        g_fixture.host_present = 1;
    }
    g_fixture.client.PluginRecvFn = (void *)&fixture_plugin_recv;
    g_fixture.client.PluginSendFn = (void *)&fixture_plugin_send;
    g_fixture.client.PacketLengthFn = (void *)&fixture_packet_length;
    g_fixture.client.CastSpellFn = (void *)&fixture_cast_spell;
    g_fixture.client.SetWindowTitleFn = (void *)&fixture_set_window_title;
    g_fixture.client.GetClilocFn = (void *)&fixture_get_cliloc;
    g_fixture.client.RequestMoveFn = (void *)&fixture_request_move;
    g_fixture.client.GetPlayerPositionFn = (void *)&fixture_get_player_position;
    g_fixture.client.ReflectionCmdFn = (void *)&fixture_reflection_cmd;

    if (bindings != NULL && bindings->InitializeFn != NULL) {
        typedef void (*InitFn)(CuoClientBindings *);
        ((InitFn)bindings->InitializeFn)(&g_fixture.client);
        g_fixture.initialize_called = 1;
    }
}

// ── Fixture introspection ────────────────────────────────────────────────────

int32_t cuo_fixture_init_count(void) {
    return g_fixture.init_count;
}

int32_t cuo_fixture_initialize_called(void) {
    return g_fixture.initialize_called;
}

int32_t cuo_fixture_argc(void) {
    return g_fixture.argc;
}

int64_t cuo_fixture_argv_copy(int32_t index, uint8_t *out, size_t cap) {
    if (index < 0 || index >= 8 || out == NULL) {
        return -1;
    }
    size_t n = (size_t)g_fixture.argv_len[index];
    size_t copied = n < cap ? n : cap;
    if (copied > 0u) {
        memcpy(out, g_fixture.argv[index], copied);
    }
    return (int64_t)copied;
}

int32_t cuo_fixture_host_binding_mask(void) {
    if (!g_fixture.host_present) {
        return 0;
    }
    int32_t mask = 0;
    if (g_fixture.host.InitializeFn) mask |= 1 << 0;
    if (g_fixture.host.LoadPluginFn) mask |= 1 << 1;
    if (g_fixture.host.TickFn) mask |= 1 << 2;
    if (g_fixture.host.ClosingFn) mask |= 1 << 3;
    if (g_fixture.host.FocusGainedFn) mask |= 1 << 4;
    if (g_fixture.host.FocusLostFn) mask |= 1 << 5;
    if (g_fixture.host.ConnectedFn) mask |= 1 << 6;
    if (g_fixture.host.DisconnectedFn) mask |= 1 << 7;
    if (g_fixture.host.HotkeyFn) mask |= 1 << 8;
    if (g_fixture.host.MouseFn) mask |= 1 << 9;
    if (g_fixture.host.CmdListFn) mask |= 1 << 10;
    if (g_fixture.host.SdlEventFn) mask |= 1 << 11;
    if (g_fixture.host.UpdatePlayerPosFn) mask |= 1 << 12;
    if (g_fixture.host.PacketInFn) mask |= 1 << 13;
    if (g_fixture.host.PacketOutFn) mask |= 1 << 14;
    return mask;
}

int32_t cuo_fixture_client_mask(void) {
    int32_t mask = 0;
    if (g_fixture.client.PluginRecvFn) mask |= 1 << 0;
    if (g_fixture.client.PluginSendFn) mask |= 1 << 1;
    if (g_fixture.client.PacketLengthFn) mask |= 1 << 2;
    if (g_fixture.client.CastSpellFn) mask |= 1 << 3;
    if (g_fixture.client.SetWindowTitleFn) mask |= 1 << 4;
    if (g_fixture.client.GetClilocFn) mask |= 1 << 5;
    if (g_fixture.client.RequestMoveFn) mask |= 1 << 6;
    if (g_fixture.client.GetPlayerPositionFn) mask |= 1 << 7;
    if (g_fixture.client.ReflectionCmdFn) mask |= 1 << 8;
    return mask;
}

int32_t cuo_fixture_call_load_plugin(const uint8_t *path, size_t path_len, uint32_t version,
                                     const uint8_t *assets, size_t assets_len, uint64_t window) {
    if (!g_fixture.host_present || g_fixture.host.LoadPluginFn == NULL) {
        return 0;
    }
    char *path_c = (char *)malloc(path_len + 1u);
    char *assets_c = (char *)malloc(assets_len + 1u);
    if (path_c == NULL || assets_c == NULL) {
        free(path_c);
        free(assets_c);
        return 0;
    }
    if (path_len > 0u) memcpy(path_c, path, path_len);
    path_c[path_len] = '\0';
    if (assets_len > 0u) memcpy(assets_c, assets, assets_len);
    assets_c[assets_len] = '\0';
    typedef void (*Fn)(void *, uint32_t, void *, void *);
    ((Fn)g_fixture.host.LoadPluginFn)(path_c, version, assets_c, (void *)(uintptr_t)window);
    free(path_c);
    free(assets_c);
    return 1;
}

int32_t cuo_fixture_call_tick(void) {
    if (!g_fixture.host_present || g_fixture.host.TickFn == NULL) return 0;
    typedef void (*Fn)(void);
    ((Fn)g_fixture.host.TickFn)();
    return 1;
}

int32_t cuo_fixture_call_closing(void) {
    if (!g_fixture.host_present || g_fixture.host.ClosingFn == NULL) return 0;
    typedef void (*Fn)(void);
    ((Fn)g_fixture.host.ClosingFn)();
    return 1;
}

int32_t cuo_fixture_call_focus_gained(void) {
    if (!g_fixture.host_present || g_fixture.host.FocusGainedFn == NULL) return 0;
    typedef void (*Fn)(void);
    ((Fn)g_fixture.host.FocusGainedFn)();
    return 1;
}

int32_t cuo_fixture_call_focus_lost(void) {
    if (!g_fixture.host_present || g_fixture.host.FocusLostFn == NULL) return 0;
    typedef void (*Fn)(void);
    ((Fn)g_fixture.host.FocusLostFn)();
    return 1;
}

int32_t cuo_fixture_call_connected(void) {
    if (!g_fixture.host_present || g_fixture.host.ConnectedFn == NULL) return 0;
    typedef void (*Fn)(void);
    ((Fn)g_fixture.host.ConnectedFn)();
    return 1;
}

int32_t cuo_fixture_call_disconnected(void) {
    if (!g_fixture.host_present || g_fixture.host.DisconnectedFn == NULL) return 0;
    typedef void (*Fn)(void);
    ((Fn)g_fixture.host.DisconnectedFn)();
    return 1;
}

int32_t cuo_fixture_call_hotkey(int32_t key, int32_t mod, int32_t pressed) {
    if (!g_fixture.host_present || g_fixture.host.HotkeyFn == NULL) return 1;
    typedef int (*Fn)(int, int, int);
    return ((Fn)g_fixture.host.HotkeyFn)((int)key, (int)mod, pressed != 0 ? 1 : 0);
}

int32_t cuo_fixture_call_mouse(int32_t button, int32_t wheel) {
    if (!g_fixture.host_present || g_fixture.host.MouseFn == NULL) return 0;
    typedef void (*Fn)(int, int);
    ((Fn)g_fixture.host.MouseFn)((int)button, (int)wheel);
    return 1;
}

int32_t cuo_fixture_call_update_player_position(int32_t x, int32_t y, int32_t z) {
    if (!g_fixture.host_present || g_fixture.host.UpdatePlayerPosFn == NULL) return 0;
    typedef void (*Fn)(int, int, int);
    ((Fn)g_fixture.host.UpdatePlayerPosFn)((int)x, (int)y, (int)z);
    return 1;
}

int32_t cuo_fixture_call_sdl_event(uint64_t event) {
    if (!g_fixture.host_present || g_fixture.host.SdlEventFn == NULL) return 0;
    typedef int (*Fn)(void *);
    return ((Fn)g_fixture.host.SdlEventFn)((void *)(uintptr_t)event);
}

int32_t cuo_fixture_call_cmd_list(void) {
    if (!g_fixture.host_present || g_fixture.host.CmdListFn == NULL) return 0;
    void *ptr = NULL;
    int len = 0;
    typedef void (*Fn)(void **, int *);
    g_fixture.cmd_called = 0;
    g_fixture.cmd_len = 0;
    g_fixture.cmd_byte_count = 0;
    ((Fn)g_fixture.host.CmdListFn)(&ptr, &len);
    g_fixture.cmd_called = 1;
    g_fixture.cmd_len = len;
    if (ptr != NULL && len > 0) {
        size_t bytes = len > (int)sizeof(g_fixture.cmd_bytes) ? sizeof(g_fixture.cmd_bytes) : (size_t)len;
        // When len is a command count (216-byte records), copy that many bytes so the
        // fixture can expose the first record's type and data.
        if (len <= 64) {
            bytes = (size_t)len;
        } else if (bytes > sizeof(g_fixture.cmd_bytes)) {
            bytes = sizeof(g_fixture.cmd_bytes);
        }
        memcpy(g_fixture.cmd_bytes, ptr, bytes);
        g_fixture.cmd_byte_count = (int)bytes;
    }
    return 1;
}

int32_t cuo_fixture_cmd_len(void) {
    return g_fixture.cmd_len;
}

int32_t cuo_fixture_cmd_byte_count(void) {
    return g_fixture.cmd_byte_count;
}

int32_t cuo_fixture_cmd_byte(int32_t index) {
    if (index < 0 || index >= g_fixture.cmd_byte_count) {
        return -1;
    }
    return (int32_t)g_fixture.cmd_bytes[index];
}

int32_t cuo_fixture_call_packet_in(uint8_t *buf, size_t cap, int32_t len) {
    if (!g_fixture.host_present || g_fixture.host.PacketInFn == NULL) {
        g_fixture.last_packet_len = len;
        g_fixture.last_packet_keep = 1;
        return 1;
    }
    int length = len;
    if (length < 0) length = 0;
    if ((size_t)length > cap) length = (int)cap;
    typedef int (*Fn)(void *, int *);
    int keep = ((Fn)g_fixture.host.PacketInFn)(buf, &length);
    g_fixture.last_packet_keep = keep != 0 ? 1 : 0;
    g_fixture.last_packet_len = length;
    return g_fixture.last_packet_keep;
}

int32_t cuo_fixture_call_packet_out(uint8_t *buf, size_t cap, int32_t len) {
    if (!g_fixture.host_present || g_fixture.host.PacketOutFn == NULL) {
        g_fixture.last_packet_out_len = len;
        g_fixture.last_packet_out_keep = 1;
        return 1;
    }
    int length = len;
    if (length < 0) length = 0;
    if ((size_t)length > cap) length = (int)cap;
    typedef int (*Fn)(void *, int *);
    int keep = ((Fn)g_fixture.host.PacketOutFn)(buf, &length);
    g_fixture.last_packet_out_keep = keep != 0 ? 1 : 0;
    g_fixture.last_packet_out_len = length;
    return g_fixture.last_packet_out_keep;
}

int32_t cuo_fixture_last_packet_len(void) {
    return g_fixture.last_packet_len;
}

int32_t cuo_fixture_last_packet_out_len(void) {
    return g_fixture.last_packet_out_len;
}

// ── Client callback records ──────────────────────────────────────────────────

int32_t cuo_fixture_recv_calls(void) { return g_fixture.recv_calls; }
int32_t cuo_fixture_send_calls(void) { return g_fixture.send_calls; }
int32_t cuo_fixture_packet_length_calls(void) { return g_fixture.packet_length_calls; }
int32_t cuo_fixture_cast_spell_calls(void) { return g_fixture.cast_spell_calls; }
int32_t cuo_fixture_last_cast_spell(void) { return g_fixture.last_cast_spell; }
int32_t cuo_fixture_set_title_calls(void) { return g_fixture.set_title_calls; }
int32_t cuo_fixture_last_title_len(void) { return g_fixture.last_title_len; }

int64_t cuo_fixture_title_copy(uint8_t *out, size_t cap) {
    size_t n = (size_t)g_fixture.last_title_len;
    size_t copied = n < cap ? n : cap;
    if (copied > 0u && out != NULL) {
        memcpy(out, g_fixture.last_title, copied);
    }
    return (int64_t)copied;
}

int32_t cuo_fixture_cliloc_calls(void) { return g_fixture.cliloc_calls; }
int32_t cuo_fixture_last_cliloc(void) { return g_fixture.last_cliloc; }
int32_t cuo_fixture_last_cliloc_args_len(void) { return g_fixture.last_cliloc_args_len; }
int32_t cuo_fixture_last_cliloc_result_len(void) { return g_fixture.last_cliloc_result_len; }

int64_t cuo_fixture_cliloc_args_copy(uint8_t *out, size_t cap) {
    size_t n = (size_t)g_fixture.last_cliloc_args_len;
    size_t copied = n < cap ? n : cap;
    if (copied > 0u && out != NULL) {
        memcpy(out, g_fixture.last_cliloc_args, copied);
    }
    return (int64_t)copied;
}

int64_t cuo_fixture_cliloc_result_copy(uint8_t *out, size_t cap) {
    size_t n = (size_t)g_fixture.last_cliloc_result_len;
    size_t copied = n < cap ? n : cap;
    if (copied > 0u && out != NULL) {
        memcpy(out, g_fixture.last_cliloc_result, copied);
    }
    return (int64_t)copied;
}

int32_t cuo_fixture_request_move_calls(void) { return g_fixture.request_move_calls; }
int32_t cuo_fixture_last_request_dir(void) { return g_fixture.last_request_dir; }
int32_t cuo_fixture_last_request_run(void) { return g_fixture.last_request_run; }
int32_t cuo_fixture_position_calls(void) { return g_fixture.position_calls; }
int32_t cuo_fixture_reflection_calls(void) { return g_fixture.reflection_calls; }
int32_t cuo_fixture_last_reflection_code(void) { return g_fixture.last_reflection_code; }
int32_t cuo_fixture_last_reflection_value(void) { return g_fixture.last_reflection_value; }
