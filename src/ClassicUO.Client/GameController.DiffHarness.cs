// SPDX-License-Identifier: BSD-2-Clause
// Test-only deterministic driver hooks for the differential harness.
// Compiled only with -p:BloodUoDiffHarness=true.
#if BLOODUO_DIFF_HARNESS

using ClassicUO.Game.Managers;
using ClassicUO.Input;
using Microsoft.Xna.Framework;
using Microsoft.Xna.Framework.Graphics;
using System;
using System.Text.Json;
using static SDL3.SDL;

namespace ClassicUO
{
    internal unsafe partial class GameController
    {
        // Feed recorded controls through the same double-click, scene and UI routing as SDL.
        internal void ReplayControl(JsonElement row)
        {
            SDL_Event input = default;
            string op = row.GetProperty("op").GetString();
            if (op == "keydown" || op == "keyup")
            {
                input.key.type = op == "keydown" ? SDL_EventType.SDL_EVENT_KEY_DOWN : SDL_EventType.SDL_EVENT_KEY_UP;
                input.key.key = row.GetProperty("key").GetUInt32();
            }
            else
            {
                Mouse.MouseInWindow = true;
                Mouse.Position = new Point(row.GetProperty("x").GetInt32(), row.GetProperty("y").GetInt32());
                string button = row.GetProperty("button").GetString();
                if (op == "scroll")
                {
                    input.wheel.type = SDL_EventType.SDL_EVENT_MOUSE_WHEEL;
                    input.wheel.y = button == "up" ? 1 : -1;
                }
                else
                {
                    input.type = (uint)(op switch
                    {
                        "pointer_move" => SDL_EventType.SDL_EVENT_MOUSE_MOTION,
                        "pointer_down" => SDL_EventType.SDL_EVENT_MOUSE_BUTTON_DOWN,
                        "pointer_up" => SDL_EventType.SDL_EVENT_MOUSE_BUTTON_UP,
                        _ => throw new ArgumentException("Invalid pointer input")
                    });
                    input.button.button = (byte)(button == "right" ? MouseButtonType.Right : MouseButtonType.Left);
                }
            }
            HandleSdlEvent(new IntPtr(1), &input);
        }

        // Live script input is injected through the same SDL event path as user input.
        internal void DiffScriptEvent(string op, int x, int y, string button, uint key)
        {
            SDL_Event input = default;
            if (op == "keydown" || op == "keyup")
            {
                input.key.type = op == "keydown" ? SDL_EventType.SDL_EVENT_KEY_DOWN : SDL_EventType.SDL_EVENT_KEY_UP;
                input.key.key = key;
            }
            else
            {
                Mouse.MouseInWindow = true;
                Mouse.Position = new Point(x, y);
                if (op == "scroll")
                {
                    input.wheel.type = SDL_EventType.SDL_EVENT_MOUSE_WHEEL;
                    input.wheel.y = button == "up" ? 1 : -1;
                }
                else
                {
                    input.type = (uint)(op switch
                    {
                        "pointer_move" => SDL_EventType.SDL_EVENT_MOUSE_MOTION,
                        "pointer_down" => SDL_EventType.SDL_EVENT_MOUSE_BUTTON_DOWN,
                        "pointer_up" => SDL_EventType.SDL_EVENT_MOUSE_BUTTON_UP,
                        _ => throw new ArgumentException("Invalid scripted pointer input")
                    });
                    input.button.button = (byte)(button == "right" ? MouseButtonType.Right : MouseButtonType.Left);
                }
            }
            HandleSdlEvent(new IntPtr(1), &input);
        }

        internal RenderTarget2D DiffUiRenderTarget()
        {
            return _renderTargets?.UiRenderTarget;
        }

        internal void DiffAdvance(uint deltaMs, bool draw)
        {
            uint total = Time.Ticks + deltaMs;
            var gameTime = new GameTime(
                TimeSpan.FromMilliseconds(total),
                TimeSpan.FromMilliseconds(deltaMs)
            );
            Update(gameTime);
            Time.Ticks = total;
            Time.Delta = deltaMs / 1000f;
            if (draw)
            {
                Draw(gameTime);
            }
        }

        internal void DiffPointerMove(int x, int y)
        {
            Mouse.Position = new Point(x, y);
            Mouse.MouseInWindow = true;
            Mouse.Update();
            Scene?.OnMouseDragging();
            UIManager.OnMouseDragging();
        }

        internal void DiffPointerDown(int x, int y, string button)
        {
            Mouse.Position = new Point(x, y);
            Mouse.MouseInWindow = true;
            Mouse.Update();
            MouseButtonType type = button == "right" ? MouseButtonType.Right : MouseButtonType.Left;
            DiffAdvance(0, true);
            Mouse.ButtonPress(type);
            if (!Scene.OnMouseDown(type)) UIManager.OnMouseButtonDown(type);
        }

        internal void DiffPointerUp(int x, int y, string button)
        {
            Mouse.Position = new Point(x, y);
            Mouse.MouseInWindow = true;
            Mouse.Update();
            MouseButtonType type = button == "right" ? MouseButtonType.Right : MouseButtonType.Left;
            if (!Scene.OnMouseUp(type) || UIManager.LastControlMouseDown(type) != null)
                UIManager.OnMouseButtonUp(type);
            Mouse.ButtonRelease(type);
        }
    }
}
#endif
