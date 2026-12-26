// Local-only ModernUO server setup source for the BloodUO differential lab.
// Injected into the ignored .local-differential/ModernUO checkout by modernuo.py.
// Privileged staging happens on the server; the recorded player keeps AccessLevel.Player.

using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text.Json;
using System.Text.Json.Nodes;
using Server.Accounting;
using Server.Items;
using Server.Mobiles;
using Server.Network;

namespace Server.Lab;

public static class LabSetup
{
    public const string Revision = "1";
    public const string Schema = "blooduo-setup-outcome-v1";
    public const string ServerPin = "ad44b97a5866980a979b342c2ddaefdfcaf0e074";
    private const string LabAccount = "LocalPilot";
    private const string NewHavenAnchor = "3503,2574";

    private static readonly string[] KnownSetups = { "01", "02", "06", "09", "13", "21" };

    private static string _setupId = "";
    private static string _outcomePath = "";
    private static bool _enabled;
    private static bool _selftest;
    private static bool _applied;
    private static bool _blocked;
    private static string _blockedReason;
    private static string _blockedDetail;

    private static PlayerMobile _player;
    private static Account _account;
    private static Container _pack;
    private static Map _map;
    private static readonly Dictionary<string, Serial> _roles = new();
    private static readonly Dictionary<string, Mobile> _actorMobiles = new();
    private static readonly Dictionary<string, Item> _items = new();
    private static readonly List<string> _failedChecks = new();
    private static readonly JsonArray _triggers = new();
    private static readonly HashSet<string> _fired = new();
    private static readonly Dictionary<uint, int> _statsQueries = new();
    private static readonly JsonObject _checks = new();
    private static JsonObject _outcome;
    private static Timer _watcher;
    private static Direction? _lastMoveDirection;
    private static int _initialMobiles;
    private static int _initialItems;
    private static bool _worldSnapshotTaken;
    private static readonly List<JsonObject> _initialItemInfo = new();

    // Case state.
    private static LabSheep _sheepA;
    private static LabSheep _sheepB;
    private static LabBag _fullBag;
    private static LabBag _emptyBag;
    private static LabBandage _bandage;
    private static int _startHits;
    private static Mobile _attacker;
    private static Mobile _healer;
    private static LabTreasureMap _treasureMap;
    private static Point3D _digSite;
    private static TreasureMapChest _chest;
    private static readonly List<int> _chestZs = new();
    private static bool _sawDeath;

    public static void Configure()
    {
        _setupId = Environment.GetEnvironmentVariable("BLOODUO_LAB_SETUP") ?? "";
        _outcomePath = Environment.GetEnvironmentVariable("BLOODUO_LAB_OUTCOME") ?? "";
        _selftest = Environment.GetEnvironmentVariable("BLOODUO_LAB_SELFTEST") == "1";
        _enabled = _setupId.Length > 0 && _outcomePath.Length > 0;
    }

    public static void Initialize()
    {
        if (!_enabled)
        {
            return;
        }

        EventSink.Connected += OnConnected;
        EventSink.Shutdown += OnShutdown;
        EventSink.Movement += OnMovement;
        EventSink.PaperdollRequest += OnPaperdollRequest;
        EventSink.ServerStarted += OnServerStarted;
    }

    private static void OnServerStarted()
    {
        // Snapshot the freshly loaded world before any client can enter it.
        CaptureWorldBaseline();
        if (_enabled && (_setupId == "06" || _setupId == "13"))
        {
            // Keep the injured/dead player stable until the timed effect finishes
            // so natural hit regeneration cannot be mistaken for the scripted heal
            // or resurrection health.
            Mobile.HitsRegenRateHandler = _ => TimeSpan.FromHours(1);
        }
        if (_selftest)
        {
            RunSelfTest();
        }
    }

    private static void CaptureWorldBaseline()
    {
        if (_worldSnapshotTaken)
        {
            return;
        }

        _worldSnapshotTaken = true;
        _initialMobiles = World.Mobiles.Count;
        _initialItems = World.Items.Count;
        _initialItemInfo.Clear();
        foreach (var item in World.Items.Values)
        {
            _initialItemInfo.Add(new JsonObject
            {
                ["serial"] = item.Serial.Value,
                ["type"] = item.GetType().Name,
                ["name"] = item.Name ?? ""
            });
        }
    }

    private static void OnConnected(Mobile mobile)
    {
        if (!_enabled || _applied || _blocked || mobile is not PlayerMobile pm)
        {
            return;
        }

        if (pm.Account is not Account account)
        {
            return;
        }

        if (!string.Equals(account.Username, LabAccount, StringComparison.OrdinalIgnoreCase))
        {
            return;
        }

        CaptureWorldBaseline();
        Apply(pm);

        if (_blocked)
        {
            pm.NetState?.Disconnect($"BloodUO lab setup blocked: {_blockedReason}");
        }
    }

    private static void OnShutdown()
    {
        _watcher?.Stop();
        _watcher = null;
        FinalizeOutcome();
        WriteOutcome();
    }

    private static void OnPaperdollRequest(Mobile beholder, Mobile beheld)
    {
        if (!_enabled || _player == null)
        {
            return;
        }

        if (beheld == _player && _setupId == "13" && _sawDeath && _player.Alive)
        {
            FireTrigger(
                "paperdoll_requested",
                new JsonObject
                {
                    ["beholder_serial"] = beholder.Serial.Value,
                    ["beheld_serial"] = beheld.Serial.Value,
                    ["after_death"] = true,
                    ["player_alive"] = _player.Alive,
                    ["player_body"] = _player.Body.BodyID
                }
            );
        }
    }

    private static void OnMovement(MovementEventArgs args)
    {
        if (!_enabled || _setupId != "09" || _player == null || args.Mobile != _player || _blocked)
        {
            return;
        }

        var direction = args.Direction & Direction.Mask;
        if (_lastMoveDirection == null)
        {
            _lastMoveDirection = direction;
            FireTrigger(
                "first_walk",
                new JsonObject
                {
                    ["direction"] = direction.ToString(),
                    ["from"] = LocJson(_player.Location)
                }
            );
            return;
        }

        if (direction != _lastMoveDirection.Value && !_fired.Contains("movement_rejected"))
        {
            args.Blocked = true;
            FireTrigger(
                "movement_rejected",
                new JsonObject
                {
                    ["direction"] = direction.ToString(),
                    ["previous_direction"] = _lastMoveDirection.Value.ToString(),
                    ["location"] = LocJson(_player.Location),
                    ["facing"] = _player.Direction.ToString()
                }
            );
            return;
        }

        _lastMoveDirection = direction;
    }

    private static void RunSelfTest()
    {
        try
        {
            var account = new Account(LabAccount, "local") { AccessLevel = AccessLevel.Player };
            var player = new PlayerMobile
            {
                Name = "Lab SelfTest",
                Player = true,
                Female = false,
                Body = 0x190,
                Hue = 0x83EA
            };
            account[0] = player;
            // Exercise the same EventSink.Connected path used by PlayCharacter/login.
            EventSink.InvokeConnected(player);
        }
        catch (Exception error)
        {
            if (_outcome == null)
            {
                InitializeOutcome();
            }

            Block("selftest_exception", error.ToString());
        }

        WriteOutcome();
        Timer.DelayCall(
            TimeSpan.FromMilliseconds(200),
            () =>
            {
                FinalizeOutcome();
                WriteOutcome();
                Core.Kill();
            }
        );
    }

