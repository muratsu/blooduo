// SPDX-License-Identifier: BSD-2-Clause
#if BLOODUO_DIFF_HARNESS
using System;
using Microsoft.Xna.Framework.Graphics;
using SDL3;

namespace ClassicUO.Network
{
    // Offline runs have no plugins. The bundled cuoapi.dll is x86-64 only.
    internal static unsafe class Plugin
    {
        internal static void Create(string path) { }
        internal static void Tick() { }
        internal static void OnClosing() { }
        internal static void OnFocusGained() { }
        internal static void OnFocusLost() { }
        internal static void OnConnected() { }
        internal static void OnDisconnected() { }
        internal static void UpdatePlayerPosition(int x, int y, int z) { }
        internal static void ProcessDrawCmdList(GraphicsDevice device) { }
        internal static void ProcessMouse(int button, int wheel) { }
        internal static int ProcessWndProc(SDL.SDL_Event* e) => 0;
        internal static bool ProcessHotkeys(int key, int mod, bool pressed) => true;
        internal static bool ProcessRecvPacket(byte[] data, ref int length) => true;
        internal static bool ProcessSendPacket(ref Span<byte> message) => true;
        internal static bool OnPluginRecv_new(IntPtr buffer, ref int length) => false;
        internal static bool OnPluginSend_new(IntPtr buffer, ref int length) => false;
        internal static bool RequestMove(int dir, bool run) => false;
        internal static bool GetPlayerPosition(out int x, out int y, out int z)
        {
            x = y = z = 0;
            return false;
        }
    }
}
#endif
