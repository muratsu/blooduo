// SPDX-License-Identifier: BSD-2-Clause
#if BLOODUO_DIFF_HARNESS
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using static SDL3.SDL;
using System.Text.Json;
using ClassicUO.Configuration;
using ClassicUO.Game.Scenes;
using ClassicUO.Game.UI.Gumps;
using ClassicUO.Game.Managers;
using ClassicUO.Input;
using ClassicUO.Network;
using Microsoft.Xna.Framework;
using Microsoft.Xna.Framework.Graphics;

namespace ClassicUO
{
    internal static partial class BloodUoDiffHarness
    {
        internal static bool Local { get; private set; }
        internal static bool Offline { get; private set; }
        private static bool entered;
        private static readonly List<object> events = new();
        private static readonly List<object> actions = new();
        private static readonly Dictionary<string, uint> identities = new();
        private static StreamWriter writer;
        private static string folder;
        private static uint started, previous;
        private static int index, seconds;
        private static string failure;
        private static long bytes;
        private static bool finished, buttonChanged;
        private static readonly List<uint> steps = new();
        private static uint lastUpdate;
        internal static void Clock()
        {
            if (!Local || Offline || !entered) return;
            steps.Add(Time.Ticks - lastUpdate);
            lastUpdate = Time.Ticks;
        }

        private static void ConfigureView()
        {
            var profile = ProfileManager.CurrentProfile;
            profile.GameWindowPosition = Point.Zero;
            profile.GameWindowSize = new Point(640, 480);
            profile.DefaultScale = 1;
        }

        internal static void Receive(ReadOnlySpan<byte> packet)
        {
            if (!Local || Offline || finished || packet.IsEmpty) return;
            if (packet[0] == 0x1B)
            {
                if (entered) failure = "second world entry";
                entered = true;
                started = previous = lastUpdate = Time.Ticks;
                steps.Add(0);
                ProfileManager.Load("BloodUO Lab", LoginScene.Account, "Test Pilot");
                ConfigureView();
            }
            if (!entered) return;
            if (packet[0] is 0x80 or 0x82 or 0x8C or 0x91 or 0xA8 or 0xA9 or 0xEF)
            {
                failure = "unexpected login transition";
                return;
            }
            bytes += packet.Length;
            if (bytes > 16000000) { failure = "capture size limit"; return; }
            events.Add(new { step = steps.Count - 1, packet = Convert.ToHexString(packet) });
        }

        internal static void Sent(ReadOnlySpan<byte> packet)
        {
            if (!Local || !entered || packet.IsEmpty || finished) return;
            // Never persist outbound bytes, including account and character creation traffic.
            var action = TranslateOutgoing(packet.ToArray(), identities);
            if (action != null) actions.Add(action);
        }

        internal static void Control(SDL_Event input)
        {
            if (!entered || finished) return;
            switch ((SDL_EventType)input.type)
            {
                case SDL_EventType.SDL_EVENT_KEY_DOWN:
                case SDL_EventType.SDL_EVENT_KEY_UP:
                    uint key = input.key.key;
                    if ((input.key.mod & ~Keyboard.IgnoreKeyMod) != 0 ||
                        key is not (9 or 13 or 27 or 0x4000003A or 0x4000003B or >= 0x4000004F and <= 0x40000052))
                    {
                        failure = "unsupported keyboard input";
                        return;
                    }
                    events.Add(new { step = steps.Count, op = input.key.type == SDL_EventType.SDL_EVENT_KEY_DOWN ? "keydown" : "keyup", key });
                    buttonChanged = true;
                    break;
                case SDL_EventType.SDL_EVENT_TEXT_INPUT:
                    failure = "text capture is disabled";
                    break;
                case SDL_EventType.SDL_EVENT_MOUSE_WHEEL:
                    Mouse.Update();
                    events.Add(new { step = steps.Count, op = "scroll", x = Mouse.Position.X, y = Mouse.Position.Y,
                        button = input.wheel.y > 0 ? "up" : "down" });
                    buttonChanged = true;
                    break;
            }
        }

        internal static void Pointer(string op, MouseButtonType button)
        {
            if (!Local || Offline || !entered || finished) return;
            if (button != MouseButtonType.Left && button != MouseButtonType.Right)
            {
                failure = "unsupported mouse button";
                return;
            }
            if (op != "pointer_move") buttonChanged = true;
            events.Add(new { step = steps.Count, op, x = Mouse.Position.X, y = Mouse.Position.Y,
                button = button == MouseButtonType.Right ? "right" : "left" });
        }

        private static object State(GameController game)
        {
            var world = game.UO.World;
            var p = world.Player;
            if (p == null) throw new InvalidOperationException("Missing player");
            return new { serial = p.Serial, x = p.X, y = p.Y, z = p.Z, graphic = p.Graphic,
                direction = (int)p.Direction & 7, hits = p.Hits, max_hits = p.HitsMax,
                map = world.MapIndex, targeting = world.TargetManager.IsTargeting,
                health_bars = UIManager.Gumps.Count(g => g is BaseHealthBarGump && !g.IsDisposed),
                held = game.UO.GameCursor.ItemHold.Enabled };
        }