    private static void InitializeOutcome()
    {
        _outcome = new JsonObject
        {
            ["schema"] = Schema,
            ["setup_id"] = _setupId,
            ["setup_revision"] = Revision,
            ["server_pin"] = ServerPin,
            ["status"] = "pending",
            ["created_at"] = DateTime.UtcNow.ToString("O"),
            ["expected_triggers"] = StringArray(ExpectedTriggers(_setupId)),
            ["checks"] = _checks,
            ["triggers_fired"] = _triggers
        };
    }

    private static string[] ExpectedTriggers(string setupId) =>
        setupId switch
        {
            "01" => new[] { "bar_requested", "sheep_crossed" },
            "02" => new[] { "full_bag_rejected", "empty_bag_drop" },
            "06" => new[] { "bandage_target_requested", "bandage_consumed", "heal_applied" },
            "09" => new[] { "first_walk", "movement_rejected" },
            "13" => new[] { "spell_cursor_active", "lethal_damage" },
            "21" => new[] { "dig_target_requested", "chest_risen" },
            _ => Array.Empty<string>()
        };

    private static JsonArray StringArray(IEnumerable<string> values)
    {
        var array = new JsonArray();
        foreach (var value in values)
        {
            array.Add(value);
        }

        return array;
    }

    private static JsonObject LocJson(Point3D location) =>
        new() { ["x"] = location.X, ["y"] = location.Y, ["z"] = location.Z };

    private static void Apply(PlayerMobile player)
    {
        _player = player;
        _account = player.Account as Account;
        _applied = true;
        _blocked = false;
        _blockedReason = null;
        _blockedDetail = null;
        _roles.Clear();
        _actorMobiles.Clear();
        _items.Clear();
        _failedChecks.Clear();
        _fired.Clear();
        _statsQueries.Clear();
        _triggers.Clear();
        _outcome = null;
        InitializeOutcome();

        if (!KnownSetups.Contains(_setupId))
        {
            Block("unknown_setup", $"Unknown setup id '{_setupId}'");
            return;
        }

        try
        {
            switch (_setupId)
            {
                case "01":
                    Stage01();
                    break;
                case "02":
                    Stage02();
                    break;
                case "06":
                    Stage06();
                    break;
                case "09":
                    Stage09();
                    break;
                case "13":
                    Stage13();
                    break;
                case "21":
                    Stage21();
                    break;
            }
        }
        catch (Exception error)
        {
            Block("setup_exception", error.ToString());
            return;
        }

        if (!_blocked)
        {
            VerifyActors();
            VerifyCommon();
        }

        if (!_blocked && _failedChecks.Count > 0)
        {
            Block("starting_conditions_failed", string.Join("; ", _failedChecks));
        }

        if (_blocked)
        {
            _outcome["status"] = "blocked";
            _outcome["blocked_reason"] = _blockedReason;
            _outcome["blocked_detail"] = _blockedDetail ?? "";
            _outcome["blocked_at"] = DateTime.UtcNow.ToString("O");
            WriteOutcome();
            return;
        }

        _outcome["status"] = "ready";
        _outcome["blocked_reason"] = null;
        _outcome["blocked_detail"] = null;
        _outcome["applied_at"] = DateTime.UtcNow.ToString("O");
        WriteOutcome();

        _watcher = new LabWatcher();
        _watcher.Start();
    }

    private static void Block(string reason, string detail)
    {
        _blocked = true;
        _blockedReason = reason;
        _blockedDetail = detail;
        if (_outcome != null)
        {
            _outcome["status"] = "blocked";
            _outcome["blocked_reason"] = reason;
            _outcome["blocked_detail"] = detail ?? "";
            _outcome["blocked_at"] = DateTime.UtcNow.ToString("O");
        }

        WriteOutcome();
    }

    private static void Check(string name, bool condition, string detail = null)
    {
        _checks[name] = condition;
        if (!condition)
        {
            _failedChecks.Add(string.IsNullOrEmpty(detail) ? name : $"{name}: {detail}");
        }
    }

    private static void SetStats(PlayerMobile player, int str, int dex, int intel)
    {
        player.RawStr = str;
        player.RawDex = dex;
        player.RawInt = intel;
        player.Hits = player.HitsMax;
        player.Stam = player.StamMax;
        player.Mana = player.ManaMax;
    }

    private static void PreparePlayer(
        PlayerMobile player, Map map, Point3D location, int str, int dex, int intel,
        Direction direction = Direction.South
    )
    {
        _map = map;

        player.AccessLevel = AccessLevel.Player;
        player.Player = true;
        player.Young = false;
        player.Frozen = false;
        player.Paralyzed = false;
        player.Warmode = false;
        player.ClearTarget();
        player.DropHolding();

        var pack = player.Backpack;
        if (pack == null)
        {
            pack = new Backpack { Movable = false };
            player.AddItem(pack);
        }

        foreach (var item in new List<Item>(pack.Items))
        {
            item.Delete();
        }

        foreach (var item in new List<Item>(player.Items))
        {
            if (item == pack || item.Layer == Layer.Bank)
            {
                continue;
            }

            item.Delete();
        }

        for (var i = 0; i < player.Skills.Length; i++)
        {
            player.Skills[i].BaseFixedPoint = 0;
        }

        SetStats(player, str, dex, intel);
        player.Body = 0x190;
        player.Female = false;
        player.Hue = 0x83EA;
        player.MoveToWorld(location, map);
        player.Direction = direction;
        player.Hits = player.HitsMax;
        player.Stam = player.StamMax;
        player.Mana = player.ManaMax;

        _pack = pack;
        _roles["player"] = player.Serial;
        _roles["backpack"] = pack.Serial;
        _items["backpack"] = pack;
    }

    private static Point3D FindArea(Map map, int centerX, int centerY, int radius, int left, int top, int right, int bottom)
    {
        for (var r = 0; r <= radius; r++)
        {
            for (var dx = -r; dx <= r; dx++)
            {
                for (var dy = -r; dy <= r; dy++)
                {
                    if (Math.Max(Math.Abs(dx), Math.Abs(dy)) != r)
                    {
                        continue;
                    }

                    var x = centerX + dx;
                    var y = centerY + dy;
                    var found = true;
                    var z = int.MinValue;

                    for (var ix = x + left; ix <= x + right && found; ix++)
                    {
                        for (var iy = y + top; iy <= y + bottom && found; iy++)
                        {
                            if (!TryWalkable(map, ix, iy, out var tile))
                            {
                                found = false;
                            }
                            else if (z == int.MinValue)
                            {
                                z = tile.Z;
                            }
                            else if (tile.Z != z)
                            {
                                found = false;
                            }
                        }
                    }

                    if (found)
                    {
                        return new Point3D(x, y, z);
                    }
                }
            }
        }

        throw new InvalidOperationException(
            $"No open area around {centerX},{centerY} for offsets {left},{top}..{right},{bottom}"
        );
    }

