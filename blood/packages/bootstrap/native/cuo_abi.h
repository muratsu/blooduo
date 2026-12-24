#ifndef CUO_PLUGIN_ABI_H
#define CUO_PLUGIN_ABI_H

#include <stddef.h>
#include <stdint.h>

// Mirrors ClassicUO.Bootstrap/src/Program.cs HostBindings (15 pointers, in order).
typedef struct CuoHostBindings {
    void *InitializeFn;
    void *LoadPluginFn;
    void *TickFn;
    void *ClosingFn;
    void *FocusGainedFn;
    void *FocusLostFn;
    void *ConnectedFn;
    void *DisconnectedFn;
    void *HotkeyFn;
    void *MouseFn;
    void *CmdListFn;
    void *SdlEventFn;
    void *UpdatePlayerPosFn;
    void *PacketInFn;
    void *PacketOutFn;
} CuoHostBindings;

// Mirrors ClassicUO.Bootstrap/src/Program.cs ClientBindings (9 pointers, in order).
typedef struct CuoClientBindings {
    void *PluginRecvFn;
    void *PluginSendFn;
    void *PacketLengthFn;
    void *CastSpellFn;
    void *SetWindowTitleFn;
    void *GetClilocFn;
    void *RequestMoveFn;
    void *GetPlayerPositionFn;
    void *ReflectionCmdFn;
} CuoClientBindings;

#define CUO_ABI_ASSERT(name, expr) typedef char cuo_abi_assert_##name[(expr) ? 1 : -1]

CUO_ABI_ASSERT(host_size, sizeof(CuoHostBindings) == 15u * sizeof(void *));
CUO_ABI_ASSERT(client_size, sizeof(CuoClientBindings) == 9u * sizeof(void *));
CUO_ABI_ASSERT(host_init, offsetof(CuoHostBindings, InitializeFn) == 0u * sizeof(void *));
CUO_ABI_ASSERT(host_load, offsetof(CuoHostBindings, LoadPluginFn) == 1u * sizeof(void *));
CUO_ABI_ASSERT(host_tick, offsetof(CuoHostBindings, TickFn) == 2u * sizeof(void *));
CUO_ABI_ASSERT(host_closing, offsetof(CuoHostBindings, ClosingFn) == 3u * sizeof(void *));
CUO_ABI_ASSERT(host_focus_gained, offsetof(CuoHostBindings, FocusGainedFn) == 4u * sizeof(void *));
CUO_ABI_ASSERT(host_focus_lost, offsetof(CuoHostBindings, FocusLostFn) == 5u * sizeof(void *));
CUO_ABI_ASSERT(host_connected, offsetof(CuoHostBindings, ConnectedFn) == 6u * sizeof(void *));
CUO_ABI_ASSERT(host_disconnected, offsetof(CuoHostBindings, DisconnectedFn) == 7u * sizeof(void *));
CUO_ABI_ASSERT(host_hotkey, offsetof(CuoHostBindings, HotkeyFn) == 8u * sizeof(void *));
CUO_ABI_ASSERT(host_mouse, offsetof(CuoHostBindings, MouseFn) == 9u * sizeof(void *));
CUO_ABI_ASSERT(host_cmd_list, offsetof(CuoHostBindings, CmdListFn) == 10u * sizeof(void *));
CUO_ABI_ASSERT(host_sdl_event, offsetof(CuoHostBindings, SdlEventFn) == 11u * sizeof(void *));
CUO_ABI_ASSERT(host_update_pos, offsetof(CuoHostBindings, UpdatePlayerPosFn) == 12u * sizeof(void *));
CUO_ABI_ASSERT(host_packet_in, offsetof(CuoHostBindings, PacketInFn) == 13u * sizeof(void *));
CUO_ABI_ASSERT(host_packet_out, offsetof(CuoHostBindings, PacketOutFn) == 14u * sizeof(void *));

CUO_ABI_ASSERT(client_recv, offsetof(CuoClientBindings, PluginRecvFn) == 0u * sizeof(void *));
CUO_ABI_ASSERT(client_send, offsetof(CuoClientBindings, PluginSendFn) == 1u * sizeof(void *));
CUO_ABI_ASSERT(client_packet_len, offsetof(CuoClientBindings, PacketLengthFn) == 2u * sizeof(void *));
CUO_ABI_ASSERT(client_cast_spell, offsetof(CuoClientBindings, CastSpellFn) == 3u * sizeof(void *));
CUO_ABI_ASSERT(client_title, offsetof(CuoClientBindings, SetWindowTitleFn) == 4u * sizeof(void *));
CUO_ABI_ASSERT(client_cliloc, offsetof(CuoClientBindings, GetClilocFn) == 5u * sizeof(void *));
CUO_ABI_ASSERT(client_request_move, offsetof(CuoClientBindings, RequestMoveFn) == 6u * sizeof(void *));
CUO_ABI_ASSERT(client_player_pos, offsetof(CuoClientBindings, GetPlayerPositionFn) == 7u * sizeof(void *));
CUO_ABI_ASSERT(client_reflection, offsetof(CuoClientBindings, ReflectionCmdFn) == 8u * sizeof(void *));

#undef CUO_ABI_ASSERT

#endif
