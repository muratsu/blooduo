// SPDX-License-Identifier: BSD-2-Clause
#if BLOODUO_DIFF_HARNESS
using System;
using System.Buffers.Binary;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using static SDL3.SDL;
using System.Text.Json;
using ClassicUO.Configuration;
using ClassicUO.Game;
using ClassicUO.Game.Data;
using ClassicUO.Game.GameObjects;
using ClassicUO.Game.Scenes;
using ClassicUO.Game.UI.Gumps;
using ClassicUO.Game.UI.Controls;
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
        private static readonly Dictionary<string, uint> scriptEntities = new();
        private static readonly Dictionary<string, (int X, int Y, int Z)> scriptPoints = new();
        private static string rolesPath;
        private static DateTime rolesStamp;
        private static bool rolesLoaded;
        private static StreamWriter writer;
        private static string folder;
        private static uint started, previous;
        private static int index, seconds;
        private static string failure;
        private static long bytes;
        private static bool finished, buttonChanged;
        private static bool saveUiLayer;
        private static readonly List<uint> steps = new();
        private static uint lastUpdate;
        private static Dictionary<string, object> lastState;
        private static bool hasLastState;
        private static Dictionary<string, object> lastEmittedState;
        private static Color[] lastEmittedPixels;
        private static int lastEmittedWidth, lastEmittedHeight;
        private static PendingAfter pendingAfter;

        private sealed class ScriptTarget
        {
            public string Kind = "point";
            public string Role;
            public string Container;
            public string Item;
            public string Button;
            public string GumpType;
            public string Control;
            public int X, Y, Z, Dx, Dy, ButtonId;
            public ScriptTarget Of;
        }

        private sealed class ScriptStep
        {
            public int AtMs;
            public string Op;
            public string Button = "left";
            public uint Key;
            public string Name;
            public bool HasTarget, HasFrom, HasTo;
            public bool Atomic;
            public ScriptTarget Target, From, To;
            public long DueMs;
        }

        private static bool scriptEnabled;
        private static string scriptPath;
        private static readonly List<ScriptStep> scriptEvents = new();
        private static readonly Queue<ScriptStep> pendingScriptSteps = new();
        private static int scriptIndex;
        private static long scriptExpansions;
        private static bool scriptInputOpen;

        private static int RecordedStep()
        {
            return scriptInputOpen ? Math.Max(0, steps.Count - 1) : steps.Count;
        }

        private static void RememberEmitted(Dictionary<string, object> state, Color[] pixels, int w, int h)
        {
            lastEmittedState = state;
            lastEmittedPixels = pixels;
            lastEmittedWidth = w;
            lastEmittedHeight = h;
        }

        private sealed class PendingAfter
        {
            public string GroupId;
            public List<string> Names;
            public List<Dictionary<string, object>> Evidence;
            public List<int> Crop;
        }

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
                if (scriptEnabled) Mouse.DiffFreezePointer = true;
                if (!string.IsNullOrEmpty(rolesPath))
                {
                    // The scenario role alias file can be published just after
                    // the setup outcome is written; wait briefly before world
                    // packets produce aliased observations/actions.
                    long deadline = Environment.TickCount64 + 750;
                    while (scriptEnabled && !File.Exists(rolesPath) && Environment.TickCount64 < deadline)
                        System.Threading.Thread.Sleep(5);
                    RefreshRoles();
                }
                started = previous = lastUpdate = Time.Ticks;
                steps.Add(0);
                if (packet.Length >= 5)
                {
                    identities["player"] = BinaryPrimitives.ReadUInt32BigEndian(packet.Slice(1, 4));
                }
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
                    events.Add(new { step = RecordedStep(), op = input.key.type == SDL_EventType.SDL_EVENT_KEY_DOWN ? "keydown" : "keyup", key });
                    buttonChanged = true;
                    break;
                case SDL_EventType.SDL_EVENT_TEXT_INPUT:
                    failure = "text capture is disabled";
                    break;
                case SDL_EventType.SDL_EVENT_MOUSE_WHEEL:
                    Mouse.Update();
                    events.Add(new { step = RecordedStep(), op = "scroll", x = Mouse.Position.X, y = Mouse.Position.Y,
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
            events.Add(new { step = RecordedStep(), op, x = Mouse.Position.X, y = Mouse.Position.Y,
                button = button == MouseButtonType.Right ? "right" : "left" });
        }

        private static string AliasOrNull(uint serial, Dictionary<string, uint> aliases)
        {
            if (serial == 0 || serial == 0xFFFFFFFF) return null;
            return SerialToAlias(serial, aliases);
        }

        private static string EntityKey(Dictionary<string, object> entry)
        {
            if (entry != null && entry.TryGetValue("role", out var role) && role is string text && text.Length > 0)
                return text;
            uint serial = entry != null && entry.TryGetValue("serial", out var s) ? Convert.ToUInt32(s) : 0u;
            return $"serial-{serial:x8}";
        }

        private static Dictionary<string, object> MobileObservation(Mobile mobile, string role)
        {
            return new Dictionary<string, object>
            {
                ["role"] = role,
                ["serial"] = mobile.Serial,
                ["graphic"] = mobile.Graphic,
                ["hue"] = mobile.Hue,
                ["hits"] = mobile.Hits,
                ["max_hits"] = mobile.HitsMax,
                ["dead"] = mobile.IsDead,
                ["x"] = mobile.X,
                ["y"] = mobile.Y,
                ["z"] = mobile.Z,
                ["direction"] = (int)mobile.Direction & 7
            };
        }

        private static List<Dictionary<string, object>> SortedObservations(
            List<Dictionary<string, object>> entries, params string[] keys)
        {
            entries.Sort((a, b) =>
            {
                foreach (string key in keys)
                {
                    object av = a.TryGetValue(key, out var x) ? x : null;
                    object bv = b.TryGetValue(key, out var y) ? y : null;
                    int cmp;
                    if (av is string sa && bv is string sb) cmp = string.CompareOrdinal(sa, sb);
                    else if (av is IComparable ca && bv != null) cmp = ca.CompareTo(Convert.ChangeType(bv, av.GetType()));
                    else cmp = string.CompareOrdinal(av?.ToString() ?? "", bv?.ToString() ?? "");
                    if (cmp != 0) return cmp;
                }
                return 0;
            });
            return entries;
        }

        private const int MaxGumpControlDepth = 16;
        private const int MaxGumpControlNodes = 1000;

        private static List<Dictionary<string, object>> ObserveGumps(out int healthBars)
        {
            healthBars = 0;
            var gumps = new List<Dictionary<string, object>>();
            foreach (Gump g in UIManager.Gumps)
            {
                if (g == null || g.IsDisposed) continue;
                string gumpType = g.GumpType.ToString();
                if (g is BaseHealthBarGump) healthBars++;
                if (!g.IsVisible) continue;
                if (gumpType == "Debug") continue;
                uint server = g.ServerSerial;
                uint local = g.LocalSerial;
                uint identity = server != 0 && server != 0xFFFFFFFF ? server : local;
                gumps.Add(new Dictionary<string, object>
                {
                    ["gump_type"] = gumpType,
                    ["type"] = g.GetType().Name,
                    ["serial"] = AliasOrNull(identity, identities),
                    ["x"] = g.X,
                    ["y"] = g.Y,
                    ["w"] = g.Width,
                    ["h"] = g.Height,
                    ["children"] = ObserveGumpChildren(g)
                });
            }
            SortedObservations(gumps, "serial", "gump_type", "x", "y", "w", "h");
            return gumps;
        }

        private static List<Dictionary<string, object>> ObserveGumpChildren(Gump gump)
        {
            var nodes = new List<Dictionary<string, object>>();
            if (gump?.Children == null) return nodes;
            var seen = new HashSet<Control> { gump };
            int remaining = MaxGumpControlNodes;
            foreach (Control child in gump.Children)
            {
                if (remaining <= 0) break;
                if (child == null || child.IsDisposed) continue;
                if (!seen.Add(child)) continue;
                nodes.Add(ObserveControlTree(child, 0, seen, ref remaining));
            }
            return nodes;
        }

        private static Dictionary<string, object> ObserveControlTree(
            Control control, int depth, HashSet<Control> seen, ref int remaining)
        {
            remaining--;
            var node = new Dictionary<string, object>
            {
                ["type"] = control.GetType().Name,
                ["x"] = control.ScreenCoordinateX,
                ["y"] = control.ScreenCoordinateY,
                ["w"] = control.Width,
                ["h"] = control.Height,
                ["local_x"] = control.X,
                ["local_y"] = control.Y,
                ["visible"] = control.IsVisible,
                ["enabled"] = control.IsEnabled,
                ["page"] = control.Page,
                ["active_page"] = control.Parent != null ? control.Parent.ActivePage : control.ActivePage
            };
            if (control.Tooltip is string tooltip) node["tooltip"] = tooltip;
            if (control is Button button) node["button_id"] = button.ButtonID;
            if (control.LocalSerial != 0) node["local_serial"] = control.LocalSerial;
            if (control.ServerSerial != 0) node["server_serial"] = control.ServerSerial;
            var children = new List<Dictionary<string, object>>();
            if (depth + 1 < MaxGumpControlDepth && control.Children != null)
            {
                foreach (Control child in control.Children)
                {
                    if (remaining <= 0) break;
                    if (child == null || child.IsDisposed) continue;
                    if (!seen.Add(child)) continue;
                    children.Add(ObserveControlTree(child, depth + 1, seen, ref remaining));
                }
            }
            node["children"] = children;
            return node;
        }

        private static Dictionary<string, object> State(GameController game)
        {
            var world = game.UO.World;
            var p = world.Player;
            if (p == null) throw new InvalidOperationException("Missing player");
            var tm = world.TargetManager;
            int width = game.GraphicsDevice?.PresentationParameters.BackBufferWidth ?? 640;
            int height = game.GraphicsDevice?.PresentationParameters.BackBufferHeight ?? 480;
            if (width <= 0) width = 640;
            if (height <= 0) height = 480;
            int pointerX = Math.Clamp(Mouse.Position.X, 0, width - 1);
            int pointerY = Math.Clamp(Mouse.Position.Y, 0, height - 1);

            var gumps = ObserveGumps(out int healthBars);

            var mobiles = new List<Dictionary<string, object>>();
            bool playerSeen = false;
            foreach (var mobile in world.Mobiles.Values)
            {
                if (mobile == null || mobile.IsDestroyed) continue;
                string role = mobile.Serial == p.Serial ? "player" : AliasOrNull(mobile.Serial, identities);
                var obs = MobileObservation(mobile, role);
                if (mobile.Serial == p.Serial) playerSeen = true;
                mobiles.Add(obs);
            }
            if (!playerSeen)
            {
                mobiles.Add(MobileObservation(p, "player"));
            }
            SortedObservations(mobiles, "role", "serial");

            var items = new List<Dictionary<string, object>>();
            foreach (var item in world.Items.Values)
            {
                if (item == null || item.IsDestroyed || item.Serial == 0) continue;
                uint container = item.Container;
                object parent = container != 0 && container != 0xFFFFFFFF
                    ? (object)AliasOrNull(container, identities)
                    : null;
                items.Add(new Dictionary<string, object>
                {
                    ["role"] = AliasOrNull(item.Serial, identities),
                    ["serial"] = item.Serial,
                    ["graphic"] = item.Graphic,
                    ["hue"] = item.Hue,
                    ["amount"] = item.Amount,
                    ["parent"] = parent,
                    ["layer"] = (int)item.Layer,
                    ["x"] = item.X,
                    ["y"] = item.Y,
                    ["z"] = item.Z
                });
            }
            SortedObservations(items, "role", "serial");

            ItemHold hold = game.UO.GameCursor?.ItemHold;
            bool heldEnabled = hold != null && hold.Enabled;
            object held = null;
            if (heldEnabled)
            {
                uint container = hold.Container;
                object heldParent = container != 0 && container != 0xFFFFFFFF
                    ? (object)AliasOrNull(container, identities)
                    : null;
                held = new Dictionary<string, object>
                {
                    ["role"] = AliasOrNull(hold.Serial, identities),
                    ["serial"] = hold.Serial,
                    ["container"] = heldParent,
                    ["graphic"] = hold.Graphic,
                    ["hue"] = hold.Hue,
                    ["amount"] = hold.Amount,
                    ["layer"] = (int)hold.Layer,
                    ["x"] = (int)hold.X,
                    ["y"] = (int)hold.Y,
                    ["z"] = (int)hold.Z
                };
            }

            var player = MobileObservation(p, "player");
            var target = new Dictionary<string, object>
            {
                ["active"] = tm.IsTargeting,
                ["cursor"] = tm.IsTargeting ? (object)tm.DiffCursorId : null,
                ["selected"] = AliasOrNull(tm.SelectedTarget, identities),
                ["last_target"] = AliasOrNull(tm.LastTargetInfo.Serial, identities)
            };
            var view = new Dictionary<string, object>
            {
                ["width"] = width,
                ["height"] = height,
                ["pointer_x"] = pointerX,
                ["pointer_y"] = pointerY
            };

            return new Dictionary<string, object>
            {
                ["schema"] = 2,
                ["serial"] = p.Serial,
                ["x"] = p.X,
                ["y"] = p.Y,
                ["z"] = p.Z,
                ["graphic"] = p.Graphic,
                ["direction"] = (int)p.Direction & 7,
                ["hits"] = p.Hits,
                ["max_hits"] = p.HitsMax,
                ["map"] = world.MapIndex,
                ["targeting"] = tm.IsTargeting,
                ["health_bars"] = healthBars,
                ["held"] = heldEnabled,
                ["view"] = view,
                ["player"] = player,
                ["mobiles"] = mobiles,
                ["items"] = items,
                ["gumps"] = gumps,
                ["held_item"] = held,
                ["target"] = target
            };
        }

        private static Color[] ReadPixels(GameController game, out int w, out int h)
        {
            var device = game.GraphicsDevice;
            w = device.PresentationParameters.BackBufferWidth;
            h = device.PresentationParameters.BackBufferHeight;
            var pixels = new Color[w * h];
            device.GetBackBufferData(pixels);
            return pixels;
        }

        private static void SavePixels(GameController game, Color[] pixels, int w, int h, int frame, string suffix = ".png")
        {
            if (pixels == null || w <= 0 || h <= 0) return;
            var device = game.GraphicsDevice;
            using var texture = new Texture2D(device, w, h);
            texture.SetData(pixels);
            using var file = File.Create(Path.Combine(folder, $"{frame}{suffix}"));
            texture.SaveAsPng(file, w, h);
        }

        private static void Screenshot(GameController game, int frame)
        {
            var pixels = ReadPixels(game, out int w, out int h);
            SavePixels(game, pixels, w, h, frame);
            if (saveUiLayer)
            {
                var ui = game.DiffUiRenderTarget();
                if (ui != null && ui.Width > 0 && ui.Height > 0)
                {
                    var uiPixels = new Color[ui.Width * ui.Height];
                    ui.GetData(uiPixels);
                    SavePixels(game, uiPixels, ui.Width, ui.Height, frame, ".ui.png");
                }
            }
        }

        private static string GetString(Dictionary<string, object> entry, string key, string fallback = "")
        {
            return entry != null && entry.TryGetValue(key, out var value) && value is string text ? text : fallback;
        }

        private static int GetInt(Dictionary<string, object> entry, string key, int fallback = 0)
        {
            if (entry == null || !entry.TryGetValue(key, out var value) || value == null) return fallback;
            try { return Convert.ToInt32(value); } catch { return fallback; }
        }

        private static List<Dictionary<string, object>> GetEntityList(
            Dictionary<string, object> state, string key, string keyField)
        {
            var result = new List<Dictionary<string, object>>();
            if (state == null || !state.TryGetValue(key, out var raw) || raw is not List<Dictionary<string, object>> list)
                return result;
            foreach (var entry in list)
            {
                if (entry != null) result.Add(entry);
            }
            return result;
        }

        private static Dictionary<string, Dictionary<string, object>> EntityMap(
            Dictionary<string, object> state, string key)
        {
            var map = new Dictionary<string, Dictionary<string, object>>();
            foreach (var entry in GetEntityList(state, key, key))
            {
                map[EntityKey(entry)] = entry;
            }
            return map;
        }

        private static List<string> SortedKeys(IEnumerable<string> keys)
        {
            var list = keys.ToList();
            list.Sort(StringComparer.Ordinal);
            return list;
        }

        private static Dictionary<string, object> Trigger(string name, List<string> entities, Dictionary<string, object> evidence)
        {
            return new Dictionary<string, object>
            {
                ["trigger"] = name,
                ["entities"] = entities,
                ["evidence"] = evidence
            };
        }

        private static List<Dictionary<string, object>> DetectTriggers(
            Dictionary<string, object> previousState,
            Dictionary<string, object> currentState,
            List<string> manual)
        {
            var triggers = new List<Dictionary<string, object>>();
            if (manual != null)
            {
                foreach (string name in manual)
                {
                    if (string.IsNullOrEmpty(name)) continue;
                    // Manual markers always use the canonical trigger name so replay
                    // reproduces them; the marker label stays in trigger evidence.
                    triggers.Add(Trigger("explicit", new List<string>(), new Dictionary<string, object>
                    {
                        ["manual"] = true,
                        ["name"] = name
                    }));
                }
            }
            if (previousState == null || currentState == null)
            {
                return triggers;
            }
            var prevMobiles = EntityMap(previousState, "mobiles");
            var curMobiles = EntityMap(currentState, "mobiles");
            var sharedMobiles = SortedKeys(prevMobiles.Keys.Where(k => curMobiles.ContainsKey(k)));
            var healthChanges = new List<Dictionary<string, object>>();
            foreach (string key in sharedMobiles)
            {
                var before = prevMobiles[key];
                var after = curMobiles[key];
                if (GetInt(before, "hits") == GetInt(after, "hits") &&
                    GetInt(before, "max_hits") == GetInt(after, "max_hits")) continue;
                healthChanges.Add(new Dictionary<string, object>
                {
                    ["entity"] = key,
                    ["from"] = new Dictionary<string, object>
                    {
                        ["hits"] = GetInt(before, "hits"),
                        ["max_hits"] = GetInt(before, "max_hits")
                    },
                    ["to"] = new Dictionary<string, object>
                    {
                        ["hits"] = GetInt(after, "hits"),
                        ["max_hits"] = GetInt(after, "max_hits")
                    }
                });
            }
            if (healthChanges.Count > 0)
            {
                triggers.Add(Trigger(
                    "health_update",
                    healthChanges.Select(c => (string)c["entity"]).ToList(),
                    new Dictionary<string, object> { ["changes"] = healthChanges }));
            }

            var bodyChanges = new List<Dictionary<string, object>>();
            foreach (string key in sharedMobiles)
            {
                var before = prevMobiles[key];
                var after = curMobiles[key];
                if (GetInt(before, "graphic") == GetInt(after, "graphic") &&
                    GetInt(before, "hue") == GetInt(after, "hue")) continue;
                bodyChanges.Add(new Dictionary<string, object>
                {
                    ["entity"] = key,
                    ["from"] = new Dictionary<string, object>
                    {
                        ["graphic"] = GetInt(before, "graphic"),
                        ["hue"] = GetInt(before, "hue")
                    },
                    ["to"] = new Dictionary<string, object>
                    {
                        ["graphic"] = GetInt(after, "graphic"),
                        ["hue"] = GetInt(after, "hue")
                    }
                });
            }
            if (bodyChanges.Count > 0)
            {
                triggers.Add(Trigger(
                    "body_changed",
                    bodyChanges.Select(c => (string)c["entity"]).ToList(),
                    new Dictionary<string, object> { ["changes"] = bodyChanges }));
            }

            var prevItems = EntityMap(previousState, "items");
            var curItems = EntityMap(currentState, "items");
            var removed = new List<Dictionary<string, object>>();
            foreach (string key in SortedKeys(prevMobiles.Keys.Where(k => !curMobiles.ContainsKey(k))))
            {
                var entry = prevMobiles[key];
                removed.Add(new Dictionary<string, object>
                {
                    ["entity"] = key,
                    ["kind"] = "mobile",
                    ["graphic"] = GetInt(entry, "graphic"),
                    ["hue"] = GetInt(entry, "hue")
                });
            }
            foreach (string key in SortedKeys(prevItems.Keys.Where(k => !curItems.ContainsKey(k))))
            {
                var entry = prevItems[key];
                removed.Add(new Dictionary<string, object>
                {
                    ["entity"] = key,
                    ["kind"] = "item",
                    ["graphic"] = GetInt(entry, "graphic"),
                    ["hue"] = GetInt(entry, "hue")
                });
            }
            if (removed.Count > 0)
            {
                triggers.Add(Trigger(
                    "object_disappeared",
                    removed.Select(r => (string)r["entity"]).ToList(),
                    new Dictionary<string, object> { ["removed"] = removed }));
            }

            var parentChanges = new List<Dictionary<string, object>>();
            foreach (string key in SortedKeys(prevItems.Keys.Where(k => curItems.ContainsKey(k))))
            {
                var before = prevItems[key];
                var after = curItems[key];
                string beforeParent = before.TryGetValue("parent", out var bp) ? bp as string : null;
                string afterParent = after.TryGetValue("parent", out var ap) ? ap as string : null;
                int beforeLayer = GetInt(before, "layer");
                int afterLayer = GetInt(after, "layer");
                if (beforeParent == afterParent && beforeLayer == afterLayer) continue;
                parentChanges.Add(new Dictionary<string, object>
                {
                    ["entity"] = key,
                    ["from"] = new Dictionary<string, object>
                    {
                        ["parent"] = beforeParent,
                        ["layer"] = beforeLayer
                    },
                    ["to"] = new Dictionary<string, object>
                    {
                        ["parent"] = afterParent,
                        ["layer"] = afterLayer
                    }
                });
            }
            if (parentChanges.Count > 0)
            {
                triggers.Add(Trigger(
                    "item_parent_changed",
                    parentChanges.Select(c => (string)c["entity"]).ToList(),
                    new Dictionary<string, object> { ["changes"] = parentChanges }));
            }
            return triggers;
        }

        private static int[] ViewportOf(Dictionary<string, object> state)
        {
            int width = 640, height = 480;
            if (state != null && state.TryGetValue("view", out var raw) && raw is Dictionary<string, object> view)
            {
                width = GetInt(view, "width", 640);
                height = GetInt(view, "height", 480);
            }
            return new[] { width, height };
        }

        private static int[] PointerOf(Dictionary<string, object> state)
        {
            int width = 640, height = 480;
            if (state != null && state.TryGetValue("view", out var raw) && raw is Dictionary<string, object> view)
            {
                width = GetInt(view, "width", 640);
                height = GetInt(view, "height", 480);
                int px = Math.Clamp(GetInt(view, "pointer_x", 0), 0, Math.Max(0, width - 1));
                int py = Math.Clamp(GetInt(view, "pointer_y", 0), 0, Math.Max(0, height - 1));
                return new[] { px, py };
            }
            return new[] { 0, 0 };
        }

        private static List<int> CropBoundsOf(Dictionary<string, object> state)
        {
            int[] size = ViewportOf(state);
            int width = size[0], height = size[1];
            int[] pointer = PointerOf(state);
            int w = Math.Min(96, width);
            int h = Math.Min(96, height);
            int x = Math.Clamp(pointer[0] - w / 2, 0, Math.Max(0, width - w));
            int y = Math.Clamp(pointer[1] - h / 2, 0, Math.Max(0, height - h));
            return new List<int> { x, y, w, h };
        }

        private static Dictionary<string, object> MakeVisual(
            Dictionary<string, object> state,
            string groupId,
            List<string> names,
            List<Dictionary<string, object>> evidence,
            string phase,
            List<int> crop)
        {
            var entities = new SortedSet<string>(StringComparer.Ordinal);
            foreach (var item in evidence)
            {
                if (item.TryGetValue("entities", out var raw) && raw is List<string> list)
                {
                    foreach (string entity in list) entities.Add(entity);
                }
            }
            int[] viewport = ViewportOf(state);
            return new Dictionary<string, object>
            {
                ["id"] = groupId,
                ["trigger"] = names[0],
                ["triggers"] = names,
                ["phase"] = phase,
                ["entities"] = entities.ToList(),
                ["crop"] = crop,
                ["pointer"] = PointerOf(state),
                ["viewport"] = new List<int> { viewport[0], viewport[1] },
                ["evidence"] = evidence
            };
        }

        private static Dictionary<string, object> MakeRow(
            int rowIndex,
            bool image,
            long delta,
            List<uint> rowSteps,
            List<object> rowEvents,
            List<object> rowActions,
            Dictionary<string, object> state,
            bool active,
            List<string> triggerNames,
            List<Dictionary<string, object>> triggerEvidence,
            Dictionary<string, object> visual,
            List<string> manual)
        {
            var row = new Dictionary<string, object>
            {
                ["index"] = rowIndex,
                ["delta"] = delta,
                ["image"] = image,
                ["steps"] = rowSteps,
                ["events"] = rowEvents,
                ["actions"] = rowActions,
                ["state"] = state,
                ["active"] = active,
                ["observation_version"] = 2,
                ["triggers"] = triggerNames ?? new List<string>(),
                ["trigger_evidence"] = triggerEvidence ?? new List<Dictionary<string, object>>()
            };
            if (manual != null && manual.Count > 0) row["manual_triggers"] = manual;
            if (visual != null) row["visual"] = visual;
            return row;
        }

        private static List<string> ConsumeManualTriggers()
        {
            var names = new List<string>();
            foreach (string name in new[] { "checkpoint", "screenshot", "trigger" })
            {
                string path = Path.Combine(folder, name);
                if (!File.Exists(path)) continue;
                try { File.Delete(path); } catch { }
                names.Add("explicit");
                break;
            }
            return names;
        }

        private static void AnnotateVisualRows(List<Dictionary<string, object>> rows)
        {
            foreach (var row in rows) row.Remove("visual");
            for (int i = 0; i < rows.Count; i++)
            {
                if (rows[i].TryGetValue("triggers", out var rawNames) && rawNames is List<string> names && names.Count > 0)
                {
                    var evidence = rows[i].TryGetValue("trigger_evidence", out var rawEvidence)
                        && rawEvidence is List<Dictionary<string, object>> ev
                        ? ev
                        : new List<Dictionary<string, object>>();
                    int rowIndex = rows[i].TryGetValue("index", out var idx) ? Convert.ToInt32(idx) : i;
                    string groupId = $"trigger-{rowIndex}-{names[0]}";
                    var duringState = rows[i].TryGetValue("state", out var ds) ? ds as Dictionary<string, object> : null;
                    var crop = CropBoundsOf(duringState);
                    if (i > 0 && !rows[i - 1].ContainsKey("visual")
                        && rows[i - 1].TryGetValue("state", out var bs) && bs is Dictionary<string, object> beforeState)
                    {
                        rows[i - 1]["visual"] = MakeVisual(beforeState, groupId, names, evidence, "before", crop);
                    }
                    rows[i]["visual"] = MakeVisual(duringState, groupId, names, evidence, "during", crop);
                    if (i + 1 < rows.Count && !rows[i + 1].ContainsKey("visual")
                        && rows[i + 1].TryGetValue("state", out var asState) && asState is Dictionary<string, object> afterState)
                    {
                        rows[i + 1]["visual"] = MakeVisual(afterState, groupId, names, evidence, "after", crop);
                    }
                }
            }
        }

        private static void RefreshRoles()
        {
            if (string.IsNullOrEmpty(rolesPath) || !File.Exists(rolesPath)) return;
            var stamp = File.GetLastWriteTimeUtc(rolesPath);
            if (rolesLoaded && stamp == rolesStamp) return;
            identities.Clear();
            scriptEntities.Clear();
            scriptPoints.Clear();
            LoadRoles(rolesPath);
        }

        private static bool TryParseSerial(JsonElement value, out uint serial)
        {
            serial = 0;
            try
            {
                if (value.ValueKind == JsonValueKind.Number)
                {
                    serial = value.GetUInt32();
                    return true;
                }
                if (value.ValueKind == JsonValueKind.String)
                {
                    string text = value.GetString() ?? "";
                    if (text.StartsWith("0x", StringComparison.OrdinalIgnoreCase))
                        serial = Convert.ToUInt32(text.Substring(2), 16);
                    else if (!uint.TryParse(text, out serial))
                        serial = Convert.ToUInt32(text, 16);
                    return true;
                }
            }
            catch { }
            return false;
        }

        private static void LoadRoles(string path)
        {
            if (string.IsNullOrEmpty(path) || !File.Exists(path)) return;
            rolesPath = path;
            rolesStamp = File.GetLastWriteTimeUtc(path);
            rolesLoaded = true;
            using var doc = JsonDocument.Parse(File.ReadAllText(path));
            var full = doc.RootElement;
            var root = full;
            if (root.TryGetProperty("roles", out var nested) && nested.ValueKind == JsonValueKind.Object) root = nested;
            else if (root.TryGetProperty("aliases", out var aliasesNested) && aliasesNested.ValueKind == JsonValueKind.Object) root = aliasesNested;
            if (root.ValueKind == JsonValueKind.Object)
            {
                foreach (var prop in root.EnumerateObject())
                {
                    if (TryParseSerial(prop.Value, out uint serial))
                        identities[prop.Name] = serial;
                }
            }
            if (full.ValueKind != JsonValueKind.Object) return;
            if (full.TryGetProperty("entities", out var entities) && entities.ValueKind == JsonValueKind.Object)
            {
                foreach (var prop in entities.EnumerateObject())
                {
                    if (TryParseSerial(prop.Value, out uint serial) && serial != 0)
                        scriptEntities[prop.Name] = serial;
                }
            }
            if (full.TryGetProperty("points", out var points) && points.ValueKind == JsonValueKind.Object)
            {
                foreach (var prop in points.EnumerateObject())
                {
                    if (prop.Value.ValueKind != JsonValueKind.Object) continue;
                    scriptPoints[prop.Name] = (
                        JsonInt(prop.Value, "x"),
                        JsonInt(prop.Value, "y"),
                        JsonInt(prop.Value, "z"));
                }
            }
        }

        private static int JsonInt(JsonElement e, string name, int fallback = 0)
        {
            if (e.TryGetProperty(name, out var value))
            {
                if (value.ValueKind == JsonValueKind.Number && value.TryGetInt32(out int number)) return number;
                if (value.ValueKind == JsonValueKind.String && int.TryParse(value.GetString(), out number)) return number;
            }
            return fallback;
        }

        private static string JsonString(JsonElement e, string name)
        {
            return e.TryGetProperty(name, out var value) && value.ValueKind == JsonValueKind.String
                ? value.GetString() : null;
        }

        private static ScriptTarget ParseScriptTarget(JsonElement e)
        {
            if (e.ValueKind != JsonValueKind.Object)
                throw new InvalidDataException("Script target must be an object");
            var target = new ScriptTarget
            {
                Kind = JsonString(e, "kind") ?? "point",
                Role = JsonString(e, "role") ?? JsonString(e, "entity"),
                Container = JsonString(e, "container"),
                Item = JsonString(e, "item"),
                Button = JsonString(e, "button"),
                GumpType = JsonString(e, "gump_type"),
                Control = JsonString(e, "control"),
                X = JsonInt(e, "x"),
                Y = JsonInt(e, "y"),
                Z = JsonInt(e, "z"),
                Dx = JsonInt(e, "dx"),
                Dy = JsonInt(e, "dy"),
                ButtonId = JsonInt(e, "button_id", int.MinValue),
            };
            if (e.TryGetProperty("of", out var of)) target.Of = ParseScriptTarget(of);
            return target;
        }

        private static uint ParseScriptKey(JsonElement value)
        {
            if (value.ValueKind == JsonValueKind.Number) return value.GetUInt32();
            if (value.ValueKind == JsonValueKind.String)
            {
                string name = (value.GetString() ?? "").Trim().ToLowerInvariant();
                return name switch
                {
                    "escape" or "esc" => 27u,
                    "tab" => 9u,
                    "return" or "enter" => 13u,
                    "f1" => 0x4000003A,
                    "f2" => 0x4000003B,
                    "right" => 0x4000004F,
                    "left" => 0x40000050,
                    "down" => 0x40000051,
                    "up" => 0x40000052,
                    _ => throw new InvalidDataException($"Unsupported script key '{name}'")
                };
            }
            throw new InvalidDataException("Script key must be a number or supported key name");
        }

        private static void LoadScript(string path)
        {
            scriptEvents.Clear();
            pendingScriptSteps.Clear();
            scriptIndex = 0;
            scriptExpansions = 0;
            using var doc = JsonDocument.Parse(File.ReadAllText(path));
            var root = doc.RootElement;
            if (root.ValueKind != JsonValueKind.Object)
                throw new InvalidDataException("Script must be a JSON object");
            if (JsonString(root, "schema") != "blooduo-live-script-v1")
                throw new InvalidDataException("Unsupported live script schema");
            if (!root.TryGetProperty("events", out var events) || events.ValueKind != JsonValueKind.Array)
                throw new InvalidDataException("Live script needs an events array");
            int order = 0;
            foreach (var evt in events.EnumerateArray())
            {
                if (evt.ValueKind != JsonValueKind.Object)
                    throw new InvalidDataException("Script event must be an object");
                string op = JsonString(evt, "op");
                if (string.IsNullOrEmpty(op)) throw new InvalidDataException("Script event needs an op");
                op = op switch
                {
                    "move" => "pointer_move",
                    "down" => "pointer_down",
                    "up" => "pointer_up",
                    _ => op
                };
                if (op is not ("pointer_move" or "pointer_down" or "pointer_up" or "click" or "double_click" or "drag" or "scroll" or "key" or "keydown" or "keyup" or "trigger"))
                    throw new InvalidDataException($"Unsupported script op '{op}'");
                var step = new ScriptStep
                {
                    AtMs = JsonInt(evt, "at_ms"),
                    Op = op,
                    Button = JsonString(evt, "button"),
                    Name = JsonString(evt, "name"),
                };
                if (step.AtMs < 0) throw new InvalidDataException("Script event at_ms must be non-negative");
                if (evt.TryGetProperty("target", out var target))
                {
                    step.Target = ParseScriptTarget(target);
                    step.HasTarget = true;
                }
                else if (evt.TryGetProperty("x", out _) || evt.TryGetProperty("y", out _))
                {
                    step.Target = new ScriptTarget { Kind = "point", X = JsonInt(evt, "x"), Y = JsonInt(evt, "y") };
                    step.HasTarget = true;
                }
                if (evt.TryGetProperty("from", out var from))
                {
                    step.From = ParseScriptTarget(from);
                    step.HasFrom = true;
                }
                if (evt.TryGetProperty("to", out var to))
                {
                    step.To = ParseScriptTarget(to);
                    step.HasTo = true;
                }
                if (evt.TryGetProperty("key", out var key))
                {
                    step.Key = ParseScriptKey(key);
                }
                if (op == "key" && !evt.TryGetProperty("key", out _))
                    throw new InvalidDataException("Script key event needs key");
                if (op is ("keydown" or "keyup") && !evt.TryGetProperty("key", out _))
                    throw new InvalidDataException("Script key event needs key");
                if (op == "trigger" && string.IsNullOrEmpty(step.Name))
                    throw new InvalidDataException("Script trigger event needs name");
                if (op is ("click" or "double_click") && !step.HasTarget)
                    throw new InvalidDataException($"Script {op} needs target or x/y");
                if (op == "drag" && !step.HasFrom)
                    throw new InvalidDataException("Script drag needs from target");
                if (op == "pointer_move" && !step.HasTarget)
                    throw new InvalidDataException("Script pointer_move needs target or x/y");
                if (op == "scroll")
                {
                    step.Button = string.IsNullOrEmpty(step.Button) ? "up" : step.Button;
                    if (step.Button is not ("up" or "down"))
                        throw new InvalidDataException("Script scroll button must be up or down");
                }
                else if (step.Button == null)
                {
                    step.Button = "left";
                }
                else if (step.Button is not ("left" or "right"))
                {
                    throw new InvalidDataException("Script pointer button must be left or right");
                }
                step.DueMs = step.AtMs;
                scriptEvents.Add(step);
                order++;
            }
            scriptEvents.Sort((a, b) =>
            {
                int cmp = a.AtMs.CompareTo(b.AtMs);
                return cmp;
            });
            scriptEnabled = true;
        }

        private static uint SerialForRole(string role)
        {
            if (!string.IsNullOrEmpty(role) && identities.TryGetValue(role, out uint serial) && serial != 0)
                return serial;
            throw new InvalidOperationException($"Script target role '{role}' is not mapped in roles metadata");
        }

        private static Control FindItemGumpControl(Control parent, uint serial)
        {
            foreach (Control child in parent.Children)
            {
                if (child == null || child.IsDisposed) continue;
                if (child is ItemGump && child.LocalSerial == serial) return child;
                var nested = FindItemGumpControl(child, serial);
                if (nested != null) return nested;
            }
            return null;
        }

        private static Button FindButtonControl(Control parent, int buttonId)
        {
            foreach (Control child in parent.Children)
            {
                if (child == null || child.IsDisposed) continue;
                if (child is Button button && button.ButtonID == buttonId) return button;
                var nested = FindButtonControl(child, buttonId);
                if (nested != null) return nested;
            }
            return null;
        }

        private static Control FindDescendantControl(Control parent, Func<Control, bool> predicate)
        {
            if (parent?.Children == null) return null;
            foreach (Control child in parent.Children)
            {
                if (child == null || child.IsDisposed) continue;
                if (predicate(child)) return child;
                var nested = FindDescendantControl(child, predicate);
                if (nested != null) return nested;
            }
            return null;
        }

        private static Point CenterOfControl(Control control)
        {
            return new Point(
                control.ScreenCoordinateX + control.Offset.X + Math.Max(1, control.Width) / 2,
                control.ScreenCoordinateY + control.Offset.Y + Math.Max(1, control.Height) / 2);
        }

        private static Point ResolveScriptTarget(GameController game, ScriptTarget target)
        {
            if (target == null) throw new InvalidOperationException("Missing script target");
            var world = game.UO.World;
            if (target.Kind == "offset")
            {
                Point basePoint = ResolveScriptTarget(game, target.Of);
                return new Point(basePoint.X + target.Dx, basePoint.Y + target.Dy);
            }
            Point point;
            switch (target.Kind)
            {
                case "point":
                    point = new Point(target.X, target.Y);
                    break;
                case "tile":
                {
                    var player = world.Player ?? throw new InvalidOperationException("Missing player for tile target");
                    int dx = target.X - player.X;
                    int dy = target.Y - player.Y;
                    int dz = target.Z - player.Z;
                    point = new Point(
                        player.RealScreenPosition.X + (dx - dy) * 22 + 22,
                        player.RealScreenPosition.Y + (dx + dy) * 22 - dz * 4 + 22);
                    break;
                }
                case "named_point":
                {
                    if (string.IsNullOrEmpty(target.Role) ||
                        !scriptPoints.TryGetValue(target.Role, out var named))
                        throw new InvalidOperationException($"Script point '{target.Role}' is not mapped in setup metadata");
                    var player = world.Player ?? throw new InvalidOperationException("Missing player for named point target");
                    int dx = named.X - player.X;
                    int dy = named.Y - player.Y;
                    int dz = named.Z - player.Z;
                    point = new Point(
                        player.RealScreenPosition.X + (dx - dy) * 22 + 22,
                        player.RealScreenPosition.Y + (dx + dy) * 22 - dz * 4 + 22);
                    break;
                }
                case "entity":
                case "mobile":
                case "role":
                case "item":
                case "script_entity":
                {
                    uint serial;
                    if (target.Kind == "script_entity")
                    {
                        if (string.IsNullOrEmpty(target.Role) ||
                            !scriptEntities.TryGetValue(target.Role, out serial) || serial == 0)
                            throw new InvalidOperationException($"Script entity '{target.Role}' is not mapped in setup metadata");
                    }
                    else
                    {
                        serial = SerialForRole(target.Role);
                    }
                    var mobile = world.Mobiles.Get(serial);
                    if (mobile != null)
                    {
                        Point pos = mobile.RealScreenPosition;
                        pos.Y -= 3;
                        pos.X += (int)mobile.Offset.X + 22;
                        pos.Y += (int)(mobile.Offset.Y - mobile.Offset.Z) + 22;
                        Rectangle r = mobile.FrameInfo;
                        r.X = pos.X - r.X;
                        r.Y = pos.Y - r.Y;
                        if (r.Width <= 0 || r.Height <= 0)
                            point = new Point(pos.X, pos.Y);
                        else
                            point = new Point(r.X + r.Width / 2, r.Y + r.Height / 2);
                        break;
                    }
                    var item = world.Items.Get(serial);
                    if (item != null)
                    {
                        foreach (Gump g in UIManager.Gumps)
                        {
                            if (g == null || g.IsDisposed) continue;
                            var control = FindItemGumpControl(g, serial);
                            if (control != null)
                            {
                                point = CenterOfControl(control);
                                point = new Point(point.X + target.Dx, point.Y + target.Dy);
                                goto resolved;
                            }
                        }
                        point = new Point(
                            item.RealScreenPosition.X + (int)item.Offset.X + 11,
                            item.RealScreenPosition.Y + (int)(item.Offset.Y - item.Offset.Z) + 11);
                        break;
                    }
                    throw new InvalidOperationException($"Script target role '{target.Role}' entity {serial:X8} is not in the world");
                }
                case "health_bar":
                {
                    uint serial = SerialForRole(target.Role);
                    foreach (Gump g in UIManager.Gumps)
                    {
                        if (g is BaseHealthBarGump bar && !bar.IsDisposed && bar.LocalSerial == serial)
                        {
                            point = new Point(
                                bar.X + Math.Max(1, bar.Width) / 2 + target.Dx,
                                bar.Y + Math.Max(1, bar.Height) / 2 + target.Dy);
                            goto resolved;
                        }
                    }
                    throw new InvalidOperationException($"Script health bar for role '{target.Role}' was not found");
                }
                case "container_item":
                {
                    uint containerSerial = SerialForRole(target.Container);
                    uint itemSerial = SerialForRole(target.Item);
                    Control found = null;
                    foreach (Gump g in UIManager.Gumps)
                    {
                        if (g == null || g.IsDisposed || g is not ContainerGump container) continue;
                        if (container.LocalSerial != containerSerial) continue;
                        found = FindItemGumpControl(container, itemSerial);
                        if (found != null) break;
                    }
                    if (found == null)
                        throw new InvalidOperationException(
                            $"Script item role '{target.Item}' was not visible in container '{target.Container}'");
                    int baseX = found.ScreenCoordinateX;
                    int baseY = found.ScreenCoordinateY;
                    int localX = Math.Max(0, found.Width / 2);
                    int localY = Math.Max(0, found.Height / 2);
                    if (!found.Contains(localX, localY))
                    {
                        int bestX = localX, bestY = localY;
                        long bestDistance = long.MaxValue;
                        for (int sy = 0; sy < Math.Max(1, found.Height); sy++)
                        {
                            for (int sx = 0; sx < Math.Max(1, found.Width); sx++)
                            {
                                if (!found.Contains(sx, sy)) continue;
                                long dx = sx - localX;
                                long dy = sy - localY;
                                long distance = dx * dx + dy * dy;
                                if (distance < bestDistance)
                                {
                                    bestDistance = distance;
                                    bestX = sx;
                                    bestY = sy;
                                }
                            }
                        }
                        localX = bestX;
                        localY = bestY;
                    }
                    point = new Point(
                        baseX + localX + target.Dx,
                        baseY + localY + target.Dy);
                    goto resolved;
                }
                case "gump":
                {
                    uint? serial = string.IsNullOrEmpty(target.Role) ? null : SerialForRole(target.Role);
                    Gump foundGump = null;
                    foreach (Gump g in UIManager.Gumps)
                    {
                        if (g == null || g.IsDisposed || !g.IsVisible) continue;
                        if (g is TopBarGump) continue;
                        if (!string.IsNullOrEmpty(target.GumpType) &&
                            !string.Equals(g.GumpType.ToString(), target.GumpType, StringComparison.OrdinalIgnoreCase))
                            continue;
                        if (serial.HasValue && g.LocalSerial != serial.Value) continue;
                        foundGump = g;
                        break;
                    }
                    if (foundGump == null)
                        throw new InvalidOperationException($"Script gump '{target.GumpType}' was not found");
                    point = new Point(
                        foundGump.X + Math.Max(1, foundGump.Width) / 2 + target.Dx,
                        foundGump.Y + Math.Max(1, foundGump.Height) / 2 + target.Dy);
                    goto resolved;
                }
                case "gump_button":
                {
                    if (target.ButtonId == int.MinValue)
                        throw new InvalidOperationException("Script gump_button target needs button_id");
                    uint? serial = string.IsNullOrEmpty(target.Role) ? null : SerialForRole(target.Role);
                    Gump foundGump = null;
                    foreach (Gump g in UIManager.Gumps)
                    {
                        if (g == null || g.IsDisposed || !g.IsVisible) continue;
                        if (g is TopBarGump) continue;
                        if (!string.IsNullOrEmpty(target.GumpType) &&
                            !string.Equals(g.GumpType.ToString(), target.GumpType, StringComparison.OrdinalIgnoreCase))
                            continue;
                        if (serial.HasValue && g.LocalSerial != serial.Value) continue;
                        foundGump = g;
                        break;
                    }
                    if (foundGump == null)
                        throw new InvalidOperationException($"Script gump '{target.GumpType}' was not found");
                    var button = FindButtonControl(foundGump, target.ButtonId);
                    if (button == null)
                        throw new InvalidOperationException(
                            $"Script gump '{target.GumpType}' has no button {target.ButtonId}");
                    point = CenterOfControl(button);
                    point = new Point(point.X + target.Dx, point.Y + target.Dy);
                    goto resolved;
                }
                case "gump_control":
                {
                    uint? serial = string.IsNullOrEmpty(target.Role) ? null : SerialForRole(target.Role);
                    Gump foundGump = null;
                    Gump firstMatching = null;
                    foreach (Gump g in UIManager.Gumps)
                    {
                        if (g == null || g.IsDisposed || !g.IsVisible) continue;
                        if (g is TopBarGump) continue;
                        if (!string.IsNullOrEmpty(target.GumpType) &&
                            !string.Equals(g.GumpType.ToString(), target.GumpType, StringComparison.OrdinalIgnoreCase))
                            continue;
                        if (serial.HasValue && g.LocalSerial != serial.Value) continue;
                        firstMatching ??= g;
                        if (g is ShopGump)
                        {
                            foundGump = g;
                            break;
                        }
                    }
                    foundGump ??= firstMatching;
                    if (foundGump == null)
                        throw new InvalidOperationException(
                            $"Script gump '{target.GumpType}' was not found for control '{target.Control}'");
                    string control = (target.Control ?? "").Trim().ToLowerInvariant();
                    Control found = null;
                    switch (control)
                    {
                        case "shop_item":
                        {
                            uint itemSerial = SerialForRole(target.Item);
                            found = FindDescendantControl(foundGump, c =>
                                c.GetType().Name == "ShopItem" && c.LocalSerial == itemSerial);
                            if (found == null)
                                throw new InvalidOperationException(
                                    $"Script shop item role '{target.Item}' was not found in gump");
                            break;
                        }
                        case "accept":
                        case "clear":
                        {
                            string label = control == "accept" ? "Accept" : "Clear";
                            found = FindDescendantControl(foundGump, c =>
                                c is HitBox && c.Tooltip is string tip &&
                                string.Equals(tip.Trim(), label, StringComparison.OrdinalIgnoreCase));
                            if (found == null)
                                found = FindDescendantControl(foundGump, c =>
                                    c is HitBox && c.Tooltip is string tip &&
                                    tip.IndexOf(label, StringComparison.OrdinalIgnoreCase) >= 0);
                            if (found == null)
                                throw new InvalidOperationException($"Script gump has no '{label}' control");
                            break;
                        }
                        case "plus":
                        case "minus":
                        {
                            uint itemSerial = SerialForRole(target.Item);
                            Control row = FindDescendantControl(foundGump, c =>
                                c.GetType().Name == "TransactionItem" && c.LocalSerial == itemSerial);
                            if (row == null)
                                throw new InvalidOperationException(
                                    $"Script transaction item role '{target.Item}' was not found in gump");
                            int buttonId = control == "plus" ? 0 : 1;
                            found = FindButtonControl(row, buttonId);
                            if (found == null)
                                throw new InvalidOperationException(
                                    $"Script transaction item role '{target.Item}' has no {control} button");
                            break;
                        }
                        default:
                            throw new InvalidOperationException(
                                $"Unknown gump_control control '{target.Control}'");
                    }
                    point = CenterOfControl(found);
                    point = new Point(point.X + target.Dx, point.Y + target.Dy);
                    goto resolved;
                }
                case "topbar_button":
                {
                    var top = UIManager.GetGump<TopBarGump>();
                    if (top == null) throw new InvalidOperationException("Top bar gump is not open for script target");
                    int buttonId = (target.Button ?? "").ToLowerInvariant() switch
                    {
                        "map" => 0,
                        "paperdoll" => 1,
                        "inventory" or "backpack" => 2,
                        "journal" => 3,
                        "chat" => 4,
                        "help" => 5,
                        "worldmap" => 6,
                        "info" => 7,
                        "debug" => 8,
                        "netstats" => 9,
                        "uostore" => 10,
                        "globalchat" => 11,
                        _ => throw new InvalidOperationException($"Unknown topbar button '{target.Button}'")
                    };
                    foreach (Control child in top.Children)
                    {
                        if (child is Button button && !button.IsDisposed && button.ButtonID == buttonId)
                        {
                            point = CenterOfControl(button);
                            point = new Point(point.X + target.Dx, point.Y + target.Dy);
                            goto resolved;
                        }
                    }
                    throw new InvalidOperationException($"Topbar button '{target.Button}' was not found");
                }
                default:
                    throw new InvalidOperationException($"Unknown script target kind '{target.Kind}'");
            }
            point = new Point(point.X + target.Dx, point.Y + target.Dy);
        resolved:
            int width = game.GraphicsDevice?.PresentationParameters.BackBufferWidth ?? 640;
            int height = game.GraphicsDevice?.PresentationParameters.BackBufferHeight ?? 480;
            if (width <= 0) width = 640;
            if (height <= 0) height = 480;
            point.X = Math.Clamp(point.X, 0, width - 1);
            point.Y = Math.Clamp(point.Y, 0, height - 1);
            return point;
        }

        private static ScriptTarget OffsetTarget(ScriptTarget of, int dx, int dy)
        {
            return new ScriptTarget { Kind = "offset", Of = of, Dx = dx, Dy = dy };
        }

        private static ScriptStep ScriptAction(string op, long dueMs, ScriptTarget target = null, string button = null, uint key = 0, string name = null, bool atomic = false)
        {
            return new ScriptStep
            {
                Op = op,
                DueMs = dueMs,
                Target = target,
                HasTarget = target != null,
                Button = button ?? "left",
                Key = key,
                Name = name,
                Atomic = atomic,
                AtMs = (int)Math.Max(0, dueMs)
            };
        }

        private static void ExpandScriptEvent(ScriptStep evt, long now)
        {
            switch (evt.Op)
            {
                case "click":
                    pendingScriptSteps.Enqueue(ScriptAction("pointer_move", now, evt.Target, evt.Button));
                    pendingScriptSteps.Enqueue(ScriptAction("pointer_down", now + 70, evt.Target, evt.Button, atomic: true));
                    pendingScriptSteps.Enqueue(ScriptAction("pointer_up", now + 130, evt.Target, evt.Button, atomic: true));
                    break;
                case "double_click":
                    pendingScriptSteps.Enqueue(ScriptAction("pointer_move", now, evt.Target, evt.Button));
                    pendingScriptSteps.Enqueue(ScriptAction("pointer_down", now + 70, evt.Target, evt.Button, atomic: true));
                    pendingScriptSteps.Enqueue(ScriptAction("pointer_up", now + 110, evt.Target, evt.Button, atomic: true));
                    pendingScriptSteps.Enqueue(ScriptAction("pointer_down", now + 150, evt.Target, evt.Button, atomic: true));
                    pendingScriptSteps.Enqueue(ScriptAction("pointer_up", now + 190, evt.Target, evt.Button, atomic: true));
                    break;
                case "drag":
                {
                    var to = evt.HasTo ? evt.To : OffsetTarget(evt.From, 40, 20);
                    var mid = OffsetTarget(evt.From, 25, 10);
                    pendingScriptSteps.Enqueue(ScriptAction("pointer_move", now, evt.From, evt.Button));
                    pendingScriptSteps.Enqueue(ScriptAction("pointer_down", now + 70, evt.From, evt.Button));
                    pendingScriptSteps.Enqueue(ScriptAction("pointer_move", now + 150, mid, evt.Button));
                    pendingScriptSteps.Enqueue(ScriptAction("pointer_move", now + 290, to, evt.Button));
                    pendingScriptSteps.Enqueue(ScriptAction("pointer_up", now + 440, to, evt.Button));
                    break;
                }
                case "key":
                    pendingScriptSteps.Enqueue(ScriptAction("keydown", now, null, null, evt.Key));
                    pendingScriptSteps.Enqueue(ScriptAction("keyup", now + 60, null, null, evt.Key));
                    break;
                default:
                    pendingScriptSteps.Enqueue(ScriptAction(evt.Op, now, evt.Target, evt.Button, evt.Key, evt.Name));
                    break;
            }
        }

        private static void DispatchScriptInput(
            GameController game, string op, int x, int y, string button, uint key)
        {
            // Scripted input is delivered after the current draw; record it in a
            // zero-duration trailing interval so replay applies the same event at
            // the same point in the checkpoint without shifting elapsed time.
            steps.Add(0);
            scriptInputOpen = true;
            try
            {
                game.DiffScriptEvent(op, x, y, button, key);
            }
            finally
            {
                scriptInputOpen = false;
            }
        }

        private static List<string> ProcessScript(GameController game)
        {
            var markers = new List<string>();
            if (!scriptEnabled || !entered || finished) return markers;
            long now = Time.Ticks - started;
            if (pendingScriptSteps.Count == 0)
            {
                if (scriptIndex >= scriptEvents.Count) return markers;
                var evt = scriptEvents[scriptIndex];
                if (evt.AtMs > now) return markers;
                scriptIndex++;
                scriptExpansions++;
                ExpandScriptEvent(evt, now);
                return markers;
            }
            var step = pendingScriptSteps.Peek();
            if (step.DueMs > now) return markers;
            if (step.Atomic)
            {
                while (pendingScriptSteps.Count > 0 &&
                       pendingScriptSteps.Peek().Atomic &&
                       pendingScriptSteps.Peek().DueMs <= now)
                {
                    ExecuteScriptStep(game, pendingScriptSteps.Dequeue(), markers);
                }
                return markers;
            }
            ExecuteScriptStep(game, pendingScriptSteps.Dequeue(), markers);
            return markers;
        }

        private static void ExecuteScriptStep(GameController game, ScriptStep step, List<string> markers)
        {
            switch (step.Op)
            {
                case "trigger":
                    if (!string.IsNullOrEmpty(step.Name)) markers.Add(step.Name);
                    break;
                case "pointer_move":
                {
                    Point p = ResolveScriptTarget(game, step.Target);
                    DispatchScriptInput(game, "pointer_move", p.X, p.Y, "left", 0);
                    break;
                }
                case "pointer_down":
                case "pointer_up":
                {
                    Point p = step.Target != null ? ResolveScriptTarget(game, step.Target) : Mouse.Position;
                    DispatchScriptInput(game, step.Op, p.X, p.Y, step.Button ?? "left", 0);
                    break;
                }
                case "scroll":
                {
                    Point p = step.Target != null ? ResolveScriptTarget(game, step.Target) : Mouse.Position;
                    DispatchScriptInput(game, "scroll", p.X, p.Y, step.Button ?? "up", 0);
                    break;
                }
                case "keydown":
                case "keyup":
                    DispatchScriptInput(game, step.Op, 0, 0, null, step.Key);
                    break;
            }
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
            var world = game.UO.World;
            RefreshRoles();
            identities["player"] = world.Player.Serial;

            if (!active)
            {
                bool emitIdle = end || events.Count > 0 || actions.Count > 0 || Time.Ticks - previous >= 250;
                if (!emitIdle && !buttonChanged) return;
                var idleState = State(game);
                bool image = end || (active && buttonChanged);
                buttonChanged = false;
                if (image) Screenshot(game, index);
                if (steps.Count == 0) steps.Add(0);
                var idleRow = MakeRow(index, image, Time.Ticks - previous, new List<uint>(steps),
                    new List<object>(events), new List<object>(actions), idleState, active,
                    new List<string>(), new List<Dictionary<string, object>>(), null, null);
                writer.WriteLine(JsonSerializer.Serialize(idleRow));
                steps.Clear(); events.Clear(); actions.Clear();
                previous = Time.Ticks;
                index++;
                if (end) { finished = true; game.Exit(); }
                return;
            }

            var scriptMarkers = ProcessScript(game);
            var state = State(game);
            Color[] currentPixels = null;
            int curW = 0, curH = 0;
            void EnsurePixels()
            {
                if (currentPixels == null) currentPixels = ReadPixels(game, out curW, out curH);
            }
            var manual = ConsumeManualTriggers();
            if (scriptMarkers.Count > 0) manual.AddRange(scriptMarkers);
            var triggers = DetectTriggers(hasLastState ? lastState : null, state, manual);
            if (triggers.Count > 0)
            {
                EnsurePixels();
                if (pendingAfter != null)
                {
                    // Complete the previous trigger's after phase before starting a new group.
                    var previousAfter = pendingAfter;
                    pendingAfter = null;
                    var previousState = lastEmittedState ?? state;
                    var previousPixels = lastEmittedPixels ?? currentPixels;
                    int previousW = lastEmittedPixels != null ? lastEmittedWidth : curW;
                    int previousH = lastEmittedPixels != null ? lastEmittedHeight : curH;
                    SavePixels(game, previousPixels, previousW, previousH, index);
                    writer.WriteLine(JsonSerializer.Serialize(MakeRow(
                        index, true, 0, new List<uint> { 0 },
                        new List<object>(), new List<object>(), previousState, true,
                        new List<string>(), new List<Dictionary<string, object>>(),
                        MakeVisual(previousState, previousAfter.GroupId, previousAfter.Names,
                            previousAfter.Evidence, "after", previousAfter.Crop),
                        null)));
                    RememberEmitted(previousState, previousPixels, previousW, previousH);
                    index++;
                }
                var names = triggers.Select(t => (string)t["trigger"]).ToList();
                int duringIndex = index + 1;
                string groupId = $"trigger-{duringIndex}-{names[0]}";
                var crop = CropBoundsOf(state);
                var beforeState = lastEmittedState ?? state;
                // Synthetic zero-delta "before" frame matching the previous emitted checkpoint.
                var beforePixels = lastEmittedPixels ?? currentPixels;
                int beforeW = lastEmittedPixels != null ? lastEmittedWidth : curW;
                int beforeH = lastEmittedPixels != null ? lastEmittedHeight : curH;
                SavePixels(game, beforePixels, beforeW, beforeH, index);
                writer.WriteLine(JsonSerializer.Serialize(MakeRow(
                    index, true, 0, new List<uint> { 0 },
                    new List<object>(), new List<object>(), beforeState, true,
                    new List<string>(), new List<Dictionary<string, object>>(),
                    MakeVisual(beforeState, groupId, names, triggers, "before", crop),
                    null)));
                RememberEmitted(beforeState, beforePixels, beforeW, beforeH);
                index++;
                var rowSteps = new List<uint>(steps);
                if (rowSteps.Count == 0) rowSteps.Add(0);
                long delta = Time.Ticks - previous;
                var duringVisual = MakeVisual(state, groupId, names, triggers, "during", crop);
                var duringRow = MakeRow(index, true, delta, rowSteps,
                    new List<object>(events), new List<object>(actions), state, true,
                    names, triggers, duringVisual, manual);
                SavePixels(game, currentPixels, curW, curH, index);
                writer.WriteLine(JsonSerializer.Serialize(duringRow));
                RememberEmitted(state, currentPixels, curW, curH);
                steps.Clear(); events.Clear(); actions.Clear();
                previous = Time.Ticks;
                pendingAfter = new PendingAfter
                {
                    GroupId = groupId,
                    Names = names,
                    Evidence = triggers,
                    Crop = crop
                };
                index++;
                if (end)
                {
                    // Complete the before/during/after group even when stopping now.
                    var afterVisual = MakeVisual(state, groupId, names, triggers, "after", crop);
                    writer.WriteLine(JsonSerializer.Serialize(MakeRow(
                        index, true, 0, new List<uint> { 0 },
                        new List<object>(), new List<object>(), state, true,
                        new List<string>(), new List<Dictionary<string, object>>(), afterVisual, null)));
                    SavePixels(game, currentPixels, curW, curH, index);
                    RememberEmitted(state, currentPixels, curW, curH);
                    index++;
                    pendingAfter = null;
                    finished = true;
                    game.Exit();
                }
                lastState = state;
                hasLastState = true;
                return;
            }

            if (pendingAfter != null)
            {
                EnsurePixels();
                var after = pendingAfter;
                pendingAfter = null;
                var rowSteps = new List<uint>(steps);
                if (rowSteps.Count == 0) rowSteps.Add(0);
                long delta = Time.Ticks - previous;
                var afterVisual = MakeVisual(state, after.GroupId, after.Names, after.Evidence, "after", after.Crop);
                writer.WriteLine(JsonSerializer.Serialize(MakeRow(
                    index, true, delta, rowSteps,
                    new List<object>(events), new List<object>(actions), state, true,
                    new List<string>(), new List<Dictionary<string, object>>(), afterVisual, null)));
                SavePixels(game, currentPixels, curW, curH, index);
                RememberEmitted(state, currentPixels, curW, curH);
                steps.Clear(); events.Clear(); actions.Clear();
                previous = Time.Ticks;
                index++;
                lastState = state;
                hasLastState = true;
                if (end)
                {
                    // Ensure trailing end checkpoint still has an image when needed.
                    if (!buttonChanged) { }
                    finished = true;
                    game.Exit();
                }
                return;
            }

            bool emit = end || events.Count > 0 || actions.Count > 0 || Time.Ticks - previous >= 250;
            if (emit)
            {
                EnsurePixels();
                bool image = end || buttonChanged;
                buttonChanged = false;
                if (image) SavePixels(game, currentPixels, curW, curH, index);
                var rowSteps = new List<uint>(steps);
                if (rowSteps.Count == 0) rowSteps.Add(0);
                writer.WriteLine(JsonSerializer.Serialize(MakeRow(
                    index, image, Time.Ticks - previous, rowSteps,
                    new List<object>(events), new List<object>(actions), state, true,
                    new List<string>(), new List<Dictionary<string, object>>(), null, null)));
                steps.Clear(); events.Clear(); actions.Clear();
                previous = Time.Ticks;
                index++;
                if (end) { finished = true; game.Exit(); }
            }
            if (!emit)
            {
                // Keep lastEmitted* untouched; the next trigger checkpoint's
                // "before" frame matches the previous emitted state.
            }
            else
            {
                RememberEmitted(state, currentPixels, curW, curH);
            }
            lastState = state;
            hasLastState = true;
        }

        private static void EquipDemoItem(
            World world, PlayerMobile player, uint serial, ushort graphic, Layer layer, ushort hue, ushort amount)
        {
            Item item = world.GetOrCreateItem(serial);
            // GetOrCreateItem replaces destroyed entries, so the item is live.
            world.RemoveItemFromContainer(item);
            item.Graphic = graphic;
            item.Layer = layer;
            item.Hue = hue;
            item.Amount = amount;
            item.Container = player.Serial;
            item.X = 0;
            item.Y = 0;
            item.Z = 0;
            player.PushToBack(item);
        }

        private static void ApplyDemoPlayer(GameController game)
        {
            var world = game.UO.World ?? throw new InvalidOperationException("Missing world for demo_player");
            var player = world.Player ?? throw new InvalidOperationException("Missing player for demo_player");

            player.Name = "Playground Hero";
            player.Graphic = 0x0190;
            player.Hits = 85;
            player.HitsMax = 100;
            player.HitsPercentage = 85;
            player.Strength = 85;
            player.Dexterity = 70;
            player.Intelligence = 60;
            player.Stamina = 70;
            player.StaminaMax = 100;
            player.Mana = 55;
            player.ManaMax = 100;
            player.Gold = 1234;
            player.PhysicalResistance = 12;
            player.Weight = 42;
            player.WeightMax = 400;
            player.StatsCap = 225;
            player.Luck = 64;
            player.DamageMin = 5;
            player.DamageMax = 9;
            player.TithingPoints = 420;
            player.NotorietyFlag = NotorietyFlag.Innocent;
            player.IsFemale = false;
            player.StrLock = Lock.Up;
            player.DexLock = Lock.Up;
            player.IntLock = Lock.Up;
            player.Followers = 0;
            player.FollowersMax = 0;
            player.PrimaryAbility = Ability.ArmorIgnore;
            player.SecondaryAbility = Ability.DoubleStrike;

            // Match Blood's Playground demo defaults for fields it does not set.
            player.ColdResistance = 0;
            player.DamageIncrease = 0;
            player.DeathScreenTimer = 0;
            player.DefenseChanceIncrease = 0;
            player.DexterityIncrease = 0;
            player.EnergyResistance = 0;
            player.EnhancePotions = 0;
            player.FasterCasting = 0;
            player.FasterCastRecovery = 0;
            player.FireResistance = 0;
            player.HitChanceIncrease = 0;
            player.HitPointsIncrease = 0;
            player.HitPointsRegeneration = 0;
            player.IntelligenceIncrease = 0;
            player.LowerManaCost = 0;
            player.LowerReagentCost = 0;
            player.ManaIncrease = 0;
            player.ManaRegeneration = 0;
            player.MaxColdResistence = 0;
            player.MaxDefenseChanceIncrease = 0;
            player.MaxEnergyResistence = 0;
            player.MaxFireResistence = 0;
            player.MaxHitPointsIncrease = 0;
            player.MaxManaIncrease = 0;
            player.MaxPhysicResistence = 0;
            player.MaxPoisonResistence = 0;
            player.MaxStaminaIncrease = 0;
            player.PoisonResistance = 0;
            player.ReflectPhysicalDamage = 0;
            player.SpellDamageIncrease = 0;
            player.StaminaIncrease = 0;
            player.StaminaRegeneration = 0;
            player.StrengthIncrease = 0;
            player.SwingSpeedIncrease = 0;

            EquipDemoItem(world, player, 0x40000001u, 0x0E75, Layer.Backpack, 0, 1);
            EquipDemoItem(world, player, 0x40000004u, 0x140A, Layer.Helmet, 0, 1);
            EquipDemoItem(world, player, 0x40000005u, 0x0F5E, Layer.OneHanded, 0x0481, 1);
            EquipDemoItem(world, player, 0x40000006u, 0x1F03, Layer.Robe, 0, 1);

            UIManager.GetGump<PaperDollGump>(player.Serial)?.RequestUpdateContents();
        }

        private static void HideWorldHud(GameController game)
        {
            // BloodUO's offline gump playground disables the Classic topbar and
            // does not create WorldViewportGump/SystemChatControl. Normalize the
            // reference UI layer the same way for native-gump parity captures.
            if (ProfileManager.CurrentProfile != null)
                ProfileManager.CurrentProfile.TopbarGumpIsDisabled = true;
            var topbar = UIManager.GetGump<TopBarGump>();
            if (topbar != null) topbar.IsVisible = false;
            if (UIManager.SystemChat != null) UIManager.SystemChat.IsVisible = false;
        }

        private static void ApplyReplayCommand(GameController game, string command, JsonElement row)
        {
            command = (command ?? "").Trim();
            if (command.Length == 0)
                throw new InvalidOperationException("Missing replay command");
            if (string.Equals(command, "hide_world_hud", StringComparison.OrdinalIgnoreCase))
            {
                HideWorldHud(game);
                return;
            }
            if (string.Equals(command, "demo_player", StringComparison.OrdinalIgnoreCase))
            {
                ApplyDemoPlayer(game);
                return;
            }
            if (!string.Equals(command, "open_gump", StringComparison.OrdinalIgnoreCase))
                throw new InvalidOperationException($"Unknown replay command '{command}'");

            string name = (JsonString(row, "name") ?? "").Trim();
            if (name.Length == 0)
                throw new InvalidOperationException("Missing open_gump name");
            int x = JsonInt(row, "x", 120);
            int y = JsonInt(row, "y", 100);
            int page = JsonInt(row, "page", 0);
            var world = game.UO.World ?? throw new InvalidOperationException("Missing world for open_gump");
            void RequirePlayer()
            {
                if (world.Player == null)
                    throw new InvalidOperationException($"Missing player for open_gump '{name}'");
            }

            switch (name.ToLowerInvariant())
            {
                case "standardskillsgump":
                {
                    RequirePlayer();
                    var gump = new StandardSkillsGump(world) { X = x, Y = y };
                    UIManager.Add(gump);
                    break;
                }
                case "skillgumpadvanced":
                {
                    RequirePlayer();
                    var gump = new SkillGumpAdvanced(world) { X = x, Y = y };
                    UIManager.Add(gump);
                    break;
                }
                case "statusgump":
                {
                    RequirePlayer();
                    var gump = StatusGumpBase.AddStatusGump(world, x, y);
                    UIManager.Add(gump);
                    break;
                }
                case "optionsgump":
                {
                    var gump = new OptionsGump(world) { X = x, Y = y };
                    UIManager.Add(gump);
                    gump.ChangePage(page);
                    break;
                }
                case "tipnoticegump":
                {
                    RequirePlayer();
                    UIManager.Add(new TipNoticeGump(world, 0x1234, 0, "Welcome to the gump playground!") { X = x, Y = y });
                    break;
                }
                case "paperdollgump":
                {
                    RequirePlayer();
                    var gump = new PaperDollGump(world, world.Player.Serial, true) { X = x, Y = y };
                    UIManager.Add(gump);
                    break;
                }
                default:
                    throw new InvalidOperationException($"Unknown open_gump name '{name}'");
            }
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
            var outputRows = new List<Dictionary<string, object>>();
            Dictionary<string, object> previousState = null;
            bool capturedLogin = false;
            foreach (var line in File.ReadLines(source))
            {
                using var doc = JsonDocument.Parse(line);
                var row = doc.RootElement;
                var clock = row.GetProperty("steps");
                int sourceDelta = row.TryGetProperty("delta", out var srcDeltaValue) && srcDeltaValue.ValueKind == JsonValueKind.Number
                    ? srcDeltaValue.GetInt32() : -1;
                int sourceEvents = row.GetProperty("events").GetArrayLength();
                // Synthetic before/after trigger rows have a single zero step and
                // no events; live capture reuses the previous frame without an
                // Update, so replay must not advance the simulation there either.
                bool syntheticZero = sourceEvents == 0 && clock.GetArrayLength() == 1 &&
                    clock[0].GetUInt32() == 0 && sourceDelta == 0;
                // FNA can run multiple updates before a draw. In particular, applying
                // world entry at the last update shifts every timer started by login.
                var stream = row.GetProperty("events").EnumerateArray();
                bool pending = stream.MoveNext();
                for (int i = 0; i < clock.GetArrayLength() && !syntheticZero; i++)
                {
                    bool inputApplied = false;
                    while (pending && stream.Current.GetProperty("step").GetInt32() == i)
                    {
                        var e = stream.Current;
                        if (e.TryGetProperty("command", out var command))
                        {
                            ApplyReplayCommand(game, JsonString(e, "command"), e);
                        }
                        else if (e.TryGetProperty("packet", out var packet))
                            PacketHandlers.Handler.Append(Convert.FromHexString(packet.GetString()), false);
                        else
                        {
                            // Live captures draw every frame, so selection/camera
                            // state is fresh before each input. Refresh it before
                            // applying the recorded event as well.
                            game.DiffAdvance(0, true);
                            game.ReplayControl(e);
                            inputApplied = true;
                        }
                        pending = stream.MoveNext();
                    }
                    uint stepMs = clock[i].GetUInt32();
                    // Scripted live input executes after the draw in a trailing
                    // zero-duration interval; do not run another Update before
                    // capturing that checkpoint's state (the next row processes
                    // the Update reactions, matching live frame order).
                    if (!(inputApplied && stepMs == 0))
                        game.DiffAdvance(stepMs, i == clock.GetArrayLength() - 1);
                }
                if (pending) throw new InvalidDataException("Unconsumed frame input");
                bool image = row.GetProperty("image").GetBoolean();
                if (world.Player == null)
                {
                    // Login-screen replay has no world player; capture the
                    // screen/UI layers without building a world state row.
                    if (image)
                    {
                        Screenshot(game, index);
                        capturedLogin = true;
                    }
                    var loginSteps = row.GetProperty("steps").EnumerateArray().Select(v => v.GetUInt32()).ToList();
                    var loginState = new Dictionary<string, object>
                    {
                        ["gumps"] = ObserveGumps(out _)
                    };
                    var loginRow = MakeRow(
                        index, image, 0, loginSteps,
                        new List<object>(), new List<object>(actions), loginState, false,
                        new List<string>(), new List<Dictionary<string, object>>(), null, null);
                    if (row.TryGetProperty("delta", out var loginDelta) && loginDelta.ValueKind == JsonValueKind.Number)
                        loginRow["delta"] = loginDelta.GetInt64();
                    outputRows.Add(loginRow);
                    previousState = null;
                    actions.Clear();
                    NetClient.DiffCapturedSends.Clear();
                    index++;
                    continue;
                }
                identities["player"] = world.Player.Serial;
                if (image) Screenshot(game, index);
                var state = State(game);
                var manual = new List<string>();
                if (row.TryGetProperty("manual_triggers", out var mt) && mt.ValueKind == JsonValueKind.Array)
                {
                    foreach (var item in mt.EnumerateArray())
                        if (item.GetString() is string name) manual.Add(name);
                }
                var triggers = DetectTriggers(previousState, state, manual);
                var names = triggers.Select(t => (string)t["trigger"]).ToList();
                var outRow = MakeRow(
                    index, image, 0, new List<uint> { 0 },
                    new List<object>(), new List<object>(actions), state,
                    game.Scene is GameScene, names, triggers, null,
                    manual.Count > 0 ? manual : null);
                if (row.TryGetProperty("delta", out var srcDelta) && srcDelta.ValueKind == JsonValueKind.Number)
                    outRow["delta"] = srcDelta.GetInt64();
                outRow["steps"] = clock.EnumerateArray().Select(v => v.GetUInt32()).ToList();
                outputRows.Add(outRow);
                previousState = state;
                actions.Clear();
                NetClient.DiffCapturedSends.Clear();
                index++;
            }
            AnnotateVisualRows(outputRows);
            foreach (var row in outputRows)
            {
                writer.WriteLine(JsonSerializer.Serialize(row));
            }
            finished = index > 0 && (game.Scene is GameScene || capturedLogin);
        }

        private static bool LocalRun(GameController game)
        {
            Local = true;
            Offline = _args.Contains("--local-replay");
            saveUiLayer = _args.Contains("--local-ui-layer");
            folder = ArgValue("--output");
            rolesPath = ArgValue("--local-roles");
            identities.Clear();
            rolesLoaded = false;
            scriptEnabled = false;
            scriptPath = ArgValue("--local-script");
            if (!Offline && !string.IsNullOrEmpty(scriptPath))
            {
                LoadScript(scriptPath);
                // Scripted live capture keeps the injected pointer position after
                // world entry; login traffic must still reach the server normally.
            }
            LoadRoles(rolesPath);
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