    private static bool TryWalkable(Map map, int x, int y, out Point3D location)
    {
        location = default;
        if (map == null || x < 0 || y < 0 || x >= map.Width || y >= map.Height)
        {
            return false;
        }

        var z = map.GetAverageZ(x, y);
        if (!map.CanFit(x, y, z, 16, true, false, true))
        {
            return false;
        }

        location = new Point3D(x, y, z);
        return true;
    }

    private static Point3D FindRingSpot(Map map, Point3D origin, int minDistance, int maxDistance)
    {
        for (var distance = minDistance; distance <= maxDistance; distance++)
        {
            for (var dx = -distance; dx <= distance; dx++)
            {
                for (var dy = -distance; dy <= distance; dy++)
                {
                    if (Math.Max(Math.Abs(dx), Math.Abs(dy)) != distance)
                    {
                        continue;
                    }

                    if (TryWalkable(map, origin.X + dx, origin.Y + dy, out var spot) && spot.Z == origin.Z)
                    {
                        return spot;
                    }
                }
            }
        }

        throw new InvalidOperationException(
            $"No walkable ring spot around {origin} between {minDistance} and {maxDistance}"
        );
    }

    private static T SpawnActor<T>(string role, Point3D location, Map map, Func<T> factory) where T : Mobile
    {
        if (string.Equals(Environment.GetEnvironmentVariable("BLOODUO_LAB_MISSING_ACTOR"), role))
        {
            return null;
        }

        var actor = factory();
        actor.MoveToWorld(location, map);
        actor.Frozen = true;
        _actorMobiles[role] = actor;
        _roles[role] = actor.Serial;
        return actor;
    }

    private static T AddItem<T>(string role, T item, Container parent) where T : Item
    {
        parent.DropItem(item);
        _items[role] = item;
        _roles[role] = item.Serial;
        return item;
    }

    private static void VerifyActors()
    {
        var missing = new List<string>();
        foreach (var role in RequiredActors(_setupId))
        {
            if (!_actorMobiles.TryGetValue(role, out var actor) || actor == null || actor.Deleted ||
                actor.Map != _map || actor.Serial.Value == 0)
            {
                missing.Add(role);
            }
        }

        if (missing.Count > 0)
        {
            Block("missing_actor", $"Required actor(s) missing: {string.Join(", ", missing)}");
        }

        Check("required_actors_present", missing.Count == 0, missing.Count == 0 ? null : string.Join(",", missing));
        _outcome["required_actors"] = StringArray(RequiredActors(_setupId));
    }

    private static string[] RequiredActors(string setupId) =>
        setupId switch
        {
            "01" => new[] { "sheep_a", "sheep_b" },
            "02" => Array.Empty<string>(),
            "06" => Array.Empty<string>(),
            "09" => Array.Empty<string>(),
            "13" => new[] { "attacker", "healer" },
            "21" => Array.Empty<string>(),
            _ => Array.Empty<string>()
        };

    private static void VerifyCommon()
    {
        var accountLevel = _account?.AccessLevel.ToString() ?? "None";
        Check("player_permissions_player", _player.AccessLevel == AccessLevel.Player && accountLevel == "Player",
            $"mobile={_player.AccessLevel}, account={accountLevel}");
        Check("player_alive_at_setup", _player.Alive);
        Check("player_backpack_present", _player.Backpack != null && _player.Backpack.Parent == _player);
        Check("player_on_expected_facet", _player.Map == _map);
        Check("player_has_expected_serial", _player.Serial.Value > 0);
        Check("world_was_clean",
            _initialMobiles == 0,
            $"initial mobiles={_initialMobiles}, items={_initialItems}");

        var baselineItems = new JsonArray();
        foreach (var item in _initialItemInfo)
        {
            baselineItems.Add(item.DeepClone());
        }

        _outcome["world_baseline"] = new JsonObject
        {
            ["initial_mobiles"] = _initialMobiles,
            ["initial_items"] = _initialItems,
            ["items"] = baselineItems
        };
        _outcome["player"] = SnapshotPlayer();
        _outcome["roles"] = SnapshotRoles();
        _outcome["actors"] = SnapshotActors();
        _outcome["inventory"] = SnapshotInventory();
        _outcome["checks"] = _checks;
    }

    private static JsonObject SnapshotPlayer()
    {
        var skills = new JsonObject();
        var skillValues = new JsonObject();
        foreach (var skill in new[] { SkillName.Healing, SkillName.Anatomy, SkillName.Magery, SkillName.Cartography, SkillName.Mining })
        {
            skills[skill.ToString()] = Math.Round(_player.Skills[skill].Base, 2);
            skillValues[skill.ToString()] = Math.Round(_player.Skills[skill].Value, 2);
        }

        return new JsonObject
        {
            ["serial"] = _player.Serial.Value,
            ["name"] = _player.Name,
            ["account"] = _account?.Username ?? "",
            ["mobile_access_level"] = _player.AccessLevel.ToString(),
            ["account_access_level"] = _account?.AccessLevel.ToString() ?? "None",
            ["facet"] = _player.Map?.Name ?? "None",
            ["map"] = _player.Map?.MapID ?? -1,
            ["location"] = LocJson(_player.Location),
            ["direction"] = _player.Direction.ToString(),
            ["body"] = _player.Body.BodyID,
            ["hue"] = _player.Hue,
            ["hits"] = _player.Hits,
            ["max_hits"] = _player.HitsMax,
            ["str"] = _player.Str,
            ["dex"] = _player.Dex,
            ["int"] = _player.Int,
            ["skills"] = skills,
            ["skills_value"] = skillValues
        };
    }

    private static JsonObject SnapshotRoles()
    {
        var roles = new JsonObject();
        foreach (var pair in _roles)
        {
            roles[pair.Key] = pair.Value.Value;
        }

        return roles;
    }

    private static JsonArray SnapshotActors()
    {
        var actors = new JsonArray();
        foreach (var pair in _actorMobiles)
        {
            var actor = pair.Value;
            actors.Add(
                new JsonObject
                {
                    ["role"] = pair.Key,
                    ["serial"] = actor.Serial.Value,
                    ["type"] = actor.GetType().Name,
                    ["name"] = actor.Name ?? "",
                    ["body"] = actor.Body.BodyID,
                    ["hue"] = actor.Hue,
                    ["facet"] = actor.Map?.Name ?? "None",
                    ["location"] = LocJson(actor.Location),
                    ["hits"] = actor.Hits,
                    ["max_hits"] = actor.HitsMax,
                    ["alive"] = actor.Alive,
                    ["frozen"] = actor.Frozen
                }
            );
        }

        return actors;
    }

