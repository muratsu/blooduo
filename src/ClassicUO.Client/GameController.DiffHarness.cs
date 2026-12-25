// SPDX-License-Identifier: BSD-2-Clause
// Test-only deterministic driver hooks for the differential harness.
// Compiled only with -p:BloodUoDiffHarness=true.
#if BLOODUO_DIFF_HARNESS

using ClassicUO.Game.Managers;
using ClassicUO.Input;
using Microsoft.Xna.Framework;
using System;
using static SDL3.SDL;

namespace ClassicUO
{
    internal unsafe partial class GameController
    {
        internal void DiffAdvance(uint deltaMs, bool draw)
        {
            uint total = Time.Ticks + deltaMs;
            var gameTime = new GameTime(
                TimeSpan.FromMilliseconds(total),
                TimeSpan.FromMilliseconds(deltaMs)
            );
            base.Update(gameTime);
            Time.Ticks = total;
            Time.Delta = deltaMs / 1000f;
            if (draw)
            {
                base.Draw(gameTime);
            }
        }

        internal void DiffPointerMove(int x, int y)
        {
            SDL_WarpMouseInWindow(Window.Handle, x, y);
            Mouse.MouseInWindow = true;
            Mouse.Update();
            Scene?.OnMouseDragging();
            UIManager.OnMouseDragging();
        }

        internal void DiffPointerDown(int x, int y, string button)
        {
            SDL_WarpMouseInWindow(Window.Handle, x, y);
            Mouse.MouseInWindow = true;
            Mouse.Update();
            MouseButtonType type = button == "right" ? MouseButtonType.Right : MouseButtonType.Left;
            Mouse.ButtonPress(type);
            UIManager.OnMouseButtonDown(type);
        }

        internal void DiffPointerUp(int x, int y, string button)
        {
            SDL_WarpMouseInWindow(Window.Handle, x, y);
            Mouse.MouseInWindow = true;
            Mouse.Update();
            MouseButtonType type = button == "right" ? MouseButtonType.Right : MouseButtonType.Left;
            Mouse.ButtonRelease(type);
            UIManager.OnMouseButtonUp(type);
        }
    }
}
#endif
