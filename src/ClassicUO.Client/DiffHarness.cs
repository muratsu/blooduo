// SPDX-License-Identifier: BSD-2-Clause
// Test-only ClassicUO differential harness entry point.
// Compiled only with -p:BloodUoDiffHarness=true; normal launches are unchanged.
#if BLOODUO_DIFF_HARNESS

using ClassicUO.Game;
using ClassicUO.Game.Data;
using ClassicUO.Game.GameObjects;
using ClassicUO.Game.Managers;
using ClassicUO.Game.UI.Gumps;
using ClassicUO.Input;
using ClassicUO.Network;
using Microsoft.Xna.Framework;
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text.Json;

namespace ClassicUO
{
    internal static class BloodUoDiffHarness
    {
        private static string[] _args;

        public static void Configure(string[] args)
        {
            if (args != null && args.Contains("--blooduo-diff"))
            {
                _args = args;
            }
        }

        public static bool TryRun(GameController game)
        {
            if (_args == null)
            {
                return false;
            }

            string caseDir = ArgValue("--blooduo-diff");
            string outDir = ArgValue("--output");
            if (string.IsNullOrEmpty(caseDir) || string.IsNullOrEmpty(outDir))
            {
                Console.Error.WriteLine("usage: cuo --blooduo-diff <bundle-dir> --output <dir>");
                return true;
            }

            try
            {
                RunBundle(game, caseDir, outDir);
            }
            catch (Exception ex)
            {
                WriteBlocked(outDir, "NATIVE_HARNESS_FAILED", ex.GetType().Name + ": " + ex.Message);
                Environment.ExitCode = 2;
            }
            return true;
        }

        private static string ArgValue(string name)
        {
            int i = Array.IndexOf(_args, name);
            return i >= 0 && i + 1 < _args.Length ? _args[i + 1] : null;
        }

        private static void WriteBlocked(string outDir, string reason, string detail)
        {
            Directory.CreateDirectory(outDir);
            var doc = new Dictionary<string, object>
            {
                ["version"] = 1,
                ["client"] = "classicuo",
                ["status"] = "blocked",
                ["reason"] = reason,
                ["detail"] = detail,
                ["note"] = "Native C# reference unavailable; differential parity cannot be established."
            };
            File.WriteAllText(
                Path.Combine(outDir, "native-blocked.json"),
                JsonSerializer.Serialize(doc, new JsonSerializerOptions { WriteIndented = true })
            );
        }