    private static string ParentRole(Item item)
    {
        var parent = item?.Parent;
        if (parent == null)
        {
            return "world";
        }

        if (parent is Mobile mobile)
        {
            return mobile == _player ? "player" : mobile.Serial.Value.ToString();
        }

        if (parent is Item parentItem)
        {
            foreach (var pair in _items)
            {
                if (pair.Value == parentItem)
                {
                    return pair.Key;
                }
            }

            return parentItem == _pack ? "backpack" : $"item:{parentItem.Serial.Value}";
        }

        return "unknown";
    }

    private static JsonObject ItemJson(string role, Item item, bool includeContainer = true)
    {
        var json = new JsonObject
        {
            ["role"] = role,
            ["serial"] = item.Serial.Value,
            ["type"] = item.GetType().Name,
            ["item_id"] = item.ItemID,
            ["amount"] = item.Amount,
            ["deleted"] = item.Deleted,
            ["parent_role"] = ParentRole(item),
            ["parent_serial"] = (item.Parent as IEntity)?.Serial.Value ?? 0,
            ["layer"] = item.Layer.ToString()
        };

        if (includeContainer && item is Container container)
        {
            json["items"] = container.Items.Count;
            json["total_items"] = container.TotalItems;
            json["max_items"] = container.MaxItems;
        }

        return json;
    }

    private static JsonArray SnapshotInventory()
    {
        var inventory = new JsonArray();
        foreach (var pair in _items)
        {
            if (pair.Key == "backpack")
            {
                continue;
            }

            inventory.Add(ItemJson(pair.Key, pair.Value));
        }

        return inventory;
    }

    private static void FireTrigger(string name, JsonObject details = null)
    {
        if (!_fired.Add(name))
        {
            return;
        }

        _triggers.Add(
            new JsonObject
            {
                ["name"] = name,
                ["at"] = DateTime.UtcNow.ToString("O"),
                ["step"] = _triggers.Count + 1,
                ["details"] = details ?? new JsonObject()
            }
        );

        if (_outcome != null)
        {
            _outcome["triggers_fired"] = _triggers;
            WriteOutcome();
        }
    }

    private static void FinalizeOutcome()
    {
        if (_outcome == null)
        {
            return;
        }

        if (_applied && _player != null)
        {
            _outcome["final_state"] = BuildFinalState();
        }

        _outcome["finished_at"] = DateTime.UtcNow.ToString("O");
    }

    private static JsonObject BuildFinalState()
    {
        var final = new JsonObject
        {
            ["player"] = new JsonObject
            {
                ["serial"] = _player.Serial.Value,
                ["access_level"] = _player.AccessLevel.ToString(),
                ["facet"] = _player.Map?.Name ?? "None",
                ["location"] = LocJson(_player.Location),
                ["direction"] = _player.Direction.ToString(),
                ["hits"] = _player.Hits,
                ["max_hits"] = _player.HitsMax,
                ["alive"] = _player.Alive,
                ["body"] = _player.Body.BodyID,
                ["target_active"] = _player.Target != null
            },
            ["inventory"] = SnapshotInventory(),
            ["actors"] = SnapshotActors(),
            ["roles"] = SnapshotRoles(),
            ["triggers_fired"] = _triggers.DeepClone()
        };

        if (_setupId == "21")
        {
            final["treasure"] = new JsonObject
            {
                ["dig_site"] = LocJson(_digSite),
                ["map_serial"] = _treasureMap?.Serial.Value,
                ["map_completed"] = _treasureMap?.Completed ?? false,
                ["chest_serial"] = _chest?.Serial.Value,
                ["chest_z_samples"] = StringArray(_chestZs.Select(z => z.ToString())),
                ["chest_surfaced"] = _chest != null && !_chest.Deleted && _chest.Z >= _digSite.Z
            };
        }

        if (_setupId == "13")
        {
            final["death"] = new JsonObject
            {
                ["saw_death"] = _sawDeath,
                ["alive"] = _player.Alive,
                ["body"] = _player.Body.BodyID,
                ["target_active"] = _player.Target != null
            };
        }

        return final;
    }

    private static void WriteOutcome()
    {
        if (string.IsNullOrEmpty(_outcomePath) || _outcome == null)
        {
            return;
        }

        try
        {
            var directory = Path.GetDirectoryName(_outcomePath);
            if (!string.IsNullOrEmpty(directory))
            {
                Directory.CreateDirectory(directory);
            }

            var temp = _outcomePath + ".tmp";
            File.WriteAllText(
                temp,
                _outcome.ToJsonString(new JsonSerializerOptions { WriteIndented = true }) + "\n"
            );
            File.Move(temp, _outcomePath, true);
        }
        catch
        {
            // The Python launcher treats a missing/incomplete outcome as a blocked setup.
        }
    }

    private static (int X, int Y) ParseNewHavenAnchor()
    {
        var parts = NewHavenAnchor.Split(',');
        return (int.Parse(parts[0]), int.Parse(parts[1]));
    }

    private static void Stage01()
    {
        var anchor = ParseNewHavenAnchor();
        var map = Map.Trammel;
        var playerSpot = FindArea(map, anchor.X, anchor.Y, 120, -2, -1, 1, 1);
        PreparePlayer(_player, map, playerSpot, 100, 100, 25, Direction.East);

        var sheepASpot = new Point3D(playerSpot.X - 2, playerSpot.Y, playerSpot.Z);
        var sheepBSpot = new Point3D(playerSpot.X - 1, playerSpot.Y, playerSpot.Z);
        _sheepA = SpawnActor("sheep_a", sheepASpot, map, () => new LabSheep());
        _sheepB = SpawnActor("sheep_b", sheepBSpot, map, () => new LabSheep());

        _outcome["case"] = new JsonObject
        {
            ["name"] = "Two identical sheep cross",
            ["sheep_a_start"] = LocJson(sheepASpot),
            ["sheep_b_start"] = LocJson(sheepBSpot),
            ["trigger"] = "Open the health bar on sheep_a (status query 0x34); server swaps the sheep and damages sheep_a."
        };

        if (_sheepA != null && _sheepB != null)
        {
            Check("two_identical_sheep",
                _sheepA.GetType() == _sheepB.GetType() && _sheepA.Body == _sheepB.Body &&
                _sheepA.Hue == _sheepB.Hue && _sheepA.Name == _sheepB.Name,
                "sheep must be visually identical");
            Check("sheep_adjacent",
                Math.Abs(_sheepA.X - _sheepB.X) + Math.Abs(_sheepA.Y - _sheepB.Y) == 1 && _sheepA.Z == _sheepB.Z);
            Check("sheep_at_full_health",
                _sheepA.Hits == _sheepA.HitsMax && _sheepB.Hits == _sheepB.HitsMax);
            Check("sheep_frozen", _sheepA.Frozen && _sheepB.Frozen);
        }
        else
        {
            Check("two_identical_sheep", false, "missing sheep");
            Check("sheep_adjacent", false, "missing sheep");
            Check("sheep_at_full_health", false, "missing sheep");
            Check("sheep_frozen", false, "missing sheep");
        }
    }