        private static void Screenshot(GameController game, int frame)
        {
            var device = game.GraphicsDevice;
            int w = device.PresentationParameters.BackBufferWidth;
            int h = device.PresentationParameters.BackBufferHeight;
            var pixels = new Color[w * h];
            device.GetBackBufferData(pixels);
            using var texture = new Texture2D(device, w, h);
            texture.SetData(pixels);
            using var file = File.Create(Path.Combine(folder, $"{frame}.png"));
            texture.SaveAsPng(file, w, h);
        }

        internal static void Frame(GameController game)
        {
            if (!Local || Offline || finished) return;
            if (!entered)
            {
                if (Time.Ticks > 45000) throw new TimeoutException("Local login timed out");
                return;
            }
            if (!NetClient.Socket.IsConnected) failure = "disconnected";
            if (Time.Ticks - started > 120000) failure = "two minute capture limit";
            if (failure != null) { game.Exit(); return; }
            bool active = game.Scene is GameScene;
            bool end = active && ((seconds > 0 && Time.Ticks - started >= seconds * 1000)
                || File.Exists(Path.Combine(folder, "stop")));
            if (!end && events.Count == 0 && actions.Count == 0 && Time.Ticks - previous < 250) return;
            var world = game.UO.World;
            identities["player"] = world.Player.Serial;
            bool image = end || (active && buttonChanged);
            buttonChanged = false;
            if (image) Screenshot(game, index);
            if (steps.Count == 0) steps.Add(0);
            writer.WriteLine(JsonSerializer.Serialize(new { index, delta = Time.Ticks - previous,
                image, steps, events, actions, state = State(game), active }));
            steps.Clear();
            events.Clear();
            actions.Clear();
            previous = Time.Ticks;
            index++;
            if (end) { finished = true; game.Exit(); }
        }

        private static void Replay(GameController game, string source)
        {
            game.RunOneFrame();
            var world = game.UO.World;
            LoginScene.Account = "local";
            world.ServerName = "BloodUO Lab";
            ProfileManager.Load(world.ServerName, LoginScene.Account, "Test Pilot");
            ConfigureView();
            NetClient.DiffCaptureEnabled = true;
            entered = true;
            Time.Ticks = 1000;
            foreach (var line in File.ReadLines(source))
            {
                using var doc = JsonDocument.Parse(line);
                var row = doc.RootElement;
                var clock = row.GetProperty("steps");
                // FNA can run multiple updates before a draw. In particular, applying
                // world entry at the last update shifts every timer started by login.
                var stream = row.GetProperty("events").EnumerateArray();
                bool pending = stream.MoveNext();
                for (int i = 0; i < clock.GetArrayLength(); i++)
                {
                    while (pending && stream.Current.GetProperty("step").GetInt32() == i)
                    {
                        var e = stream.Current;
                        if (e.TryGetProperty("packet", out var packet))
                            PacketHandlers.Handler.Append(Convert.FromHexString(packet.GetString()), false);
                        else
                            game.ReplayControl(e);
                        pending = stream.MoveNext();
                    }
                    game.DiffAdvance(clock[i].GetUInt32(), i == clock.GetArrayLength() - 1);
                }
                if (pending) throw new InvalidDataException("Unconsumed frame input");
                identities["player"] = world.Player.Serial;
                if (row.GetProperty("image").GetBoolean()) Screenshot(game, index);
                writer.WriteLine(JsonSerializer.Serialize(new { index, actions, state = State(game),
                    active = game.Scene is GameScene }));
                actions.Clear();
                NetClient.DiffCapturedSends.Clear();
                index++;
            }
            finished = index > 0 && game.Scene is GameScene;
        }

        private static bool LocalRun(GameController game)
        {
            Local = true;
            Offline = _args.Contains("--local-replay");
            folder = ArgValue("--output");
            var settings = Settings.GlobalSettings;
            settings.IP = "127.0.0.1";
            settings.Port = 25934;
            settings.IgnoreRelayIp = true;
            settings.AutoLogin = !Offline;
            settings.SaveAccount = false;
            settings.Encryption = 0;
            settings.IsWindowMaximized = false;
            settings.WindowSize = new Point(640, 480);
            Directory.CreateDirectory(folder);
            using (writer = new StreamWriter(Path.Combine(folder, "frames.jsonl")))
            {
                if (Offline) Replay(game, ArgValue("--local-replay"));
                else
                {
                    seconds = int.Parse(ArgValue("--seconds"));
                    game.RunOneFrame();
                    ((LoginScene)game.Scene).Connect("LocalPilot", Environment.GetEnvironmentVariable("BUO_LAB_PASSWORD"));
                    game.Run();
                }
            }
            if (!finished || failure != null)
                throw new InvalidOperationException(failure ?? "Incomplete capture");
            return true;
        }
    }
}
#endif