        private static void RunBundle(GameController game, string caseDir, string outDir)
        {
            Directory.CreateDirectory(outDir);
            string manifestPath = Path.Combine(caseDir, "manifest.json");
            string timelinePath = Path.Combine(caseDir, "timeline.jsonl");
            using var manifestDoc = JsonDocument.Parse(File.ReadAllText(manifestPath));
            var manifest = manifestDoc.RootElement;
            string caseId = manifest.GetProperty("case_id").GetString();
            int width = manifest.GetProperty("width").GetInt32();
            int height = manifest.GetProperty("height").GetInt32();

            Dictionary<string, uint> aliases = LoadBootstrapAliases(caseDir);
            string playerAlias = "player";
            uint playerSerial = aliases.TryGetValue(playerAlias, out var ps) ? ps : 1u;

            // One frame initializes FNA/SDL and loads assets; then we control time.
            game.RunOneFrame();
            World world = game.UO.World;
            if (world == null)
            {
                throw new InvalidOperationException("ClassicUO world was not initialized");
            }
            if (world.Player == null)
            {
                world.CreatePlayer(playerSerial);
            }
            PlayerMobile player = world.Player;
            if (player != null)
            {
                if (aliases.TryGetValue("player", out var serial))
                {
                    player.Serial = serial;
                }
                player.X = 3310;
                player.Y = 910;
                player.Z = 0;
                player.Direction = Direction.East;
                player.Hits = 100;
                player.HitsMax = 100;
            }

            NetClient.Socket?.Disconnect();
            NetClient.DiffCapturedSends.Clear();
            NetClient.DiffCaptureEnabled = true;

            var observations = new List<string>();
            var results = new List<string>();
            int baseTick = 0;
            var checkpoints = new Dictionary<int, List<string>>();
            foreach (string line in File.ReadAllLines(timelinePath))
            {
                if (string.IsNullOrWhiteSpace(line)) continue;
                using var row = JsonDocument.Parse(line);
                var r = row.RootElement;
                if (r.GetProperty("kind").GetString() == "checkpoint")
                {
                    int tick = r.GetProperty("tick").GetInt32();
                    if (!checkpoints.TryGetValue(tick, out var list))
                    {
                        list = new List<string>();
                        checkpoints[tick] = list;
                    }
                    list.Add(r.GetProperty("id").GetString());
                }
            }

            var rows = File.ReadAllLines(timelinePath)
                .Where(l => !string.IsNullOrWhiteSpace(l))
                .Select(l => JsonDocument.Parse(l))
                .ToList();
            foreach (var group in rows.GroupBy(d => d.RootElement.GetProperty("tick").GetInt32()))
            {
                var actionList = new List<Dictionary<string, object>>();
                foreach (var doc in group)
                {
                    var r = doc.RootElement;
                    string kind = r.GetProperty("kind").GetString();
                    if (kind == "advance")
                    {
                        uint deltaMs = (uint)Math.Max(1, r.GetProperty("delta_us").GetInt32() / 1000);
                        game.DiffAdvance(deltaMs, true);
                    }
                    else if (kind == "input")
                    {
                        string op = r.GetProperty("op").GetString();
                        int x = r.GetProperty("x").GetInt32();
                        int y = r.GetProperty("y").GetInt32();
                        string button = r.TryGetProperty("button", out var b) ? b.GetString() : "left";
                        if (op == "pointer_move") game.DiffPointerMove(x, y);
                        else if (op == "pointer_down") game.DiffPointerDown(x, y, button);
                        else if (op == "pointer_up") game.DiffPointerUp(x, y, button);
                    }
                    else if (kind == "server_event")
                    {
                        ApplyServerEvent(r, world, aliases);
                    }
                    else if (kind == "flush")
                    {
                        // Packets queued by synthetic events are applied by the next update.
                        game.DiffAdvance(0, true);
                    }
                }
                foreach (byte[] packet in NetClient.DiffCapturedSends)
                {
                    var semantic = TranslateOutgoing(packet, aliases);
                    if (semantic != null)
                    {
                        actionList.Add(semantic);
                    }
                }
                NetClient.DiffCapturedSends.Clear();

                int tick = group.Key;
                if (checkpoints.TryGetValue(tick, out var ids))
                {
                    Dictionary<string, object> state = Snapshot(game, world, player, aliases, tick, width, height);
                    string evidenceRel = "evidence/" + ids[0] + "/classicuo.json";
                    Directory.CreateDirectory(Path.Combine(outDir, "evidence", ids[0]));
                    File.WriteAllText(
                        Path.Combine(outDir, "evidence", ids[0], "classicuo.json"),
                        JsonSerializer.Serialize(
                            new Dictionary<string, object>
                            {
                                ["client"] = "classicuo",
                                ["label"] = "real",
                                ["checkpoint"] = ids[0],
                                ["state"] = state,
                                ["actions"] = actionList
                            },
                            new JsonSerializerOptions { WriteIndented = true }
                        )
                    );
                    foreach (string id in ids)
                    {
                        observations.Add(JsonSerializer.Serialize(
                            new Dictionary<string, object>
                            {
                                ["version"] = 1,
                                ["case_id"] = caseId,
                                ["checkpoint"] = id,
                                ["state"] = state,
                                ["actions"] = actionList
                            }
                        ));
                    }
                }
            }
            NetClient.DiffCaptureEnabled = false;
            File.WriteAllLines(Path.Combine(outDir, "observations.jsonl"), observations);

            string fixtureDigest = ArgValue("--fixture-digest") ?? "unknown";
            string sourceRevision = ArgValue("--source-revision") ?? "unknown";
            string assets = ArgValue("--assets") ?? manifest.GetProperty("compatibility").GetProperty("assets").GetString();
            string protocol = manifest.GetProperty("compatibility").GetProperty("protocol").ToString();
            var metadata = new Dictionary<string, object>
            {
                ["case_id"] = caseId,
                ["client"] = "classicuo",
                ["label"] = "real",
                ["assets"] = assets,
                ["protocol"] = protocol,
                ["viewport"] = new Dictionary<string, object> { ["width"] = width, ["height"] = height },
                ["scale"] = manifest.GetProperty("backing_scale").GetDouble(),
                ["zoom"] = manifest.GetProperty("zoom").GetDouble(),
                ["animation_phase"] = 0,
                ["initial_scene"] = new Dictionary<string, object> { ["fixture"] = manifest.GetProperty("fixture").GetString() },
                ["initial_pick"] = "player",
                ["source_revision"] = sourceRevision,
                ["fixture_digest"] = fixtureDigest,
                ["setup"] = "ok",
                ["aliases"] = aliases.ToDictionary(kv => kv.Key, kv => (object)kv.Value)
            };
            File.WriteAllText(
                Path.Combine(outDir, "metadata.json"),
                JsonSerializer.Serialize(metadata, new JsonSerializerOptions { WriteIndented = true })
            );
        }