    private static void Stage02()
    {
        var anchor = ParseNewHavenAnchor();
        var map = Map.Trammel;
        var playerSpot = FindArea(map, anchor.X, anchor.Y, 120, -2, -2, 2, 2);
        PreparePlayer(_player, map, playerSpot, 100, 100, 25);

        // The full bag at its item limit is nested inside the backpack, whose
        // TotalItems count includes descendants. Give the staging backpack room
        // for the nested full bag so a drop into the second, empty bag can be
        // accepted and checked by normal container rules.
        _pack.MaxItems = 250;
        Check("staging_backpack_capacity", _pack.MaxItems >= 250, $"max_items={_pack.MaxItems}");

        _fullBag = new LabBag { Name = "full bag" };
        var limit = _fullBag.MaxItems;
        for (var i = 0; i < limit; i++)
        {
            _fullBag.DropItem(new Dagger());
        }

        _emptyBag = new LabBag { Name = "empty bag" };
        AddItem("full_bag", _fullBag, _pack);
        AddItem("empty_bag", _emptyBag, _pack);
        var target = AddItem("unstackable_item", new Dagger(), _pack);

        _outcome["case"] = new JsonObject
        {
            ["name"] = "The full backpack",
            ["full_bag_limit"] = limit,
            ["unstackable_item_type"] = target.GetType().Name,
            ["trigger"] = "Drop the item into full_bag (rejected) then into empty_bag (accepted)."
        };

        Check("full_bag_at_item_limit",
            _fullBag.Items.Count == limit && _fullBag.TotalItems == limit && _fullBag.MaxItems == limit,
            $"items={_fullBag.Items.Count}, total={_fullBag.TotalItems}, limit={_fullBag.MaxItems}");
        Check("empty_bag_empty", _emptyBag.Items.Count == 0 && _emptyBag.TotalItems == 0);
        Check("empty_bag_has_room", _emptyBag.MaxItems > 0 && _emptyBag.Items.Count < _emptyBag.MaxItems);
        Check("unstackable_item_staged",
            !target.Stackable && target.Parent == _pack && target.Amount == 1,
            $"stackable={target.Stackable}, parent={ParentRole(target)}, amount={target.Amount}");
        Check("bags_in_backpack", _fullBag.Parent == _pack && _emptyBag.Parent == _pack);
    }

    private static void Stage06()
    {
        var anchor = ParseNewHavenAnchor();
        var map = Map.Trammel;
        var playerSpot = FindArea(map, anchor.X, anchor.Y, 120, -1, -1, 1, 1);
        PreparePlayer(_player, map, playerSpot, 100, 120, 5);
        _player.Skills[SkillName.Healing].Base = 100.0;
        _player.Skills[SkillName.Anatomy].Base = 100.0;
        SetStats(_player, 100, 120, 5);
        _player.Hits = 40;
        _startHits = _player.Hits;

        _bandage = AddItem("last_bandage", new LabBandage(1), _pack);
        _outcome["case"] = new JsonObject
        {
            ["name"] = "The last bandage",
            ["trigger"] = "Double-click the single bandage and target the player's own health bar."
        };

        Check("player_injured", _player.Hits > 0 && _player.Hits < _player.HitsMax,
            $"hits={_player.Hits}, max={_player.HitsMax}");
        Check("exactly_one_bandage",
            _bandage.Amount == 1 && _bandage.Parent == _pack && !_bandage.Deleted,
            $"amount={_bandage.Amount}, parent={ParentRole(_bandage)}");
        Check("healing_skill_staged", _player.Skills[SkillName.Healing].Base == 100.0);
        Check("target_request_requires_player_permission", _player.AccessLevel == AccessLevel.Player);
    }

    private static void Stage09()
    {
        // Stage a deterministic one-tile-wide bridge crossing near New Haven so
        // the recorded walk starts east along the deck and the scripted turn
        // north is the first movement request after the direction change.
        var map = Map.Trammel;
        var anchor = ParseNewHavenAnchor();
        var fallback = FindArea(map, anchor.X, anchor.Y, 120, -5, -1, 5, 1);
        PreparePlayer(_player, map, fallback, 100, 100, 25, Direction.East);
        _outcome["case"] = new JsonObject
        {
            ["name"] = "Movement correction on a bridge",
            ["bridge_mode"] = "constructed",
            ["bridge_start"] = LocJson(fallback),
            ["bridge_direction"] = "East",
            ["trigger"] = "Move east, turn north and continue; the first move after the turn is rejected."
        };
        BuildNarrowCrossing(fallback, map);
        Check("bridge_staged", true);
        Check("player_on_bridge", _player.Location == fallback);
        Check("player_can_walk", _player.Map != null && _player.Map != Map.Internal);
    }

    private static void BuildNarrowCrossing(Point3D center, Map map)
    {
        // Two solid side walls create a one-tile-wide crossing on open ground,
        // with bridge deck tiles along the centre line.
        for (var dx = -5; dx <= 5; dx++)
        {
            foreach (var dy in new[] { -1, 1 })
            {
                var wall = new Static(0x85) { Movable = false };
                wall.MoveToWorld(new Point3D(center.X + dx, center.Y + dy, center.Z), map);
            }
        }

        for (var dx = -1; dx <= 1; dx++)
        {
            var bridgeTile = new Static(0x3EA) { Movable = false };
            bridgeTile.MoveToWorld(new Point3D(center.X + dx, center.Y, center.Z), map);
        }
    }

    private static bool TryFindBridge(Map map, out Point3D start, out Direction direction, out List<Point3D> tiles)
    {
        start = default;
        direction = Direction.East;
        tiles = null;

        // Britain's river bridges lie in this band of Trammel.
        const int minX = 1200, maxX = 1800, minY = 1400, maxY = 1900;
        for (var y = minY; y <= maxY; y++)
        {
            for (var x = minX; x <= maxX; x++)
            {
                if (!HasBridgeSurface(map, x, y, out var z))
                {
                    continue;
                }

                // Horizontal run of three bridge tiles.
                if (HasBridgeSurface(map, x + 1, y, out var z1) && z1 == z &&
                    HasBridgeSurface(map, x + 2, y, out var z2) && z2 == z &&
                    TryWalkable(map, x, y, out _) && TryWalkable(map, x + 1, y, out _) &&
                    TryWalkable(map, x + 2, y, out _))
                {
                    start = new Point3D(x, y, z);
                    direction = Direction.East;
                    tiles = new List<Point3D>
                    {
                        new(x, y, z), new(x + 1, y, z), new(x + 2, y, z)
                    };
                    return true;
                }

                // Vertical run of three bridge tiles.
                if (HasBridgeSurface(map, x, y + 1, out var zy1) && zy1 == z &&
                    HasBridgeSurface(map, x, y + 2, out var zy2) && zy2 == z &&
                    TryWalkable(map, x, y, out _) && TryWalkable(map, x, y + 1, out _) &&
                    TryWalkable(map, x, y + 2, out _))
                {
                    start = new Point3D(x, y, z);
                    direction = Direction.South;
                    tiles = new List<Point3D>
                    {
                        new(x, y, z), new(x, y + 1, z), new(x, y + 2, z)
                    };
                    return true;
                }
            }
        }

        return false;
    }

    private static bool HasBridgeSurface(Map map, int x, int y, out int z)
    {
        z = 0;
        foreach (var tile in map.Tiles.GetStaticTiles(x, y))
        {
            var data = TileData.ItemTable[tile.ID & TileData.MaxItemValue];
            if (!data.Bridge)
            {
                continue;
            }

            var surfaceZ = tile.Z + data.CalcHeight;
            if (map.CanFit(x, y, surfaceZ, 16, true, false, true))
            {
                z = surfaceZ;
                return true;
            }
        }

        return false;
    }

    private static void Stage13()
    {
        var anchor = ParseNewHavenAnchor();
        var map = Map.Trammel;
        var playerSpot = FindArea(map, anchor.X, anchor.Y, 120, -2, -1, 2, 1);
        PreparePlayer(_player, map, playerSpot, 100, 100, 25, Direction.East);

        _player.Skills[SkillName.Magery].Base = 100.0;
        SetStats(_player, 100, 100, 25);

        AddItem("spell_scroll", new LabMagicArrowScroll(1), _pack);
        _attacker = SpawnActor(
            "attacker",
            new Point3D(playerSpot.X + 2, playerSpot.Y, playerSpot.Z),
            map,
            () =>
            {
                var zombie = new Zombie { Name = "the scripted attacker" };
                zombie.SetStr(60);
                zombie.SetDex(40);
                zombie.SetInt(30);
                zombie.SetHits(40);
                zombie.SetStam(40);
                zombie.SetMana(0);
                return zombie;
            }
        );
        var healerDirection = Direction.East;
        var healerSpot = FindCardinalSpot(map, playerSpot, 5, out healerDirection) ??
                         FindRingSpot(map, playerSpot, 5, 8);
        _healer = SpawnActor(
            "healer",
            healerSpot,
            map,
            () =>
            {
                var healer = new LabHealer { Name = "the healer", Hue = 0x83EA };
                healer.SetStr(350);
                healer.SetDex(125);
                healer.SetInt(250);
                healer.SetHits(400);
                healer.SetStam(125);
                healer.SetMana(250);
                return healer;
            }
        );

        _outcome["case"] = new JsonObject
        {
            ["name"] = "Death with an active spell cursor",
            ["attacker_start"] = _attacker == null ? null : LocJson(_attacker.Location),
            ["healer_start"] = _healer == null ? null : LocJson(_healer.Location),
            ["healer_direction"] = healerDirection.ToString(),
            ["trigger"] = "Use the Magic Arrow scroll; when the server observes an active spell target cursor, the attacker deals lethal damage."
        };

        Check("spell_scroll_staged", _items.TryGetValue("spell_scroll", out var scroll) && scroll.Parent == _pack && !scroll.Deleted);
        Check("attacker_adjacent", _attacker != null && Math.Abs(_attacker.X - _player.X) <= 2 && Math.Abs(_attacker.Y - _player.Y) <= 2);
        Check("healer_in_range", _healer != null && _healer.InRange(_player, 8) && _healer.Alive);
        Check("healer_outside_offer_range", _healer != null && !_healer.InRange(_player, 4));
        Check("healer_frozen", _healer != null && _healer.Frozen);
        Check("player_adult", !_player.Young);
        Check("player_has_mana", _player.Mana >= 4);
    }

    private static Point3D? FindCardinalSpot(Map map, Point3D origin, int distance, out Direction direction)
    {
        foreach (var candidate in new[] { Direction.West, Direction.South, Direction.North, Direction.East })
        {
            direction = candidate;
            var dx = candidate switch { Direction.East => 1, Direction.West => -1, _ => 0 };
            var dy = candidate switch { Direction.South => 1, Direction.North => -1, _ => 0 };
            var clear = true;
            Point3D destination = default;
            for (var step = 1; step <= distance && clear; step++)
            {
                var x = origin.X + dx * step;
                var y = origin.Y + dy * step;
                if (!TryWalkable(map, x, y, out var spot) || spot.Z != origin.Z)
                {
                    clear = false;
                }
                else if (step == distance)
                {
                    destination = spot;
                }
            }
            if (clear)
            {
                return destination;
            }
        }
        direction = Direction.East;
        return null;
    }

    private static void Stage21()
    {
        var map = Map.Trammel;
        if (!TryFindTreasureSite(map, out var site, out var playerSpot))
        {
            var anchor = ParseNewHavenAnchor();
            var fallback = FindArea(map, anchor.X, anchor.Y, 120, -2, -2, 2, 2);
            PreparePlayer(_player, map, fallback, 100, 100, 25);
            Block("treasure_site_not_found", "No valid Trammel treasure.cfg dig site with clear nearby standing spot was found");
            return;
        }

        PreparePlayer(_player, map, playerSpot, 100, 100, 25, _player.GetDirectionTo(site));
        _player.Skills[SkillName.Cartography].Base = 100.0;
        _player.Skills[SkillName.Mining].Base = 100.0;
        SetStats(_player, 100, 100, 25);

        _digSite = site;
        _treasureMap = new LabTreasureMap(2, map)
        {
            ChestMap = map,
            ChestLocation = new Point2D(site.X, site.Y),
            Bounds = new Rectangle2D(Math.Max(0, site.X - 300), Math.Max(0, site.Y - 300), 600, 600),
            Decoder = _player,
            Completed = false
        };
        AddItem("treasure_map", _treasureMap, _pack);
        AddItem("shovel", new Shovel(50), _pack);

        _outcome["case"] = new JsonObject
        {
            ["name"] = "A treasure chest rises through the ground",
            ["dig_site"] = LocJson(site),
            ["map_level"] = _treasureMap.Level,
            ["trigger"] = "Use the decoded map's Dig action and target the dig site; the server observes the chest rising to surface Z."
        };

        Check("treasure_map_decoded", _treasureMap.Decoder == _player && _treasureMap.Level == 2);
        Check("treasure_map_in_backpack", _treasureMap.Parent == _pack && !_treasureMap.Completed);
        Check("shovel_in_backpack", _items.TryGetValue("shovel", out var shovel) && shovel.Parent == _pack);
        Check("dig_site_clear", map.CanFit(site.X, site.Y, site.Z, 16, true, true, true));
        Check("player_not_on_chest", _player.X != site.X || _player.Y != site.Y);
        Check("player_near_dig_site", _player.InRange(new Point3D(site.X, site.Y, site.Z), 4));
    }