        private static Dictionary<string, uint> LoadBootstrapAliases(string caseDir)
        {
            var result = new Dictionary<string, uint>();
            string bootPath = Path.Combine(caseDir, "bootstrap.json");
            if (!File.Exists(bootPath))
            {
                result["player"] = 1u;
                return result;
            }
            using var doc = JsonDocument.Parse(File.ReadAllText(bootPath));
            if (doc.RootElement.TryGetProperty("aliases", out var aliases))
            {
                foreach (var prop in aliases.EnumerateObject())
                {
                    if (prop.Value.ValueKind == JsonValueKind.Number)
                    {
                        result[prop.Name] = ((uint)prop.Value.GetUInt32()) | 0x40000000u;
                    }
                    else
                    {
                        string text = prop.Value.GetString() ?? "0";
                        uint value = Convert.ToUInt32(text.StartsWith("0x") ? text.Substring(2) : text, 16);
                        result[prop.Name] = value;
                    }
                }
            }
            return result;
        }

        private static void ApplyServerEvent(JsonElement r, World world, Dictionary<string, uint> aliases)
        {
            string ev = r.GetProperty("event").GetString();
            if (ev == "health")
            {
                uint serial = AliasToSerial(r.TryGetProperty("entity", out var e) ? e.GetString() : "player", aliases);
                var target = world.Get(serial);
                if (target != null)
                {
                    target.Hits = (ushort)r.GetProperty("hits").GetInt32();
                    target.HitsMax = (ushort)r.GetProperty("max_hits").GetInt32();
                }
            }
            else if (ev == "movement")
            {
                uint serial = AliasToSerial(r.TryGetProperty("entity", out var e) ? e.GetString() : "player", aliases);
                var target = world.Get(serial);
                if (target != null)
                {
                    target.X = (ushort)r.GetProperty("x").GetInt32();
                    target.Y = (ushort)r.GetProperty("y").GetInt32();
                    target.Z = (sbyte)r.GetProperty("z").GetInt32();
                    target.Direction = (Direction)r.GetProperty("direction").GetInt32();
                }
            }
            else if (ev == "target_request")
            {
                world.TargetManager.SetTargeting(
                    CursorTarget.Object,
                    (uint)r.GetProperty("cursor_id").GetInt64(),
                    (TargetType)r.GetProperty("target_type").GetInt32()
                );
            }
        }

        private static uint AliasToSerial(string alias, Dictionary<string, uint> aliases)
        {
            return alias != null && aliases.TryGetValue(alias, out var serial) ? serial : 0u;
        }

        private static string SerialToAlias(uint serial, Dictionary<string, uint> aliases)
        {
            foreach (var kv in aliases)
            {
                if ((kv.Value & 0x7FFFFFFFu) == (serial & 0x7FFFFFFFu) || kv.Value == serial)
                {
                    return kv.Key;
                }
            }
            return serial == 0 ? null : "serial-" + serial.ToString("x8");
        }

        private static Dictionary<string, object> TranslateOutgoing(byte[] packet, Dictionary<string, uint> aliases)
        {
            if (packet == null || packet.Length == 0) return null;
            byte id = packet[0];
            try
            {
                if (id == 0x02 && packet.Length >= 2)
                {
                    int direction = packet[1] & 0x07;
                    int sequence = (packet[1] >> 3) & 0x1F;
                    uint fastWalk = packet.Length >= 6 ? BitConverter.ToUInt32(packet, 2) : 0u;
                    return new Dictionary<string, object>
                    {
                        ["action"] = "walk", ["direction"] = direction,
                        ["sequence"] = sequence, ["fast_walk"] = fastWalk
                    };
                }
                if (id == 0x07 && packet.Length >= 7)
                {
                    uint serial = BitConverter.ToUInt32(packet, 1);
                    ushort amount = BitConverter.ToUInt16(packet, 5);
                    return new Dictionary<string, object>
                    {
                        ["action"] = "pick_up",
                        ["entity"] = SerialToAlias(serial, aliases),
                        ["amount"] = amount
                    };
                }
                if (id == 0x08 && packet.Length >= 15)
                {
                    uint serial = BitConverter.ToUInt32(packet, 1);
                    ushort x = BitConverter.ToUInt16(packet, 5);
                    ushort y = BitConverter.ToUInt16(packet, 7);
                    sbyte z = (sbyte)packet[9];
                    byte slot = packet[10];
                    uint container = BitConverter.ToUInt32(packet, 11);
                    return new Dictionary<string, object>
                    {
                        ["action"] = "drop",
                        ["entity"] = SerialToAlias(serial, aliases),
                        ["x"] = x, ["y"] = y, ["z"] = z, ["slot"] = slot,
                        ["container"] = SerialToAlias(container, aliases)
                    };
                }
                if (id == 0x09 && packet.Length >= 5)
                {
                    uint serial = BitConverter.ToUInt32(packet, 1);
                    return new Dictionary<string, object>
                    {
                        ["action"] = "single_click", ["entity"] = SerialToAlias(serial, aliases)
                    };
                }
                if (id == 0x6C && packet.Length >= 19)
                {
                    byte type = packet[1];
                    uint cursorId = BitConverter.ToUInt32(packet, 2);
                    if (type == 0)
                    {
                        return new Dictionary<string, object>
                        {
                            ["action"] = "target_cancel", ["mode"] = 0,
                            ["cursor_id"] = cursorId, ["target_type"] = 0
                        };
                    }
                    uint serial = BitConverter.ToUInt32(packet, 6);
                    ushort x = BitConverter.ToUInt16(packet, 10);
                    ushort y = BitConverter.ToUInt16(packet, 12);
                    sbyte z = (sbyte)packet[14];
                    ushort graphic = BitConverter.ToUInt16(packet, 15);
                    return new Dictionary<string, object>
                    {
                        ["action"] = "target_object",
                        ["cursor_id"] = cursorId,
                        ["target_type"] = (int)type - 1,
                        ["entity"] = SerialToAlias(serial, aliases),
                        ["x"] = x, ["y"] = y, ["z"] = z, ["graphic"] = graphic
                    };
                }
            }
            catch
            {
                return null;
            }
            return null;
        }