    private static bool TryFindTreasureSite(Map map, out Point3D site, out Point3D playerSpot)
    {
        site = default;
        playerSpot = default;
        var path = Path.Combine(Core.BaseDirectory, "Data/treasure.cfg");
        if (!File.Exists(path))
        {
            return false;
        }

        foreach (var line in File.ReadLines(path))
        {
            var parts = line.Split(' ', StringSplitOptions.RemoveEmptyEntries);
            if (parts.Length < 2 || !int.TryParse(parts[0], out var x) || !int.TryParse(parts[1], out var y))
            {
                continue;
            }

            var z = map.GetAverageZ(x, y);
            if (!map.CanFit(x, y, z, 16, true, true, true))
            {
                continue;
            }

            // Prefer a site whose immediate surroundings have no static sprites
            // that could intercept the player's dig-site ground click.
            var clear = true;
            for (var sx = -1; sx <= 1 && clear; sx++)
            {
                for (var sy = -1; sy <= 1 && clear; sy++)
                {
                    foreach (var staticTile in map.Tiles.GetStaticTiles(x + sx, y + sy))
                    {
                        clear = false;
                        break;
                    }
                }
            }
            if (!clear)
            {
                continue;
            }

            site = new Point3D(x, y, z);
            for (var distance = 2; distance <= 4; distance++)
            {
                for (var dx = -distance; dx <= distance; dx++)
                {
                    for (var dy = -distance; dy <= distance; dy++)
                    {
                        if (Math.Max(Math.Abs(dx), Math.Abs(dy)) != distance)
                        {
                            continue;
                        }

                        var px = x + dx;
                        var py = y + dy;
                        if (!TryWalkable(map, px, py, out var spot) || spot.Z != z)
                        {
                            continue;
                        }

                        if (spot.X != x || spot.Y != y)
                        {
                            playerSpot = spot;
                            return true;
                        }
                    }
                }
            }
        }

        return false;
    }

    private static void WatchTick()
    {
        if (!_enabled || _player == null || _blocked)
        {
            return;
        }

        switch (_setupId)
        {
            case "06":
                Watch06();
                break;
            case "13":
                Watch13();
                break;
            case "21":
                Watch21();
                break;
        }
    }

    private static void Watch06()
    {
        if (_bandage != null && (_bandage.Deleted || _bandage.Amount <= 0) && !_fired.Contains("bandage_consumed"))
        {
            FireTrigger(
                "bandage_consumed",
                new JsonObject
                {
                    ["bandage_serial"] = _bandage.Serial.Value,
                    ["amount"] = _bandage.Deleted ? 0 : _bandage.Amount,
                    ["deleted"] = _bandage.Deleted
                }
            );
        }

        if (_fired.Contains("bandage_target_requested") && _fired.Contains("bandage_consumed") &&
            _player.Hits > _startHits && !_fired.Contains("heal_applied"))
        {
            FireTrigger(
                "heal_applied",
                new JsonObject
                {
                    ["hits_before"] = _startHits,
                    ["hits_after"] = _player.Hits,
                    ["max_hits"] = _player.HitsMax
                }
            );
        }
    }

    private static void Watch13()
    {
        if (!_sawDeath && _player.Alive && _player.Target != null && !_fired.Contains("spell_cursor_active"))
        {
            FireTrigger(
                "spell_cursor_active",
                new JsonObject
                {
                    ["target_type"] = _player.Target.GetType().Name,
                    ["target_id"] = _player.Target.TargetID,
                    ["hits"] = _player.Hits,
                    ["attacker_serial"] = _attacker?.Serial.Value ?? 0
                }
            );

            if (_attacker != null && !_attacker.Deleted)
            {
                _attacker.Frozen = false;
                var hitsBefore = _player.Hits;
                _player.Damage(_player.Hits + 50, _attacker);
                _attacker.Frozen = true;
                _sawDeath = true;
                FireTrigger(
                    "lethal_damage",
                    new JsonObject
                    {
                        ["attacker_serial"] = _attacker.Serial.Value,
                        ["hits_before"] = hitsBefore,
                        ["hits_after"] = _player.Hits,
                        ["alive"] = _player.Alive,
                        ["body"] = _player.Body.BodyID,
                        ["target_active"] = _player.Target != null,
                        ["location"] = LocJson(_player.Location)
                    }
                );
            }
        }

        if (!_sawDeath && !_player.Alive)
        {
            _sawDeath = true;
        }

        if (_sawDeath && !_player.Alive && !_fired.Contains("death_state_entered"))
        {
            FireTrigger(
                "death_state_entered",
                new JsonObject
                {
                    ["hits"] = _player.Hits,
                    ["max_hits"] = _player.HitsMax,
                    ["body"] = _player.Body.BodyID,
                    ["alive"] = _player.Alive,
                    ["target_active"] = _player.Target != null
                }
            );
        }

        if (_sawDeath && _player.Alive && !_fired.Contains("resurrected"))
        {
            FireTrigger(
                "resurrected",
                new JsonObject
                {
                    ["hits"] = _player.Hits,
                    ["max_hits"] = _player.HitsMax,
                    ["body"] = _player.Body.BodyID,
                    ["alive"] = _player.Alive,
                    ["target_active"] = _player.Target != null,
                    ["location"] = LocJson(_player.Location),
                    ["healer_serial"] = _healer?.Serial.Value ?? 0
                }
            );
        }
    }

    private static void Watch21()
    {
        if (_treasureMap == null)
        {
            return;
        }

        if (!_treasureMap.Completed && _player.Target != null &&
            _player.Target.GetType().Name == "DigTarget" && !_fired.Contains("dig_target_requested"))
        {
            FireTrigger(
                "dig_target_requested",
                new JsonObject
                {
                    ["target_type"] = _player.Target.GetType().Name,
                    ["target_id"] = _player.Target.TargetID,
                    ["map_serial"] = _treasureMap.Serial.Value,
                    ["player_location"] = LocJson(_player.Location),
                    ["dig_site"] = LocJson(_digSite)
                }
            );
        }

        if (_chest == null || _chest.Deleted)
        {
            foreach (var chest in _map.GetItemsInRange<TreasureMapChest>(new Point3D(_digSite.X, _digSite.Y, 0), 2))
            {
                if (!chest.Deleted)
                {
                    _chest = chest;
                    break;
                }
            }
        }

        if (_chest != null && !_chest.Deleted)
        {
            if (!_fired.Contains("chest_rising_started"))
            {
                FireTrigger(
                    "chest_rising_started",
                    new JsonObject
                    {
                        ["chest_serial"] = _chest.Serial.Value,
                        ["chest_z"] = _chest.Z,
                        ["dig_site"] = LocJson(_digSite),
                        ["location"] = LocJson(_chest.Location),
                        ["item_id"] = _chest.ItemID,
                        ["surface_z"] = _digSite.Z
                    }
                );
            }

            if (_chestZs.Count == 0 || _chestZs[^1] != _chest.Z)
            {
                _chestZs.Add(_chest.Z);
            }

            var surfaced = _chest.Z >= _digSite.Z;
            if (surfaced && !_fired.Contains("chest_risen"))
            {
                FireTrigger(
                    "chest_risen",
                    new JsonObject
                    {
                        ["chest_serial"] = _chest.Serial.Value,
                        ["chest_z"] = _chest.Z,
                        ["dig_site"] = LocJson(_digSite),
                        ["location"] = LocJson(_chest.Location),
                        ["item_id"] = _chest.ItemID,
                        ["map_serial"] = _treasureMap.Serial.Value,
                        ["map_completed"] = _treasureMap.Completed,
                        ["chest_z_samples"] = StringArray(_chestZs.Select(z => z.ToString()))
                    }
                );
            }

            if (surfaced && !_fired.Contains("guardians_spawned"))
            {
                var guardians = new List<BaseCreature>();
                foreach (var mobile in _map.GetMobilesInRange<BaseCreature>(_digSite, 6))
                {
                    if (mobile != null && !mobile.Deleted && mobile.Alive)
                    {
                        guardians.Add(mobile);
                    }
                }
                guardians.Sort((a, b) => a.Serial.Value.CompareTo(b.Serial.Value));
                if (guardians.Count > 0)
                {
                    var serials = new JsonArray();
                    var types = new JsonArray();
                    foreach (var guardian in guardians)
                    {
                        serials.Add(guardian.Serial.Value);
                        types.Add(guardian.GetType().Name);
                    }
                    FireTrigger(
                        "guardians_spawned",
                        new JsonObject
                        {
                            ["chest_serial"] = _chest.Serial.Value,
                            ["count"] = guardians.Count,
                            ["serials"] = serials,
                            ["types"] = types,
                            ["dig_site"] = LocJson(_digSite)
                        }
                    );
                }
            }
        }
    }

    private sealed class LabWatcher : Timer
    {
        public LabWatcher() : base(TimeSpan.FromMilliseconds(50), TimeSpan.FromMilliseconds(50))
        {
        }

        protected override void OnTick() => WatchTick();
    }

    public static void NotifySheepStatsQuery(LabSheep sheep, Mobile from)
    {
        if (!_enabled || _setupId != "01" || _blocked || from != _player || _player == null || _sheepA == null)
        {
            return;
        }

        if (sheep != _sheepA && sheep != _sheepB)
        {
            return;
        }

        // ClassicUO requests every new mobile's status on world entry. The
        // health-bar drag issues a second status query after that initial copy.
        _statsQueries.TryGetValue(sheep.Serial.Value, out var queryCount);
        queryCount++;
        _statsQueries[sheep.Serial.Value] = queryCount;

        if (sheep == _sheepA && queryCount >= 2 && !_fired.Contains("bar_requested"))
        {
            FireTrigger(
                "bar_requested",
                new JsonObject
                {
                    ["sheep_serial"] = sheep.Serial.Value,
                    ["hits"] = sheep.Hits,
                    ["max_hits"] = sheep.HitsMax
                }
            );

            var locationA = _sheepA.Location;
            var locationB = _sheepB.Location;
            _sheepA.MoveToWorld(locationB, _map);
            _sheepB.MoveToWorld(locationA, _map);
            _sheepA.Damage(5, _player);

            FireTrigger(
                "sheep_crossed",
                new JsonObject
                {
                    ["sheep_a_serial"] = _sheepA.Serial.Value,
                    ["sheep_b_serial"] = _sheepB.Serial.Value,
                    ["sheep_a_location"] = LocJson(_sheepA.Location),
                    ["sheep_b_location"] = LocJson(_sheepB.Location),
                    ["sheep_a_hits"] = _sheepA.Hits,
                    ["sheep_b_hits"] = _sheepB.Hits
                }
            );
        }
    }

    public static void NotifyBagDrop(LabBag bag, Mobile from, Item dropped, bool accepted)
    {
        if (!_enabled || _setupId != "02" || _blocked || from != _player || dropped == null)
        {
            return;
        }

        if (!_items.TryGetValue("unstackable_item", out var target) || dropped != target)
        {
            return;
        }

        if (bag == _fullBag)
        {
            if (!accepted)
            {
                FireTrigger(
                    "full_bag_rejected",
                    new JsonObject
                    {
                        ["bag_serial"] = bag.Serial.Value,
                        ["item_serial"] = dropped.Serial.Value,
                        ["bag_items"] = bag.Items.Count,
                        ["bag_max_items"] = bag.MaxItems
                    }
                );
            }
        }
        else if (bag == _emptyBag && accepted)
        {
            FireTrigger(
                "empty_bag_drop",
                new JsonObject
                {
                    ["bag_serial"] = bag.Serial.Value,
                    ["item_serial"] = dropped.Serial.Value,
                    ["item_parent_role"] = ParentRole(dropped),
                    ["bag_items"] = bag.Items.Count
                }
            );
        }
    }

    public static void NotifyBandageUsed(LabBandage bandage, Mobile from)
    {
        if (!_enabled || _setupId != "06" || _blocked || bandage != _bandage || from != _player)
        {
            return;
        }

        FireTrigger(
            "bandage_target_requested",
            new JsonObject
            {
                ["bandage_serial"] = bandage.Serial.Value,
                ["target_active"] = from.Target != null,
                ["hits"] = from.Hits,
                ["max_hits"] = from.HitsMax
            }
        );
    }

    public static void NotifyResurrectionOffered(BaseHealer healer, Mobile from)
    {
        if (!_enabled || _setupId != "13" || _blocked || from != _player || healer != _healer)
        {
            return;
        }

        FireTrigger(
            "resurrection_offered",
            new JsonObject
            {
                ["healer_serial"] = healer.Serial.Value,
                ["player_serial"] = from.Serial.Value,
                ["player_alive"] = from.Alive,
                ["player_hits"] = from.Hits,
                ["player_body"] = from.Body.BodyID,
                ["player_location"] = LocJson(from.Location),
                ["healer_location"] = LocJson(healer.Location)
            }
        );
    }
}

public partial class LabSheep : Sheep
{
    [Constructible]
    public LabSheep()
    {
    }

    public override void OnStatsQuery(Mobile from)
    {
        base.OnStatsQuery(from);
        LabSetup.NotifySheepStatsQuery(this, from);
    }
}

public partial class LabBag : Bag
{
    [Constructible]
    public LabBag()
    {
    }

    public override bool TryDropItem(Mobile from, Item dropped, bool sendFullMessage)
    {
        var accepted = base.TryDropItem(from, dropped, sendFullMessage);
        LabSetup.NotifyBagDrop(this, from, dropped, accepted);
        return accepted;
    }

    public override bool OnDragDropInto(Mobile from, Item item, Point3D p)
    {
        var accepted = base.OnDragDropInto(from, item, p);
        LabSetup.NotifyBagDrop(this, from, item, accepted);
        return accepted;
    }
}

public partial class LabBandage : Bandage
{
    [Constructible]
    public LabBandage(int amount = 1) : base(amount)
    {
    }

    public override void OnDoubleClick(Mobile from)
    {
        base.OnDoubleClick(from);
        LabSetup.NotifyBandageUsed(this, from);
    }
}

public partial class LabMagicArrowScroll : MagicArrowScroll
{
    [Constructible]
    public LabMagicArrowScroll(int amount = 1) : base(amount)
    {
    }
}

public partial class LabTreasureMap : TreasureMap
{
    [Constructible]
    public LabTreasureMap(int level, Map map) : base(level, map)
    {
    }
}

public partial class LabHealer : Healer
{
    [Constructible]
    public LabHealer()
    {
    }

    public override void OfferResurrection(Mobile m)
    {
        base.OfferResurrection(m);
        LabSetup.NotifyResurrectionOffered(this, m);
    }
}