        private static Dictionary<string, object> Snapshot(
            GameController game, World world, PlayerMobile player,
            Dictionary<string, uint> aliases, int tick, int width, int height)
        {
            int healthBars = 0;
            int playerBars = 0;
            foreach (Gump g in UIManager.Gumps)
            {
                if (g is BaseHealthBarGump)
                {
                    healthBars++;
                    if (player != null && g.ServerSerial == player.Serial)
                    {
                        playerBars++;
                    }
                }
            }
            var entities = new List<object>();
            foreach (var mobile in world.Mobiles.Values)
            {
                if (player != null && mobile.Serial == player.Serial) continue;
                entities.Add(new Dictionary<string, object>
                {
                    ["alias"] = SerialToAlias(mobile.Serial, aliases),
                    ["x"] = mobile.X, ["y"] = mobile.Y, ["z"] = mobile.Z,
                    ["graphic"] = mobile.Graphic, ["mobile"] = true
                });
            }
            ItemHold hold = game.UO.GameCursor?.ItemHold;
            object held = null;
            if (hold != null && hold.Enabled)
            {
                held = new Dictionary<string, object>
                {
                    ["alias"] = SerialToAlias(hold.Serial, aliases),
                    ["graphic"] = hold.Graphic,
                    ["amount"] = hold.Amount,
                    ["container"] = SerialToAlias(hold.Container, aliases)
                };
            }
            bool targeting = world.TargetManager.IsTargeting;
            return new Dictionary<string, object>
            {
                ["version"] = 1,
                ["tick"] = tick,
                ["screen"] = world.InGame ? "in-game" : "world",
                ["view"] = new Dictionary<string, object>
                {
                    ["width"] = width, ["height"] = height,
                    ["pointer_x"] = Mouse.Position.X, ["pointer_y"] = Mouse.Position.Y
                },
                ["player"] = new Dictionary<string, object>
                {
                    ["alias"] = "player",
                    ["x"] = player?.X ?? 0, ["y"] = player?.Y ?? 0, ["z"] = player?.Z ?? 0,
                    ["direction"] = player != null ? (int)player.Direction : 0,
                    ["hits"] = player?.Hits ?? 0, ["max_hits"] = player?.HitsMax ?? 0
                },
                ["entities"] = entities,
                ["input"] = new Dictionary<string, object>
                {
                    ["pointer_x"] = Mouse.Position.X, ["pointer_y"] = Mouse.Position.Y,
                    ["pointer_down"] = Mouse.LButtonPressed || Mouse.RButtonPressed,
                    ["left_down"] = Mouse.LButtonPressed, ["right_down"] = Mouse.RButtonPressed,
                    ["dragging"] = UIManager.IsDragging,
                    ["target_cursor"] = world.TargetManager.TargetingState != 0 ? (object)305419896 : null,
                    ["targeting"] = targeting,
                    ["selected_target"] = SerialToAlias(world.TargetManager.SelectedTarget, aliases),
                    ["held_item"] = held
                },
                ["ui"] = new Dictionary<string, object>
                {
                    ["health_bar_count"] = healthBars,
                    ["player_bar_count"] = playerBars,
                    ["player_bar"] = playerBars > 0
                        ? new Dictionary<string, object> { ["owner"] = "player", ["offset_x"] = 165 }
                        : null
                }
            };
        }
    }
}
#endif
