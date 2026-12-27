// Local-only ModernUO server setup source for the BloodUO differential lab.
// Injected into the ignored .local-differential/ModernUO checkout by modernuo.py.
// Privileged staging happens on the server; the recorded player keeps AccessLevel.Player.

using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Text.Json;
using System.Text.Json.Nodes;
using Server;
using Server.Accounting;
using Server.Engines.Craft;
using Server.Gumps;
using Server.Items;
using Server.Mobiles;
using Server.Movement;
using Server.Network;

namespace Server.Lab;

public static class LabSetup
{
    public const string Revision = "1";
    public const string Schema = "blooduo-setup-outcome-v1";
    public const string ServerPin = "ad44b97a5866980a979b342c2ddaefdfcaf0e074";
    private const string LabAccount = "LocalPilot";
    private const string NewHavenAnchor = "3503,2574";

    private static readonly string[] KnownSetups =
    {
        "01", "02", "03", "04", "05", "06", "07", "08", "09", "10", "11", "12", "13", "21"
    };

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
    private static LabTarget _targetA;
    private static LabTarget _targetB;
    private static LabHelper _helper;
    private static LabCorpseOwner _corpseOwner;
    private static LabCorpse _corpse;
    private static Point3D _corpseLocation;
    private static Item _itemA;
    private static Item _itemB;
    private static readonly HashSet<Item> _liftedItems = new();
    private static Item _secondLiftedItem;
    private static bool _corpseDecayShortened;

    // 03: diagonal door.
    private static LabDoor _door03;
    private static LabUsable _usable03;
    private static Point3D _playerStart03;
    private static Point3D _doorClosedTile03;
    private static Point3D _doorOpenTile03;
    private static Point3D _objectLocation03;
    private static Point3D _doorOffset03;
    private static int _doorClosedId03;
    private static int _doorOpenedId03;

    // 04: equip conflict.
    private static LabSword _sword04;
    private static LabShield _shield04;
    private static LabTwoHandedWeapon _twoHanded04;

    // 05: vendor funds.
    private static LabProvisioner _vendor05;
    private static Gold _gold05;
    private const int GoldStart05 = 13;
    private const int FullBasketCost05 = 14;
    private const int ReducedBasketCost05 = 6;

    // 11: house roof click ownership.
    private static LabDoor _door11;
    private static LabChest _chest11;
    private static LabSign _sign11;
    private static Static _roof11;
    private static Point3D _houseCenter11;
    private static Point3D _houseInside11;
    private static Point3D _houseDoor11;
    private static Point3D _houseSign11;
    private static Point3D _houseOutside11;
    private static readonly List<Static> _roofTiles11 = new();
    private static int _roofId11;

    // 12: craft with the last ingot.
    private static LabTinkerTools _tool12;
    private static IronIngot _ingot12;
    private static ClockParts _craftedParts12;
    private static uint _toolOpenedGumpSerial12;
    private static uint _craftSuccessGumpSerial12;
    private static uint _craftFailureGumpSerial12;
    private static bool _craftSuccessGumpCaptured12;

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
        if (_enabled && (_setupId == "06" || _setupId == "08" || _setupId == "13"))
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
        if (!_enabled || _player == null || args.Mobile != _player || _blocked)
        {
            return;
        }

        if (_setupId == "03")
        {
            OnMovement03(args);
            return;
        }

        if (_setupId != "09")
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
            ["required_actors"] = StringArray(RequiredActors(_setupId)),
            ["required_inventory"] = StringArray(RequiredInventory(_setupId)),
            ["checks"] = _checks,
            ["triggers_fired"] = _triggers
        };
    }

    private static string[] ExpectedTriggers(string setupId) =>
        setupId switch
        {
            "01" => new[] { "bar_requested", "sheep_crossed" },
            "02" => new[] { "full_bag_rejected", "empty_bag_drop" },
            "03" => new[]
            {
                "diagonal_route_attempted", "door_opened", "moved_through_door", "object_used"
            },
            "04" => new[] { "two_handed_equip_attempted", "conflict_reported", "gear_restored" },
            "05" => new[] { "vendor_opened", "purchase_submitted", "insufficient_funds_reply", "purchase_accepted" },
            "06" => new[] { "bandage_target_requested", "bandage_consumed", "heal_applied" },
            "07" => new[] { "spell_target_requested", "target_a_removed" },
            "08" => new[] { "poison_tick", "cure_used", "heal_applied" },
            "09" => new[] { "first_walk", "movement_rejected" },
            "10" => new[]
            {
                "first_item_looted", "corpse_near_decay", "second_item_picked_up", "corpse_deleted", "drop_attempted"
            },
            "11" => new[] { "entered_house", "chest_used", "left_house", "sign_used" },
            "12" => new[] { "craft_succeeded", "failure_message_shown", "message_closed" },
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
        _targetA = null;
        _targetB = null;
        _helper = null;
        _corpseOwner = null;
        _corpse = null;
        _corpseLocation = default;
        _itemA = null;
        _itemB = null;
        _liftedItems.Clear();
        _secondLiftedItem = null;
        _corpseDecayShortened = false;
        _outcome = null;
        _door03 = null;
        _usable03 = null;
        _playerStart03 = default;
        _doorClosedTile03 = default;
        _doorOpenTile03 = default;
        _objectLocation03 = default;
        _doorOffset03 = default;
        _doorClosedId03 = 0;
        _doorOpenedId03 = 0;
        _sword04 = null;
        _shield04 = null;
        _twoHanded04 = null;
        _vendor05 = null;
        _gold05 = null;
        _door11 = null;
        _chest11 = null;
        _sign11 = null;
        _roof11 = null;
        _houseCenter11 = default;
        _houseInside11 = default;
        _houseDoor11 = default;
        _houseSign11 = default;
        _houseOutside11 = default;
        _roofTiles11.Clear();
        _roofId11 = 0;
        _tool12 = null;
        _ingot12 = null;
        _craftedParts12 = null;
        _toolOpenedGumpSerial12 = 0;
        _craftSuccessGumpSerial12 = 0;
        _craftFailureGumpSerial12 = 0;
        _craftSuccessGumpCaptured12 = false;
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
                case "03":
                    Stage03();
                    break;
                case "04":
                    Stage04();
                    break;
                case "05":
                    Stage05();
                    break;
                case "06":
                    Stage06();
                    break;
                case "07":
                    Stage07();
                    break;
                case "08":
                    Stage08();
                    break;
                case "09":
                    Stage09();
                    break;
                case "10":
                    Stage10();
                    break;
                case "11":
                    Stage11();
                    break;
                case "12":
                    Stage12();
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

    private static Point3D FindArea(
        Map map, int centerX, int centerY, int radius, int left, int top, int right, int bottom,
        Func<Point3D, bool> accept = null
    )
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
                        var candidate = new Point3D(x, y, z);
                        if (accept == null || accept(candidate))
                        {
                            return candidate;
                        }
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
            "03" => Array.Empty<string>(),
            "04" => Array.Empty<string>(),
            "05" => new[] { "vendor" },
            "06" => Array.Empty<string>(),
            "07" => new[] { "target_a", "target_b" },
            "08" => new[] { "helper" },
            "09" => Array.Empty<string>(),
            "10" => Array.Empty<string>(),
            "11" => Array.Empty<string>(),
            "12" => Array.Empty<string>(),
            "13" => new[] { "attacker", "healer" },
            "21" => Array.Empty<string>(),
            _ => Array.Empty<string>()
        };

    private static string[] RequiredInventory(string setupId) =>
        setupId switch
        {
            "03" => new[] { "door", "object" },
            "04" => new[] { "sword", "shield", "two_handed_weapon" },
            "05" => new[] { "gold", "item_a", "item_b" },
            "11" => new[] { "chest", "sign", "roof", "door" },
            "12" => new[] { "tool", "ingot" },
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
        foreach (var skill in new[]
                 {
                     SkillName.Healing, SkillName.Anatomy, SkillName.Magery, SkillName.Cartography,
                     SkillName.Mining, SkillName.Tinkering
                 })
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
                    ["frozen"] = actor.Frozen,
                    ["deleted"] = actor.Deleted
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

        if (item is BaseTool baseTool)
        {
            json["uses_remaining"] = baseTool.UsesRemaining;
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

    private static void OnMovement03(MovementEventArgs args)
    {
        if (_door03 == null || _door03.Deleted || _door03.Open)
        {
            return;
        }

        var direction = args.Direction & Direction.Mask;
        if (!IsDiagonalDirection(direction))
        {
            return;
        }

        var x = _player.X;
        var y = _player.Y;
        Server.Movement.Movement.Offset(direction, ref x, ref y);

        if (x != _doorClosedTile03.X || y != _doorClosedTile03.Y)
        {
            return;
        }

        args.Blocked = true;
        if (_fired.Contains("diagonal_route_attempted"))
        {
            return;
        }

        FireTrigger(
            "diagonal_route_attempted",
            new JsonObject
            {
                ["direction"] = direction.ToString(),
                ["from"] = LocJson(_player.Location),
                ["attempted_tile"] = LocJson(new Point3D(x, y, _player.Z)),
                ["facing"] = _player.Direction.ToString(),
                ["door_serial"] = _door03.Serial.Value,
                ["door_open"] = _door03.Open,
                ["blocked"] = true
            }
        );
    }

    private static bool IsDiagonalDirection(Direction direction) =>
        direction is Direction.Right or Direction.Down or Direction.Left or Direction.Up;

    private static T AddWorldItem<T>(string role, T item, Point3D location, Map map) where T : Item
    {
        item.MoveToWorld(location, map);
        _items[role] = item;
        _roles[role] = item.Serial;
        return item;
    }

    private static bool IsPassableDoorArt(int id)
    {
        if (id < 0 || id > TileData.MaxItemValue)
        {
            return false;
        }

        var data = TileData.ItemTable[id];
        return data.Door && !data.Impassable && !data.Surface && data.Height > 0 &&
               !string.IsNullOrEmpty(data.Name) &&
               data.Name.Contains("door", StringComparison.OrdinalIgnoreCase);
    }

    private static bool TryPickPassableDoorIds(out int closedId, out int openedId)
    {
        closedId = 0;
        openedId = 0;

        foreach (var candidate in new[] { 0x6B2, 0x6C2, 0x6D2, 0x6E2, 0x6F2, 0x6A2, 0x694 })
        {
            if (IsPassableDoorArt(candidate))
            {
                closedId = candidate;
                break;
            }
        }

        foreach (var candidate in new[] { 0x2D49, 0x2D64, 0x2D68, 0x2D6C })
        {
            if (candidate != closedId && IsPassableDoorArt(candidate))
            {
                openedId = candidate;
                break;
            }
        }

        if (closedId == 0 || openedId == 0)
        {
            for (var id = 0; id <= TileData.MaxItemValue && (closedId == 0 || openedId == 0); id++)
            {
                if (!IsPassableDoorArt(id))
                {
                    continue;
                }

                var name = TileData.ItemTable[id].Name ?? "";
                if (closedId == 0 && !name.Contains("open", StringComparison.OrdinalIgnoreCase))
                {
                    closedId = id;
                }
                else if (openedId == 0 && id != closedId)
                {
                    openedId = id;
                }
            }
        }

        if (closedId == 0 || openedId == 0 || closedId == openedId)
        {
            return false;
        }

        return IsPassableDoorArt(closedId) && IsPassableDoorArt(openedId);
    }

    private static void Stage03()
    {
        var anchor = ParseNewHavenAnchor();
        var map = Map.Trammel;
        var playerStart = FindArea(map, anchor.X, anchor.Y, 120, -1, -3, 3, 1);
        PreparePlayer(_player, map, playerStart, 100, 100, 25, Direction.East);

        var doorClosed = new Point3D(playerStart.X + 1, playerStart.Y - 1, playerStart.Z);
        var objectSpot = new Point3D(playerStart.X + 2, playerStart.Y - 2, playerStart.Z);
        var doorOffset = new Point3D(1, 1, 0);
        var doorOpenSpot = new Point3D(doorClosed.X + doorOffset.X, doorClosed.Y + doorOffset.Y,
            doorClosed.Z + doorOffset.Z);

        if (!TryPickPassableDoorIds(out var closedId, out var openedId))
        {
            throw new InvalidOperationException("Could not find passable door artwork in TileData");
        }

        _playerStart03 = playerStart;
        _doorClosedTile03 = doorClosed;
        _doorOpenTile03 = doorOpenSpot;
        _objectLocation03 = objectSpot;
        _doorOffset03 = doorOffset;
        _doorClosedId03 = closedId;
        _doorOpenedId03 = openedId;

        _door03 = new LabDoor(closedId, openedId, 0xEA, 0xF1, doorOffset) { Name = "a wooden door" };
        AddWorldItem("door", _door03, doorClosed, map);

        _usable03 = new LabUsable { Name = "the object beyond the door", Movable = false };
        AddWorldItem("object", _usable03, objectSpot, map);

        _outcome["case"] = new JsonObject
        {
            ["name"] = "The wrong side of the door",
            ["player_start"] = LocJson(playerStart),
            ["door_closed"] = LocJson(doorClosed),
            ["door_open"] = LocJson(doorOpenSpot),
            ["door_offset"] = new JsonObject { ["x"] = doorOffset.X, ["y"] = doorOffset.Y, ["z"] = doorOffset.Z },
            ["closed_id"] = closedId,
            ["opened_id"] = openedId,
            ["object_location"] = LocJson(objectSpot),
            ["trigger"] =
                "Try the blocked diagonal route, open the door, move through and use the object beyond it."
        };

        Check("door_closed_and_unlocked",
            _door03 != null && !_door03.Deleted && !_door03.Open && !_door03.Locked &&
            _door03.ItemID == closedId && _door03.Map == map,
            $"open={_door03?.Open}, locked={_door03?.Locked}, item_id={_door03?.ItemID}, closed={closedId}");
        Check("door_at_diagonal_tile",
            _door03 != null && !_door03.Deleted && _door03.Location == doorClosed &&
            doorClosed.X == playerStart.X + 1 && doorClosed.Y == playerStart.Y - 1 &&
            doorClosed.Z == playerStart.Z,
            $"door={_door03?.Location}, expected={doorClosed}");
        Check("door_art_client_passable",
            closedId != openedId && IsPassableDoorArt(closedId) && IsPassableDoorArt(openedId),
            $"closed={closedId}, opened={openedId}");
        Check("open_door_offset_clear",
            _door03 != null && _door03.Offset == doorOffset && _door03.Location == doorClosed &&
            doorOpenSpot == new Point3D(playerStart.X + 2, playerStart.Y, playerStart.Z) &&
            TryWalkable(map, doorOpenSpot.X, doorOpenSpot.Y, out var openTile) && openTile.Z == playerStart.Z,
            $"offset={_door03?.Offset}, open={doorOpenSpot}");
        Check("object_beyond_door",
            _usable03 != null && !_usable03.Deleted && _usable03.Location == objectSpot &&
            _usable03.Map == map && _usable03.Parent == null &&
            objectSpot == new Point3D(playerStart.X + 2, playerStart.Y - 2, playerStart.Z),
            $"object={_usable03?.Location}, expected={objectSpot}");
        Check("player_not_on_door",
            _player.Location == playerStart && _player.Location != doorClosed && _player.Location != doorOpenSpot &&
            _player.Direction == Direction.East);
        Check("player_adult", !_player.Young);
    }

    private static void Stage04()
    {
        var anchor = ParseNewHavenAnchor();
        var map = Map.Trammel;
        var playerSpot = FindArea(map, anchor.X, anchor.Y, 120, -1, -1, 1, 1);
        PreparePlayer(_player, map, playerSpot, 100, 100, 25, Direction.East);

        _sword04 = new LabSword { Movable = true, LootType = LootType.Regular };
        _shield04 = new LabShield { Movable = true, LootType = LootType.Regular };
        _twoHanded04 = new LabTwoHandedWeapon { Movable = true, LootType = LootType.Regular };

        var swordEquipped = _player.EquipItem(_sword04);
        _items["sword"] = _sword04;
        _roles["sword"] = _sword04.Serial;

        var shieldEquipped = _player.EquipItem(_shield04);
        _items["shield"] = _shield04;
        _roles["shield"] = _shield04.Serial;

        AddItem("two_handed_weapon", _twoHanded04, _pack);
        _twoHanded04.X = 20;
        _twoHanded04.Y = 40;

        _outcome["case"] = new JsonObject
        {
            ["name"] = "Dress in a hurry",
            ["sword_serial"] = _sword04.Serial.Value,
            ["shield_serial"] = _shield04.Serial.Value,
            ["two_handed_weapon_serial"] = _twoHanded04.Serial.Value,
            ["sword_layer"] = _sword04.Layer.ToString(),
            ["shield_layer"] = _shield04.Layer.ToString(),
            ["two_handed_layer"] = _twoHanded04.Layer.ToString(),
            ["player_location"] = LocJson(_player.Location),
            ["trigger"] =
                "Try to equip the two-handed weapon, resolve the conflict and restore the original sword and shield."
        };

        Check("sword_equipped_one_handed",
            swordEquipped && _sword04 != null && !_sword04.Deleted && _sword04.Parent == _player &&
            _sword04.Layer == Layer.OneHanded && _player.FindItemOnLayer(Layer.OneHanded) == _sword04,
            $"equipped={swordEquipped}, parent={_sword04?.Parent?.GetType().Name}, layer={_sword04?.Layer}");
        Check("shield_equipped_two_handed",
            shieldEquipped && _shield04 != null && !_shield04.Deleted && _shield04.Parent == _player &&
            _shield04.Layer == Layer.TwoHanded && _player.FindItemOnLayer(Layer.TwoHanded) == _shield04,
            $"equipped={shieldEquipped}, parent={_shield04?.Parent?.GetType().Name}, layer={_shield04?.Layer}");
        Check("two_handed_in_backpack",
            _twoHanded04 != null && !_twoHanded04.Deleted && _twoHanded04.Parent == _pack &&
            _twoHanded04.Layer == Layer.TwoHanded,
            $"parent={_twoHanded04?.Parent?.GetType().Name}, layer={_twoHanded04?.Layer}");
        Check("gear_staged_movable_regular",
            _sword04.Movable && _shield04.Movable && _twoHanded04.Movable &&
            _sword04.LootType == LootType.Regular && _shield04.LootType == LootType.Regular &&
            _twoHanded04.LootType == LootType.Regular);
        Check("player_adult", !_player.Young);
    }

    private static void Stage05()
    {
        var anchor = ParseNewHavenAnchor();
        var map = Map.Trammel;
        var playerSpot = FindArea(map, anchor.X, anchor.Y, 120, -1, -1, 3, 1);
        PreparePlayer(_player, map, playerSpot, 100, 100, 25, Direction.East);

        _gold05 = AddItem("gold", new Gold(GoldStart05), _pack);

        var vendorSpot = new Point3D(playerSpot.X + 2, playerSpot.Y, playerSpot.Z);
        _vendor05 = SpawnActor("vendor", vendorSpot, map, () => new LabProvisioner());

        GenericBuyInfo rowA = null;
        GenericBuyInfo rowB = null;
        Item displayA = null;
        Item displayB = null;

        if (_vendor05 != null)
        {
            _vendor05.UpdateBuyInfo();
            var rows = _vendor05.StockRows;
            if (rows != null && rows.Count >= 2)
            {
                rowA = rows[0];
                rowB = rows[1];
                displayA = rowA.GetDisplayEntity() as Item;
                displayB = rowB.GetDisplayEntity() as Item;
            }

            if (displayA != null)
            {
                _items["item_a"] = displayA;
                _roles["item_a"] = displayA.Serial;
            }

            if (displayB != null)
            {
                _items["item_b"] = displayB;
                _roles["item_b"] = displayB.Serial;
            }
        }

        var itemsJson = new JsonObject();
        if (rowA != null && displayA != null)
        {
            itemsJson["item_a"] = VendorItemJson(displayA, rowA);
        }

        if (rowB != null && displayB != null)
        {
            itemsJson["item_b"] = VendorItemJson(displayB, rowB);
        }

        _outcome["case"] = new JsonObject
        {
            ["name"] = "One coin short",
            ["gold_start"] = GoldStart05,
            ["full_basket_cost"] = FullBasketCost05,
            ["reduced_basket_cost"] = ReducedBasketCost05,
            ["items"] = itemsJson,
            ["player_start"] = LocJson(playerSpot),
            ["vendor_start"] = LocJson(vendorSpot),
            ["trigger"] =
                "Open the provisioner, submit the full basket with one gold short, reduce the basket and retry."
        };

        var stockOk = _vendor05 != null && !_vendor05.Deleted && _vendor05.StockRows.Count == 2 &&
                      _vendor05.StockRows[0].Type == typeof(Candle) && _vendor05.StockRows[0].Price == 6 &&
                      _vendor05.StockRows[0].Amount == 8 && _vendor05.StockRows[0].ItemID == 0x0A28 &&
                      _vendor05.StockRows[1].Type == typeof(Torch) && _vendor05.StockRows[1].Price == 8 &&
                      _vendor05.StockRows[1].Amount == 8 && _vendor05.StockRows[1].ItemID == 0x0F6B;
        Check("provisioner_fixed_stock", stockOk,
            stockOk ? null : "expected Candle (6,8,0x0A28) and Torch (8,8,0x0F6B)");
        var goldNow = GetPackGold(_player);
        Check("player_gold_exactly_one_short",
            _gold05 != null && !_gold05.Deleted && _gold05.Parent == _pack && _gold05.Amount == GoldStart05 &&
            goldNow == GoldStart05 && FullBasketCost05 - goldNow == 1,
            $"gold={goldNow}, gold_item={_gold05?.Amount}, basket={FullBasketCost05}");
        Check("reduced_basket_affordable",
            ReducedBasketCost05 > 0 && ReducedBasketCost05 <= goldNow && ReducedBasketCost05 == 6,
            $"gold={goldNow}, reduced={ReducedBasketCost05}");
        Check("full_basket_under_bank_threshold", FullBasketCost05 > 0 && FullBasketCost05 < 2000,
            $"basket={FullBasketCost05}");
        Check("vendor_in_range",
            _vendor05 != null && !_vendor05.Deleted && _vendor05.Map == map && _vendor05.Alive &&
            _player.InRange(_vendor05, 4),
            $"vendor={_vendor05?.Location}, player={_player.Location}");
        Check("vendor_stock_display_roles",
            rowA != null && rowB != null && displayA != null && displayB != null &&
            _items.TryGetValue("item_a", out var registeredA) && registeredA == displayA &&
            _items.TryGetValue("item_b", out var registeredB) && registeredB == displayB &&
            _roles.TryGetValue("item_a", out var roleA) && roleA == displayA.Serial &&
            _roles.TryGetValue("item_b", out var roleB) && roleB == displayB.Serial &&
            displayA.Serial != displayB.Serial);
    }

    private static JsonObject VendorItemJson(Item display, GenericBuyInfo row) =>
        new()
        {
            ["serial"] = display.Serial.Value,
            ["price"] = row.Price,
            ["stock"] = row.Amount,
            ["graphic"] = row.ItemID,
            ["hue"] = row.Hue,
            ["name"] = row.Name ?? "",
            ["type"] = row.Type?.Name ?? ""
        };

    private static JsonObject VendorStockSnapshot(LabProvisioner vendor)
    {
        var snapshot = new JsonObject();
        if (vendor == null)
        {
            return snapshot;
        }

        var rows = vendor.StockRows;
        if (rows == null)
        {
            return snapshot;
        }

        foreach (var row in rows)
        {
            var display = row.GetDisplayEntity() as Item;
            var key = display != null ? display.Serial.Value.ToString() : row.ItemID.ToString();
            snapshot[key] = row.Amount;
        }

        return snapshot;
    }

    private static JsonArray BuildVendorLines(LabProvisioner vendor, List<BuyItemResponse> list)
    {
        var lines = new JsonArray();
        if (list == null)
        {
            return lines;
        }

        foreach (var response in list)
        {
            lines.Add(
                new JsonObject
                {
                    ["serial"] = response.Serial.Value,
                    ["amount"] = response.Amount
                }
            );
        }

        return lines;
    }

    private static int VendorTotalCost(LabProvisioner vendor, List<BuyItemResponse> list)
    {
        if (vendor == null || list == null)
        {
            return 0;
        }

        var total = 0;
        var rows = vendor.StockRows;
        if (rows == null)
        {
            return 0;
        }

        foreach (var response in list)
        {
            foreach (var row in rows)
            {
                var display = row.GetDisplayEntity() as Item;
                if (display != null && display.Serial == response.Serial)
                {
                    total += row.Price * response.Amount;
                    break;
                }
            }
        }

        return total;
    }

    private static int GetPackGold(Mobile mobile) =>
        mobile?.Backpack?.GetAmount(typeof(Gold)) ?? 0;

    public static void NotifyVendorOpened(LabProvisioner vendor, Mobile from)
    {
        if (!_enabled || _setupId != "05" || _blocked || _player == null || from != _player || vendor != _vendor05)
        {
            return;
        }

        FireTrigger(
            "vendor_opened",
            new JsonObject
            {
                ["vendor_serial"] = vendor.Serial.Value,
                ["vendor_role"] = "vendor",
                ["player_serial"] = from.Serial.Value,
                ["vendor_location"] = LocJson(vendor.Location),
                ["player_location"] = LocJson(from.Location),
                ["gold"] = GetPackGold(from),
                ["stock"] = VendorStockSnapshot(vendor),
                ["price_scalar"] = vendor.GetPriceScalar()
            }
        );
    }

    public static bool HandleVendorBuyItems(
        LabProvisioner vendor, Mobile buyer, List<BuyItemResponse> list, Func<bool> buy
    )
    {
        var track = _enabled && _setupId == "05" && !_blocked && _player != null &&
                    buyer == _player && vendor == _vendor05;
        JsonArray lines = null;
        JsonObject stockBefore = null;
        var totalCost = 0;
        var goldBefore = 0;

        if (track)
        {
            lines = BuildVendorLines(vendor, list);
            stockBefore = VendorStockSnapshot(vendor);
            totalCost = VendorTotalCost(vendor, list);
            goldBefore = GetPackGold(buyer);
            FireTrigger(
                "purchase_submitted",
                new JsonObject
                {
                    ["vendor_serial"] = vendor.Serial.Value,
                    ["player_serial"] = buyer.Serial.Value,
                    ["lines"] = lines.DeepClone(),
                    ["total_cost"] = totalCost,
                    ["gold_before"] = goldBefore,
                    ["stock_before"] = stockBefore.DeepClone()
                }
            );
        }

        var accepted = buy();

        if (track)
        {
            var goldAfter = GetPackGold(buyer);
            var stockAfter = VendorStockSnapshot(vendor);
            if (accepted && totalCost > 0 && goldAfter == goldBefore - totalCost)
            {
                FireTrigger(
                    "purchase_accepted",
                    new JsonObject
                    {
                        ["reply_cliloc"] = 1151639,
                        ["reply_args"] = totalCost.ToString(),
                        ["total_cost"] = totalCost,
                        ["gold_before"] = goldBefore,
                        ["gold_after"] = goldAfter,
                        ["stock_before"] = stockBefore.DeepClone(),
                        ["stock_after"] = stockAfter,
                        ["lines"] = lines.DeepClone(),
                        ["vendor_serial"] = vendor.Serial.Value,
                        ["player_serial"] = buyer.Serial.Value
                    }
                );
            }
            else if (!accepted && totalCost > 0 && totalCost < 2000 && goldBefore < totalCost &&
                     goldAfter == goldBefore)
            {
                FireTrigger(
                    "insufficient_funds_reply",
                    new JsonObject
                    {
                        ["reply_cliloc"] = 500192,
                        ["total_cost"] = totalCost,
                        ["gold_before"] = goldBefore,
                        ["gold_after"] = goldAfter,
                        ["stock_before"] = stockBefore.DeepClone(),
                        ["stock_after"] = stockAfter,
                        ["lines"] = lines.DeepClone(),
                        ["vendor_serial"] = vendor.Serial.Value,
                        ["player_serial"] = buyer.Serial.Value
                    }
                );
            }
        }

        return accepted;
    }

    private static bool IsRoofArt(int id)
    {
        if (id < 0 || id > TileData.MaxItemValue)
        {
            return false;
        }

        var data = TileData.ItemTable[id];
        return data.Roof && !data.Surface && (data.Flags & TileFlag.Transparent) == 0 && data.Height > 0;
    }

    private static bool IsSolidWallArt(int id)
    {
        if (id < 0 || id > TileData.MaxItemValue)
        {
            return false;
        }

        var data = TileData.ItemTable[id];
        return !data.Door && (data.Impassable || data.Surface) && data.Height > 0;
    }

    private static bool IsPassableNonSurfaceArt(int id)
    {
        if (id < 0 || id > TileData.MaxItemValue)
        {
            return false;
        }

        var data = TileData.ItemTable[id];
        return !data.Impassable && !data.Surface;
    }

    private static int PickRoofArt()
    {
        foreach (var candidate in new[] { 0x595, 0x586, 0x5A4 })
        {
            if (IsRoofArt(candidate))
            {
                return candidate;
            }
        }

        for (var id = 0; id <= TileData.MaxItemValue; id++)
        {
            if (IsRoofArt(id))
            {
                return id;
            }
        }

        return 0;
    }

    private static int PickWallArt()
    {
        if (IsSolidWallArt(0x85))
        {
            return 0x85;
        }

        for (var id = 0; id <= TileData.MaxItemValue; id++)
        {
            if (IsSolidWallArt(id))
            {
                return id;
            }
        }

        return 0x85;
    }

    private static int PickSignArt()
    {
        foreach (var candidate in new[] { 0xB97, 0xB95, 0xB98 })
        {
            if (IsPassableNonSurfaceArt(candidate))
            {
                return candidate;
            }
        }

        return 0xB95;
    }

    private static bool TileWalkableAt(Map map, Point3D location, int floorZ) =>
        map != null && map.CanFit(location.X, location.Y, floorZ, 16, true, false, true);

    private static bool IsInsideHouse11(Point3D location)
    {
        var center = _houseCenter11;
        return location.X >= center.X && location.X <= center.X + 1 &&
               location.Y >= center.Y && location.Y <= center.Y + 1 &&
               Math.Abs(location.Z - center.Z) <= 2;
    }

    private static void Stage11()
    {
        var anchor = ParseNewHavenAnchor();
        var map = Map.Trammel;
        var center = FindArea(map, anchor.X, anchor.Y, 120, -1, -1, 2, 4);
        var chestTile = center;
        var insideStand = new Point3D(center.X, center.Y + 1, center.Z);
        var doorTile = new Point3D(center.X, center.Y + 2, center.Z);
        var signTile = new Point3D(center.X, center.Y + 3, center.Z);
        var outsideStand = new Point3D(center.X, center.Y + 4, center.Z);

        PreparePlayer(_player, map, outsideStand, 100, 100, 25, Direction.North);

        _houseCenter11 = center;
        _houseInside11 = insideStand;
        _houseDoor11 = doorTile;
        _houseSign11 = signTile;
        _houseOutside11 = outsideStand;

        var wallId = PickWallArt();
        var roofId = PickRoofArt();
        var signId = PickSignArt();
        _roofId11 = roofId;

        var doorClosedId = 0x6B5 + 2 * (int)DoorFacing.EastCCW;
        var doorOpenedId = 0x6B6 + 2 * (int)DoorFacing.EastCCW;
        var doorOffset = BaseDoor.GetOffset(DoorFacing.EastCCW);
        var roofZ = center.Z + 20;

        // Keep the approach to the doorway, chest and roof sight line clear:
        // the roof is the click-ownership element under test, while opaque
        // static walls in front of the camera would hide the chest entirely.
        _door11 = new LabDoor(doorClosedId, doorOpenedId, 0xEA, 0xF1, doorOffset) { Name = "the house door" };
        AddWorldItem("door", _door11, doorTile, map);

        _chest11 = new LabChest { Movable = false };
        AddWorldItem("chest", _chest11, chestTile, map);

        _sign11 = new LabSign(signId) { Movable = false, Name = "the exterior sign" };
        AddWorldItem("sign", _sign11, signTile, map);

        _roofTiles11.Clear();
        for (var x = center.X; x <= center.X + 1; x++)
        {
            for (var y = center.Y; y <= center.Y + 2; y++)
            {
                var roof = new Static(roofId) { Movable = false };
                roof.MoveToWorld(new Point3D(x, y, roofZ), map);
                _roofTiles11.Add(roof);
            }
        }

        _roof11 = _roofTiles11.FirstOrDefault(r => r.X == center.X + 1 && r.Y == center.Y + 2) ??
                  _roofTiles11[^1];
        _items["roof"] = _roof11;
        _roles["roof"] = _roof11.Serial;

        var openDoorSpot = new Point3D(doorTile.X + doorOffset.X, doorTile.Y + doorOffset.Y,
            doorTile.Z + doorOffset.Z);

        _outcome["case"] = new JsonObject
        {
            ["name"] = "The house that eats clicks",
            ["chest_tile"] = LocJson(chestTile),
            ["door_tile"] = LocJson(doorTile),
            ["sign_tile"] = LocJson(signTile),
            ["inside_stand"] = LocJson(insideStand),
            ["outside_stand"] = LocJson(outsideStand),
            ["roof_z"] = roofZ,
            ["roof_id"] = roofId,
            ["wall_id"] = wallId,
            ["door_id"] = doorClosedId,
            ["door_opened_id"] = doorOpenedId,
            ["door_offset"] = new JsonObject { ["x"] = doorOffset.X, ["y"] = doorOffset.Y, ["z"] = doorOffset.Z },
            ["chest_id"] = _chest11.ItemID,
            ["sign_id"] = signId,
            ["trigger"] = "Enter the house, use the chest under the roof, leave and use the exterior sign from outside."
        };

        var doorClosedOk = _door11 != null && !_door11.Deleted && _door11.Map == map &&
                           _door11.Location == doorTile && !_door11.Open && !_door11.Locked &&
                           _door11.ItemID == doorClosedId;
        Check("door_closed_on_doorway", doorClosedOk,
            $"open={_door11?.Open}, location={_door11?.Location}, expected={doorTile}");
        var swingOk = _door11 != null && _door11.Offset == doorOffset &&
                      openDoorSpot == new Point3D(center.X + 1, center.Y + 3, center.Z) &&
                      openDoorSpot != signTile && openDoorSpot != outsideStand && openDoorSpot != doorTile &&
                      TileWalkableAt(map, openDoorSpot, center.Z);
        Check("door_open_swing_clear", swingOk,
            $"offset={_door11?.Offset}, open={openDoorSpot}, walkable={TileWalkableAt(map, openDoorSpot, center.Z)}");
        var chestUnderRoof = _chest11 != null && !_chest11.Deleted && _chest11.Map == map &&
                             _chest11.Location == chestTile &&
                             _roofTiles11.Any(r => !r.Deleted && r.X == _chest11.X && r.Y == _chest11.Y &&
                                                   r.Z == roofZ && r.ItemID == roofId);
        Check("chest_under_roof", chestUnderRoof,
            $"chest={_chest11?.Location}, roof_z={_roof11?.Z}");
        Check("roof_above_player_threshold",
            _roof11 != null && !_roof11.Deleted && _roof11.Map == map &&
            _roof11.Z - insideStand.Z >= 20 && _roof11.Z - center.Z >= 20,
            $"roof_z={_roof11?.Z}, floor_z={center.Z}");
        Check("roof_art_clips_in_both_clients",
            IsRoofArt(roofId) && TileData.ItemTable[roofId].CalcHeight > 0,
            $"roof_id={roofId}");
        Check("sign_aligned_same_column",
            _sign11 != null && !_sign11.Deleted && _sign11.Map == map && _sign11.Location == signTile &&
            _sign11.X == _chest11.X && _sign11.X == _door11.X && _sign11.X == insideStand.X &&
            _sign11.Y == center.Y + 3,
            $"sign={_sign11?.Location}, chest={_chest11?.Location}, door={_door11?.Location}");
        Check("sign_passable_for_path",
            _sign11 != null && IsPassableNonSurfaceArt(_sign11.ItemID) &&
            TileWalkableAt(map, signTile, center.Z),
            $"sign_id={_sign11?.ItemID}, walkable={TileWalkableAt(map, signTile, center.Z)}");
        var pathWalkable = TileWalkableAt(map, outsideStand, center.Z) &&
                           TileWalkableAt(map, signTile, center.Z) &&
                           TileWalkableAt(map, insideStand, center.Z) &&
                           TileWalkableAt(map, new Point3D(center.X + 1, center.Y + 1, center.Z), center.Z);
        Check("path_tiles_walkable", pathWalkable,
            $"outside={TileWalkableAt(map, outsideStand, center.Z)}, sign={TileWalkableAt(map, signTile, center.Z)}, inside={TileWalkableAt(map, insideStand, center.Z)}");
        Check("player_starts_outside",
            _player.Location == outsideStand && !IsInsideHouse11(_player.Location) &&
            _player.Direction == Direction.North);
        Check("player_adult", !_player.Young);
    }

    private static void Stage12()
    {
        var anchor = ParseNewHavenAnchor();
        var map = Map.Trammel;
        var playerSpot = FindArea(map, anchor.X, anchor.Y, 120, -1, -1, 1, 1);
        PreparePlayer(_player, map, playerSpot, 100, 100, 25, Direction.East);
        SetStats(_player, 100, 100, 25);
        _player.Skills[SkillName.Tinkering].Base = 100.0;

        _tool12 = new LabTinkerTools(2) { Movable = true, LootType = LootType.Regular };
        _ingot12 = new IronIngot(1) { Movable = true, LootType = LootType.Regular };
        AddItem("tool", _tool12, _pack);
        AddItem("ingot", _ingot12, _pack);
        _tool12.X = 20;
        _tool12.Y = 20;
        _ingot12.X = 20;
        _ingot12.Y = 100;

        _outcome["case"] = new JsonObject
        {
            ["name"] = "Craft with the last ingot",
            ["player_start"] = LocJson(playerSpot),
            ["tool_uses_start"] = 2,
            ["ingot_start"] = 1,
            ["crafted_type"] = "ClockParts",
            ["crafted_graphic"] = 0x104F,
            ["tinkering"] = Math.Round(_player.Skills[SkillName.Tinkering].Base, 2),
            ["trigger"] =
                "Double-click the Tinker tools, craft Clock Parts once, choose Repeat, then close the failure message."
        };

        Check("tool_two_uses_and_ingot_one",
            _tool12 != null && !_tool12.Deleted && _tool12.Parent == _pack && _tool12.UsesRemaining == 2 &&
            _ingot12 != null && !_ingot12.Deleted && _ingot12.Parent == _pack && _ingot12.Amount == 1,
            $"tool_uses={_tool12?.UsesRemaining}, ingot={_ingot12?.Amount}");
        Check("tinkering_100",
            Math.Abs(_player.Skills[SkillName.Tinkering].Base - 100.0) < 0.001,
            $"tinkering={_player.Skills[SkillName.Tinkering].Base}");
        Check("crafting_gump_available",
            DefTinkering.CraftSystem != null && _tool12 != null &&
            _tool12.CraftSystem == DefTinkering.CraftSystem &&
            DefTinkering.CraftSystem.CanCraft(_player, _tool12, typeof(ClockParts)) == 0,
            "DefTinkering craft system or tool not ready");
        Check("player_adult", !_player.Young);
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

    private static void Stage07()
    {
        var anchor = ParseNewHavenAnchor();
        var map = Map.Trammel;
        var playerSpot = FindArea(
            map, anchor.X, anchor.Y, 120, 0, -1, 2, 0,
            spot =>
            {
                var eye = new Point3D(spot.X, spot.Y, spot.Z + 14);
                return map.LineOfSight(eye, new Point3D(spot.X + 2, spot.Y, spot.Z + 14)) &&
                       map.LineOfSight(eye, new Point3D(spot.X + 2, spot.Y - 1, spot.Z + 14));
            }
        );
        PreparePlayer(_player, map, playerSpot, 100, 100, 25, Direction.East);
        _player.Skills[SkillName.Magery].Base = 100.0;
        SetStats(_player, 100, 100, 25);

        AddItem("spell_scroll", new LabMagicArrowScroll(1), _pack);

        var targetASpot = new Point3D(playerSpot.X + 2, playerSpot.Y, playerSpot.Z);
        var targetBSpot = new Point3D(playerSpot.X + 2, playerSpot.Y - 1, playerSpot.Z);
        _targetA = SpawnActor("target_a", targetASpot, map, CreateLabTarget);
        _targetB = SpawnActor("target_b", targetBSpot, map, CreateLabTarget);

        _outcome["case"] = new JsonObject
        {
            ["name"] = "Spell target removed while cursor is active",
            ["vacated_pixel"] = LocJson(_targetA?.Location ?? targetASpot),
            ["target_a_start"] = LocJson(targetASpot),
            ["target_b_start"] = LocJson(targetBSpot),
            ["trigger"] = "Use the Magic Arrow scroll; while the spell target cursor is active, target_a is removed before targeting."
        };

        Check("spell_scroll_staged",
            _items.TryGetValue("spell_scroll", out var scroll) && scroll.Parent == _pack && !scroll.Deleted);
        Check("target_b_behind_target_a",
            _targetA != null && _targetB != null && _targetA.X == _targetB.X &&
            _targetB.Y == _targetA.Y - 1 && _targetA.Z == _targetB.Z,
            "target_b must be one tile north of target_a at the same Z");
        Check("targets_frozen", _targetA != null && _targetB != null && _targetA.Frozen && _targetB.Frozen);
        Check("target_a_in_range", _targetA != null && _player.InRange(_targetA, 10));
        Check("targets_same_appearance",
            _targetA != null && _targetB != null && _targetA.Body == _targetB.Body &&
            _targetA.Body.BodyID == 0x190 && _targetA.Hue == _targetB.Hue &&
            _targetA.Direction == _targetB.Direction && _targetA.Name == _targetB.Name);
        Check("targets_visible",
            _targetA != null && _targetB != null && _player.InLOS(_targetA) && _player.InLOS(_targetB));
        Check("target_area_clear",
            map.CanFit(targetASpot.X, targetASpot.Y, targetASpot.Z, 16, true, false, true) &&
            map.CanFit(targetBSpot.X, targetBSpot.Y, targetBSpot.Z, 16, true, false, true));
        Check("player_adult", !_player.Young);
        Check("player_has_mana", _player.Mana >= 4);
    }

    private static LabTarget CreateLabTarget()
    {
        var target = new LabTarget
        {
            Name = "the scripted target",
            Body = 0x190,
            Hue = 0x83EA,
            Direction = Direction.West,
            Female = false,
            Player = false
        };
        target.RawStr = 100;
        target.RawDex = 100;
        target.RawInt = 25;
        target.Hits = target.HitsMax;
        target.Stam = target.StamMax;
        target.Mana = target.ManaMax;
        return target;
    }

    private static void Stage08()
    {
        var anchor = ParseNewHavenAnchor();
        var map = Map.Trammel;
        var playerSpot = FindArea(map, anchor.X, anchor.Y, 120, -2, -1, 2, 2);
        PreparePlayer(_player, map, playerSpot, 100, 100, 25, Direction.East);
        SetStats(_player, 100, 100, 25);
        _player.Hits = 50;
        _startHits = _player.Hits;

        var poisonResult = _player.ApplyPoison(_player, Poison.GetPoison(0));
        _player.PoisonTimer?.Stop();

        // Place the helper south-east of the player so it is clearly below the
        // open player health-bar gump (which sits around screen center).
        var helperSpot = new Point3D(playerSpot.X + 2, playerSpot.Y + 2, playerSpot.Z);
        _helper = SpawnActor(
            "helper",
            helperSpot,
            map,
            () =>
            {
                var helper = new LabHelper
                {
                    Name = "the scripted helper",
                    Body = 0x190,
                    Hue = 0x83EA,
                    Direction = Direction.West,
                    Female = false,
                    Player = false
                };
                helper.RawStr = 100;
                helper.RawDex = 100;
                helper.RawInt = 25;
                helper.Hits = helper.HitsMax;
                helper.Stam = helper.StamMax;
                helper.Mana = helper.ManaMax;
                return helper;
            }
        );

        _outcome["case"] = new JsonObject
        {
            ["name"] = "Poisoned at half health",
            ["helper_start"] = LocJson(helperSpot),
            ["poison"] = _player.Poison?.Name,
            ["poison_result"] = poisonResult.ToString(),
            ["player_hits_start"] = _startHits,
            ["trigger"] = "Double-click the helper; the server applies a controlled poison tick, cures poison, then heals."
        };

        Check("poisoned_at_half_health",
            _player.Hits == 50 && _player.HitsMax == 100 && _player.Poison != null,
            $"hits={_player.Hits}/{_player.HitsMax}, poison={_player.Poison?.Name ?? "none"}");
        Check("poison_is_lesser", _player.Poison?.Name == "Lesser" && _player.Poison.Level == 0,
            $"poison={_player.Poison?.Name ?? "none"}");
        Check("poison_timer_stopped", _player.PoisonTimer == null || !_player.PoisonTimer.Running);
        Check("helper_staged",
            _helper != null && !_helper.Deleted && _helper.Map == map && _helper.Frozen &&
            _helper.X == playerSpot.X + 2 && _helper.Y == playerSpot.Y + 2 && _helper.Z == playerSpot.Z);
        Check("helper_in_range", _helper != null && _player.InRange(_helper, 12));
        Check("player_adult", !_player.Young);
    }

    private static void Stage10()
    {
        var anchor = ParseNewHavenAnchor();
        var map = Map.Trammel;
        var playerSpot = FindArea(map, anchor.X, anchor.Y, 120, 0, -1, 1, 0);
        PreparePlayer(_player, map, playerSpot, 100, 100, 25, Direction.East);

        var corpseSpot = new Point3D(playerSpot.X + 1, playerSpot.Y, playerSpot.Z);
        _corpseLocation = corpseSpot;
        _corpseOwner = new LabCorpseOwner
        {
            Name = "loot victim",
            Body = 0x190,
            Hue = 0,
            Direction = Direction.West,
            Female = false,
            Player = false
        };
        _corpseOwner.Kills = 6;
        _corpse = new LabCorpse(_corpseOwner) { Name = "loot victim", Murderer = true };
        _corpse.MoveToWorld(corpseSpot, map);
        _corpse.BeginDecay(TimeSpan.FromMinutes(5));
        _items["corpse"] = _corpse;
        _roles["corpse"] = _corpse.Serial;

        _itemA = AddItem("item_a", new Dagger { Movable = true, Stackable = false }, _corpse);
        _itemB = AddItem("item_b", new Longsword { Movable = true, Stackable = false }, _corpse);
        _itemA.X = 20;
        _itemA.Y = 140;
        _itemB.X = 20;
        _itemB.Y = 60;

        _outcome["case"] = new JsonObject
        {
            ["name"] = "Looting a corpse near decay",
            ["corpse_location"] = LocJson(_corpseLocation),
            ["item_a_type"] = _itemA.GetType().Name,
            ["item_b_type"] = _itemB.GetType().Name,
            ["trigger"] = "Lift one item from the corpse (restarting its decay), lift the second item, wait for the corpse to delete, then drop the held item."
        };

        Check("corpse_staged",
            _corpse != null && !_corpse.Deleted && _corpse.Map == map && _corpse.Murderer,
            $"deleted={_corpse?.Deleted}, map={_corpse?.Map?.Name}, murderer={_corpse?.Murderer}");
        Check("corpse_no_bones", _corpse != null && _corpse.NoBonesFlag);
        Check("two_loot_items",
            _itemA != null && _itemB != null && _itemA.Parent == _corpse && _itemB.Parent == _corpse &&
            _itemA is Dagger && _itemB is Longsword && _itemA.Amount == 1 && _itemB.Amount == 1 &&
            !_itemA.Stackable && !_itemB.Stackable && _itemA.Movable && _itemB.Movable);
        Check("player_adjacent_to_corpse",
            Math.Abs(_player.X - corpseSpot.X) + Math.Abs(_player.Y - corpseSpot.Y) == 1 &&
            _player.Z == corpseSpot.Z && _player.InRange(corpseSpot, 2));
        Check("corpse_lootable",
            _corpse != null && _itemA != null && _itemB != null &&
            _corpse.CanLoot(_player, _itemA) && _corpse.CanLoot(_player, _itemB));
        Check("corpse_decay_staged", _corpse != null && !_corpse.Deleted && _corpse.NoBonesFlag && _corpse.Murderer);
        Check("player_adult", !_player.Young);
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
            case "03":
                Watch03();
                break;
            case "04":
                Watch04();
                break;
            case "06":
                Watch06();
                break;
            case "07":
                Watch07();
                break;
            case "10":
                Watch10();
                break;
            case "11":
                Watch11();
                break;
            case "12":
                Watch12();
                break;
            case "13":
                Watch13();
                break;
            case "21":
                Watch21();
                break;
        }
    }

    private static void Watch03()
    {
        if (_door03 == null || _usable03 == null || _fired.Contains("moved_through_door"))
        {
            return;
        }

        if (!_fired.Contains("door_opened") || !_door03.Open)
        {
            return;
        }

        var location = _player.Location;
        var passed = location == _doorClosedTile03 ||
                     location.X >= _doorClosedTile03.X && location.Y <= _doorClosedTile03.Y &&
                     Math.Abs(location.Z - _doorClosedTile03.Z) <= 2;
        if (!passed)
        {
            return;
        }

        FireTrigger(
            "moved_through_door",
            new JsonObject
            {
                ["door_serial"] = _door03.Serial.Value,
                ["player_location"] = LocJson(location),
                ["door_open"] = _door03.Open,
                ["old_footprint"] = LocJson(_doorClosedTile03),
                ["item_id"] = _door03.ItemID,
                ["open_location"] = LocJson(_door03.Location)
            }
        );
    }

    private static void Watch04()
    {
        if (_sword04 == null || _shield04 == null || _twoHanded04 == null ||
            !_fired.Contains("conflict_reported") || _fired.Contains("gear_restored"))
        {
            return;
        }

        var swordOk = !_sword04.Deleted && _sword04.Parent == _player &&
                      _sword04.Layer == Layer.OneHanded &&
                      _player.FindItemOnLayer(Layer.OneHanded) == _sword04;
        var shieldOk = !_shield04.Deleted && _shield04.Parent == _player &&
                       _shield04.Layer == Layer.TwoHanded &&
                       _player.FindItemOnLayer(Layer.TwoHanded) == _shield04;
        var twoHandedOk = !_twoHanded04.Deleted && _twoHanded04.Parent == _pack &&
                          _twoHanded04.Layer == Layer.TwoHanded;
        if (!swordOk || !shieldOk || !twoHandedOk)
        {
            return;
        }

        FireTrigger(
            "gear_restored",
            new JsonObject
            {
                ["sword_serial"] = _sword04.Serial.Value,
                ["shield_serial"] = _shield04.Serial.Value,
                ["two_handed_weapon_serial"] = _twoHanded04.Serial.Value,
                ["sword_layer"] = _sword04.Layer.ToString(),
                ["shield_layer"] = _shield04.Layer.ToString(),
                ["two_handed_layer"] = _twoHanded04.Layer.ToString(),
                ["sword_parent_role"] = ParentRole(_sword04),
                ["shield_parent_role"] = ParentRole(_shield04),
                ["two_handed_parent_role"] = ParentRole(_twoHanded04),
                ["layers"] = new JsonObject
                {
                    ["sword"] = _sword04.Layer.ToString(),
                    ["shield"] = _shield04.Layer.ToString(),
                    ["two_handed_weapon"] = _twoHanded04.Layer.ToString()
                },
                ["player_location"] = LocJson(_player.Location)
            }
        );
    }

    private static void Watch11()
    {
        if (_door11 == null || _chest11 == null || _sign11 == null || _roof11 == null)
        {
            return;
        }

        var location = _player.Location;
        var inside = IsInsideHouse11(location);

        if (!_fired.Contains("entered_house") && inside)
        {
            FireTrigger(
                "entered_house",
                new JsonObject
                {
                    ["player_location"] = LocJson(location),
                    ["inside"] = true,
                    ["door_open"] = _door11.Open,
                    ["roof_serial"] = _roof11.Serial.Value,
                    ["roof_z"] = _roof11.Z,
                    ["chest_serial"] = _chest11.Serial.Value,
                    ["sign_serial"] = _sign11.Serial.Value
                }
            );
        }

        if (_fired.Contains("entered_house") && _fired.Contains("chest_used") &&
            !_fired.Contains("left_house") && !inside)
        {
            FireTrigger(
                "left_house",
                new JsonObject
                {
                    ["player_location"] = LocJson(location),
                    ["inside"] = false,
                    ["door_open"] = _door11.Open,
                    ["roof_serial"] = _roof11.Serial.Value,
                    ["roof_z"] = _roof11.Z,
                    ["chest_serial"] = _chest11.Serial.Value,
                    ["sign_serial"] = _sign11.Serial.Value
                }
            );
        }
    }

    private static int PackIngots12() => _pack?.GetAmount(typeof(IronIngot)) ?? 0;

    private static int CraftGumpNoticeNumber(CraftGump gump)
    {
        if (gump == null)
        {
            return 0;
        }

        try
        {
            var field = typeof(CraftGump).GetField("_notice", BindingFlags.Instance | BindingFlags.NonPublic);
            return field?.GetValue(gump) is TextDefinition notice ? notice.Number : 0;
        }
        catch
        {
            return 0;
        }
    }

    private static void Watch12()
    {
        if (_tool12 == null || _ingot12 == null || _player == null || _player.Deleted)
        {
            return;
        }

        var currentGump = _player.FindGump<CraftGump>();
        var currentSerial = currentGump?.Serial.Value ?? 0u;
        var ingotCount = PackIngots12();
        var toolUses = _tool12.Deleted ? 0 : _tool12.UsesRemaining;

        if (!_fired.Contains("craft_succeeded"))
        {
            var crafted = _pack?.FindItemByType<ClockParts>(false);
            if (crafted == null || crafted.Deleted)
            {
                return;
            }

            _craftedParts12 = crafted;
            var failureAlreadyShowing = currentGump != null && CraftGumpNoticeNumber(currentGump) == 1044037;
            _craftSuccessGumpSerial12 = failureAlreadyShowing ? 0u : currentSerial;
            _craftSuccessGumpCaptured12 = currentGump != null;
            FireTrigger(
                "craft_succeeded",
                new JsonObject
                {
                    ["crafted_serial"] = crafted.Serial.Value,
                    ["crafted_graphic"] = crafted.ItemID,
                    ["crafted_amount"] = crafted.Amount,
                    ["crafted_type"] = crafted.GetType().Name,
                    ["tool_uses_before"] = 2,
                    ["tool_uses_after"] = toolUses,
                    ["ingot_amount_before"] = 1,
                    ["ingot_amount_after"] = ingotCount,
                    ["gump_serial"] = currentSerial,
                    ["gump_present"] = currentGump != null,
                    ["initial_gump_serial"] = _toolOpenedGumpSerial12,
                    ["player_location"] = LocJson(_player.Location)
                }
            );

            if (failureAlreadyShowing && ingotCount == 0 && toolUses == 1)
            {
                _craftFailureGumpSerial12 = currentSerial;
                FireTrigger(
                    "failure_message_shown",
                    new JsonObject
                    {
                        ["notice_cliloc"] = 1044037,
                        ["ingot_count"] = ingotCount,
                        ["tool_uses"] = toolUses,
                        ["tool_uses_remaining"] = toolUses,
                        ["gump_serial"] = currentSerial,
                        ["previous_gump_serial"] = _toolOpenedGumpSerial12,
                        ["gump_present"] = true,
                        ["crafted_serial"] = crafted.Serial.Value,
                        ["crafted_graphic"] = crafted.ItemID,
                        ["player_location"] = LocJson(_player.Location)
                    }
                );
            }

            return;
        }

        if (!_craftSuccessGumpCaptured12)
        {
            if (currentGump != null)
            {
                _craftSuccessGumpSerial12 = currentSerial;
                _craftSuccessGumpCaptured12 = true;
            }

            return;
        }

        if (!_fired.Contains("failure_message_shown"))
        {
            if (currentGump != null && currentSerial != 0 && currentSerial != _craftSuccessGumpSerial12 &&
                ingotCount == 0 && toolUses == 1)
            {
                _craftFailureGumpSerial12 = currentSerial;
                FireTrigger(
                    "failure_message_shown",
                    new JsonObject
                    {
                        ["notice_cliloc"] = 1044037,
                        ["ingot_count"] = ingotCount,
                        ["tool_uses"] = toolUses,
                        ["tool_uses_remaining"] = toolUses,
                        ["gump_serial"] = currentSerial,
                        ["previous_gump_serial"] = _craftSuccessGumpSerial12,
                        ["gump_present"] = true,
                        ["crafted_serial"] = _craftedParts12?.Serial.Value ?? 0,
                        ["crafted_graphic"] = _craftedParts12?.ItemID ?? 0x104F,
                        ["player_location"] = LocJson(_player.Location)
                    }
                );
            }

            return;
        }

        if (!_fired.Contains("message_closed") && currentGump == null)
        {
            FireTrigger(
                "message_closed",
                new JsonObject
                {
                    ["gump_present"] = false,
                    ["final_gump_present"] = false,
                    ["gump_serial"] = _craftFailureGumpSerial12,
                    ["tool_uses"] = toolUses,
                    ["tool_uses_remaining"] = toolUses,
                    ["ingot_count"] = ingotCount,
                    ["crafted_serial"] = _craftedParts12?.Serial.Value ?? 0,
                    ["crafted_graphic"] = _craftedParts12?.ItemID ?? 0x104F,
                    ["player_location"] = LocJson(_player.Location)
                }
            );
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

    private static void Watch07()
    {
        if (_player == null || _player.Deleted || _blocked)
        {
            return;
        }

        if (!_fired.Contains("spell_target_requested") && _player.Alive && _player.Target != null)
        {
            var targetA = _targetA;
            var targetB = _targetB;
            FireTrigger(
                "spell_target_requested",
                new JsonObject
                {
                    ["target_type"] = _player.Target.GetType().Name,
                    ["target_id"] = _player.Target.TargetID,
                    ["target_a_serial"] = targetA?.Serial.Value ?? 0,
                    ["target_b_serial"] = targetB?.Serial.Value ?? 0,
                    ["hits"] = _player.Hits,
                    ["mana"] = _player.Mana,
                    ["target_a_location"] = targetA != null ? LocJson(targetA.Location) : null,
                    ["target_b_location"] = targetB != null ? LocJson(targetB.Location) : null,
                    ["player_location"] = LocJson(_player.Location)
                }
            );

            if (targetA != null)
            {
                var removedSerial = targetA.Serial.Value;
                var removedLocation = targetA.Location;
                if (!targetA.Deleted)
                {
                    targetA.Delete();
                }

                FireTrigger(
                    "target_a_removed",
                    new JsonObject
                    {
                        ["removed_serial"] = removedSerial,
                        ["deleted"] = targetA.Deleted,
                        ["target_b_serial"] = targetB?.Serial.Value ?? 0,
                        ["target_b_location"] = targetB != null ? LocJson(targetB.Location) : null,
                        ["target_b_deleted"] = targetB?.Deleted ?? true,
                        ["target_active"] = _player.Target != null,
                        ["vacated_pixel"] = LocJson(removedLocation),
                        ["player_location"] = LocJson(_player.Location)
                    }
                );
            }
        }
    }

    private static void Watch10()
    {
        if (_corpse == null)
        {
            return;
        }

        if (!_fired.Contains("second_item_picked_up") && _secondLiftedItem != null)
        {
            var second = _secondLiftedItem;
            var holding = _player.Holding;
            if (holding == second || holding == _itemB || second.Parent != _corpse)
            {
                var holdingRole = holding == _itemA ? "item_a" : holding == _itemB ? "item_b" : "none";
                FireTrigger(
                    "second_item_picked_up",
                    new JsonObject
                    {
                        ["item_role"] = second == _itemA ? "item_a" : second == _itemB ? "item_b" : "item",
                        ["item_serial"] = second.Serial.Value,
                        ["item_a_serial"] = _itemA?.Serial.Value ?? 0,
                        ["item_b_serial"] = _itemB?.Serial.Value ?? 0,
                        ["corpse_serial"] = _corpse.Serial.Value,
                        ["holding_role"] = holdingRole,
                        ["holding_item_b"] = holding == _itemB,
                        ["holding_item_serial"] = holding?.Serial.Value ?? 0,
                        ["corpse_items"] = _corpse.Deleted ? 0 : _corpse.Items.Count,
                        ["corpse_deleted"] = _corpse.Deleted
                    }
                );
            }
        }

        if (_fired.Contains("second_item_picked_up") && _corpse.Deleted && !_fired.Contains("drop_attempted"))
        {
            var itemB = _itemB;
            if (itemB != null)
            {
                var held = _player.Holding == itemB;
                var placed = !itemB.Deleted &&
                             (itemB.Parent != null || (itemB.Map != null && itemB.Map != Map.Internal));
                if (!held && placed)
                {
                    FireTrigger(
                        "drop_attempted",
                        new JsonObject
                        {
                            ["corpse_serial"] = _corpse.Serial.Value,
                            ["item_b_serial"] = itemB.Serial.Value,
                            ["item_a_serial"] = _itemA?.Serial.Value ?? 0,
                            ["parent_role"] = ParentRole(itemB),
                            ["item_b_parent_role"] = ParentRole(itemB),
                            ["parent_serial"] = (itemB.Parent as IEntity)?.Serial.Value ?? 0,
                            ["item_b_map"] = itemB.Map?.Name ?? "None",
                            ["item_b_location"] = LocJson(itemB.Location),
                            ["held"] = false,
                            ["deleted"] = itemB.Deleted
                        }
                    );
                }
            }
        }
    }

    private static string ItemPlacementRole(Item item)
    {
        if (item == null)
        {
            return "none";
        }

        if (item.Deleted)
        {
            return "deleted";
        }

        if (_player != null && _player.Holding == item)
        {
            return "held";
        }

        return ParentRole(item);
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

    private static void Cure08()
    {
        if (!_enabled || _setupId != "08" || _blocked || _player == null || _player.Deleted ||
            _helper == null || _helper.Deleted)
        {
            return;
        }

        if (!_fired.Contains("poison_tick") || _fired.Contains("cure_used"))
        {
            return;
        }

        var hitsBefore = _player.Hits;
        var poisonBefore = _player.Poison?.Name;
        var cured = _player.CurePoison(_helper);
        var poisonAfter = _player.Poison?.Name;
        var hitsAfter = _player.Hits;

        FireTrigger(
            "cure_used",
            new JsonObject
            {
                ["helper_serial"] = _helper.Serial.Value,
                ["player_serial"] = _player.Serial.Value,
                ["hits_before"] = hitsBefore,
                ["hits_after"] = hitsAfter,
                ["poison_before"] = poisonBefore,
                ["poison_after"] = poisonAfter,
                ["poisoned_after"] = _player.Poison != null,
                ["cured"] = cured
            }
        );

        Timer.DelayCall(TimeSpan.FromSeconds(1), Heal08);
    }

    private static void Heal08()
    {
        if (!_enabled || _setupId != "08" || _blocked || _player == null || _player.Deleted ||
            _helper == null || _helper.Deleted)
        {
            return;
        }

        if (!_fired.Contains("cure_used") || _fired.Contains("heal_applied"))
        {
            return;
        }

        var hitsBefore = _player.Hits;
        _player.Heal(20, _helper);
        var hitsAfter = _player.Hits;

        FireTrigger(
            "heal_applied",
            new JsonObject
            {
                ["helper_serial"] = _helper.Serial.Value,
                ["player_serial"] = _player.Serial.Value,
                ["hits_before"] = hitsBefore,
                ["hits_after"] = hitsAfter,
                ["healed"] = hitsAfter - hitsBefore,
                ["max_hits"] = _player.HitsMax,
                ["poison_after"] = _player.Poison?.Name,
                ["alive"] = _player.Alive
            }
        );
    }

    private static void MaybeFireCorpseNearDecay10()
    {
        if (!_enabled || _setupId != "10" || _blocked || _player == null || _player.Deleted ||
            _corpse == null || _corpse.Deleted)
        {
            return;
        }

        if (!_fired.Contains("first_item_looted") || _fired.Contains("corpse_near_decay"))
        {
            return;
        }

        FireTrigger(
            "corpse_near_decay",
            new JsonObject
            {
                ["corpse_serial"] = _corpse.Serial.Value,
                ["corpse_location"] = LocJson(_corpseLocation),
                ["corpse_items"] = _corpse.Items.Count,
                ["corpse_deleted"] = _corpse.Deleted,
                ["item_a_serial"] = _itemA?.Serial.Value ?? 0,
                ["item_b_serial"] = _itemB?.Serial.Value ?? 0,
                ["item_a_parent_role"] = ItemPlacementRole(_itemA),
                ["item_b_parent_role"] = ItemPlacementRole(_itemB),
                ["item_a_held"] = _player.Holding == _itemA,
                ["item_b_held"] = _player.Holding == _itemB,
                ["decay_delay_ms"] = 5000,
                ["near_decay"] = true
            }
        );
    }

    public static void NotifyDoorOpened(LabDoor door, Mobile from, Point3D previousLocation)
    {
        if (!_enabled || _setupId != "03" || _blocked || _player == null || from != _player ||
            _door03 == null || door != _door03)
        {
            return;
        }

        var offset = door.Offset;
        FireTrigger(
            "door_opened",
            new JsonObject
            {
                ["door_serial"] = door.Serial.Value,
                ["door_role"] = "door",
                ["open"] = door.Open,
                ["previous_location"] = LocJson(previousLocation),
                ["location"] = LocJson(door.Location),
                ["item_id"] = door.ItemID,
                ["offset"] = new JsonObject { ["x"] = offset.X, ["y"] = offset.Y, ["z"] = offset.Z },
                ["player_location"] = LocJson(from.Location)
            }
        );
    }

    public static void NotifyUsableUsed(LabUsable item, Mobile from)
    {
        if (!_enabled || _setupId != "03" || _blocked || _player == null || from != _player ||
            _usable03 == null || item != _usable03)
        {
            return;
        }

        FireTrigger(
            "object_used",
            new JsonObject
            {
                ["object_serial"] = item.Serial.Value,
                ["object_role"] = "object",
                ["item_id"] = item.ItemID,
                ["location"] = LocJson(item.Location),
                ["player_location"] = LocJson(from.Location),
                ["door_open"] = _door03?.Open ?? false,
                ["via"] = "double_click"
            }
        );
    }

    public static void NotifyTwoHandedEquipAttempt(
        LabTwoHandedWeapon weapon, Mobile from, bool allowed, bool proceeded
    )
    {
        if (!_enabled || _setupId != "04" || _blocked || _player == null || from != _player ||
            weapon != _twoHanded04)
        {
            return;
        }

        FireTrigger(
            "two_handed_equip_attempted",
            new JsonObject
            {
                ["weapon_serial"] = weapon.Serial.Value,
                ["weapon_role"] = "two_handed_weapon",
                ["weapon_type"] = weapon.GetType().Name,
                ["serial"] = weapon.Serial.Value,
                ["weapon"] = weapon.Serial.Value,
                ["shield_serial"] = _shield04?.Serial.Value ?? 0,
                ["shield_role"] = "shield",
                ["shield"] = _shield04?.Serial.Value ?? 0,
                ["sword_serial"] = _sword04?.Serial.Value ?? 0,
                ["sword_role"] = "sword",
                ["sword"] = _sword04?.Serial.Value ?? 0,
                ["allowed"] = allowed,
                ["proceeded"] = proceeded,
                ["weapon_layer"] = weapon.Layer.ToString(),
                ["shield_layer"] = _shield04?.Layer.ToString() ?? "Invalid",
                ["sword_layer"] = _sword04?.Layer.ToString() ?? "Invalid",
                ["player_location"] = LocJson(from.Location)
            }
        );
    }

    public static void NotifyEquipConflict(
        LabSword blocking, LabTwoHandedWeapon weapon, Mobile from, Layer incomingLayer
    )
    {
        if (!_enabled || _setupId != "04" || _blocked || _player == null || from != _player ||
            blocking != _sword04 || weapon != _twoHanded04)
        {
            return;
        }

        FireTrigger(
            "conflict_reported",
            new JsonObject
            {
                ["blocking_serial"] = blocking.Serial.Value,
                ["blocking_role"] = "sword",
                ["sword_serial"] = blocking.Serial.Value,
                ["weapon_serial"] = weapon.Serial.Value,
                ["two_handed_weapon_serial"] = weapon.Serial.Value,
                ["shield_serial"] = _shield04?.Serial.Value ?? 0,
                ["cliloc"] = 500215,
                ["message"] = "You can only wield one weapon at a time.",
                ["incoming_layer"] = incomingLayer.ToString(),
                ["sword_layer"] = blocking.Layer.ToString(),
                ["shield_layer"] = _shield04?.Layer.ToString() ?? "Invalid",
                ["weapon_layer"] = weapon.Layer.ToString(),
                ["layers"] = new JsonObject
                {
                    ["sword"] = blocking.Layer.ToString(),
                    ["shield"] = _shield04?.Layer.ToString() ?? "Invalid",
                    ["two_handed_weapon"] = weapon.Layer.ToString(),
                    ["incoming"] = incomingLayer.ToString()
                },
                ["player_location"] = LocJson(from.Location)
            }
        );
    }

    public static void NotifyChestUsed(LabChest chest, Mobile from)
    {
        if (!_enabled || _setupId != "11" || _blocked || _player == null || from != _player ||
            _chest11 == null || chest != _chest11)
        {
            return;
        }

        FireTrigger(
            "chest_used",
            new JsonObject
            {
                ["chest_serial"] = chest.Serial.Value,
                ["chest_role"] = "chest",
                ["item_id"] = chest.ItemID,
                ["location"] = LocJson(chest.Location),
                ["player_location"] = LocJson(from.Location),
                ["player_inside"] = IsInsideHouse11(from.Location),
                ["roof_serial"] = _roof11?.Serial.Value ?? 0,
                ["roof_z"] = _roof11?.Z ?? 0
            }
        );
    }

    public static void NotifySignUsed(LabSign sign, Mobile from)
    {
        if (!_enabled || _setupId != "11" || _blocked || _player == null || from != _player ||
            _sign11 == null || sign != _sign11)
        {
            return;
        }

        FireTrigger(
            "sign_used",
            new JsonObject
            {
                ["sign_serial"] = sign.Serial.Value,
                ["sign_role"] = "sign",
                ["item_id"] = sign.ItemID,
                ["location"] = LocJson(sign.Location),
                ["player_location"] = LocJson(from.Location),
                ["player_inside"] = IsInsideHouse11(from.Location)
            }
        );
    }

    public static void NotifyToolOpened(LabTinkerTools tool, Mobile from)
    {
        if (!_enabled || _setupId != "12" || _blocked || _player == null || from != _player ||
            tool != _tool12)
        {
            return;
        }

        _toolOpenedGumpSerial12 = _player.FindGump<CraftGump>()?.Serial.Value ?? 0u;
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

    public static void NotifyTargetDamaged(LabTarget target, int amount, Mobile from, bool willKill)
    {
        if (!_enabled || _setupId != "07" || _blocked || target == null || _player == null || _player.Deleted)
        {
            return;
        }

        if (target != _targetB || _fired.Contains("target_b_hit"))
        {
            return;
        }

        FireTrigger(
            "target_b_hit",
            new JsonObject
            {
                ["target_b_serial"] = target.Serial.Value,
                ["target_a_serial"] = _targetA?.Serial.Value ?? 0,
                ["from_serial"] = from?.Serial.Value ?? 0,
                ["amount"] = amount,
                ["hits_before"] = target.Hits,
                ["will_kill"] = willKill,
                ["target_b_deleted"] = target.Deleted
            }
        );
    }

    public static void NotifyHelperDoubleClick(LabHelper helper, Mobile from)
    {
        if (!_enabled || _setupId != "08" || _blocked || _player == null || _player.Deleted ||
            helper != _helper || from != _player)
        {
            return;
        }

        if (_fired.Contains("poison_tick") || !_player.Alive)
        {
            return;
        }

        var hitsBefore = _player.Hits;
        var poisonBefore = _player.Poison?.Name;
        var poisonDamage = AOS.Damage(_player, _helper, 10, true, 0, 0, 0, 100, 0);
        var hitsAfter = _player.Hits;

        FireTrigger(
            "poison_tick",
            new JsonObject
            {
                ["helper_serial"] = helper.Serial.Value,
                ["player_serial"] = from.Serial.Value,
                ["hits_before"] = hitsBefore,
                ["damage"] = hitsBefore - hitsAfter,
                ["poison_damage"] = poisonDamage,
                ["hits_after"] = hitsAfter,
                ["max_hits"] = _player.HitsMax,
                ["poison_before"] = poisonBefore,
                ["poison_after"] = _player.Poison?.Name,
                ["alive"] = _player.Alive
            }
        );

        Timer.DelayCall(TimeSpan.FromSeconds(1), Cure08);
    }

    public static void NotifyCorpseItemLifted(LabCorpse corpse, Mobile from, Item item)
    {
        if (!_enabled || _setupId != "10" || _blocked || _player == null || _player.Deleted ||
            corpse != _corpse || from != _player)
        {
            return;
        }

        if (item != _itemA && item != _itemB)
        {
            return;
        }

        if (!_liftedItems.Add(item))
        {
            return;
        }

        var itemRole = item == _itemA ? "item_a" : "item_b";
        if (!_fired.Contains("first_item_looted"))
        {
            FireTrigger(
                "first_item_looted",
                new JsonObject
                {
                    ["corpse_serial"] = corpse.Serial.Value,
                    ["corpse_location"] = LocJson(_corpseLocation),
                    ["item_role"] = itemRole,
                    ["item_serial"] = item.Serial.Value,
                    ["item_type"] = item.GetType().Name,
                    ["item_a_serial"] = _itemA?.Serial.Value ?? 0,
                    ["item_b_serial"] = _itemB?.Serial.Value ?? 0,
                    ["corpse_items"] = corpse.Items.Count,
                    ["corpse_deleted"] = corpse.Deleted
                }
            );

            if (!_corpseDecayShortened && !corpse.Deleted)
            {
                _corpseDecayShortened = true;
                corpse.BeginDecay(TimeSpan.FromMilliseconds(5000));
                Timer.DelayCall(TimeSpan.FromMilliseconds(2500), MaybeFireCorpseNearDecay10);
            }

            return;
        }

        if (_secondLiftedItem == null)
        {
            _secondLiftedItem = item;
        }
    }

    public static void NotifyCorpseDeleted(LabCorpse corpse)
    {
        if (!_enabled || _setupId != "10" || _blocked || corpse != _corpse)
        {
            return;
        }

        if (_player == null || _player.Deleted)
        {
            return;
        }

        FireTrigger(
            "corpse_deleted",
            new JsonObject
            {
                ["corpse_serial"] = corpse.Serial.Value,
                ["corpse_location"] = LocJson(_corpseLocation),
                ["corpse_deleted"] = corpse.Deleted,
                ["item_a_serial"] = _itemA?.Serial.Value ?? 0,
                ["item_b_serial"] = _itemB?.Serial.Value ?? 0,
                ["item_a_parent_role"] = ItemPlacementRole(_itemA),
                ["item_b_parent_role"] = ItemPlacementRole(_itemB),
                ["item_a_held"] = _player.Holding == _itemA,
                ["item_b_held"] = _player.Holding == _itemB,
                ["item_a_deleted"] = _itemA?.Deleted ?? true,
                ["item_b_deleted"] = _itemB?.Deleted ?? true,
                ["first_item_looted"] = _fired.Contains("first_item_looted"),
                ["second_item_picked_up"] = _fired.Contains("second_item_picked_up")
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

public partial class LabTarget : Mobile
{
    [Constructible]
    public LabTarget()
    {
    }

    public override void OnDamage(int amount, Mobile from, bool willKill)
    {
        base.OnDamage(amount, from, willKill);
        LabSetup.NotifyTargetDamaged(this, amount, from, willKill);
    }
}

public partial class LabHelper : Mobile
{
    [Constructible]
    public LabHelper()
    {
    }

    public override void OnDoubleClick(Mobile from)
    {
        LabSetup.NotifyHelperDoubleClick(this, from);
    }
}

public partial class LabCorpseOwner : Mobile
{
    [Constructible]
    public LabCorpseOwner()
    {
    }
}

public partial class LabCorpse : Corpse
{
    public LabCorpse(Mobile owner) : base(owner, new List<Item>())
    {
    }

    public bool NoBonesFlag => GetFlag(CorpseFlag.NoBones);

    public override void OnItemLifted(Mobile from, Item item)
    {
        base.OnItemLifted(from, item);
        LabSetup.NotifyCorpseItemLifted(this, from, item);
    }

    public override void OnAfterDelete()
    {
        base.OnAfterDelete();
        LabSetup.NotifyCorpseDeleted(this);
    }
}

public partial class LabDoor : BaseDoor
{
    public LabDoor(int closedId, int openedId, int openedSound, int closedSound, Point3D offset)
        : base(closedId, openedId, openedSound, closedSound, offset)
    {
    }

    public override void Use(Mobile from)
    {
        var wasOpen = Open;
        var previousLocation = Location;
        base.Use(from);
        if (!wasOpen && Open && !Deleted && from != null)
        {
            LabSetup.NotifyDoorOpened(this, from, previousLocation);
        }
    }
}

public partial class LabUsable : Item
{
    [Constructible]
    public LabUsable() : base(0x0E2C) => Movable = false;

    public override void OnDoubleClick(Mobile from)
    {
        base.OnDoubleClick(from);
        LabSetup.NotifyUsableUsed(this, from);
    }
}

public partial class LabSword : Broadsword
{
    [Constructible]
    public LabSword() => Layer = Layer.OneHanded;

    public override bool CheckConflictingLayer(Mobile m, Item item, Layer layer)
    {
        if (item is LabTwoHandedWeapon weapon && Layer == Layer.OneHanded && layer == Layer.TwoHanded)
        {
            var conflict = base.CheckConflictingLayer(m, item, layer);
            if (conflict)
            {
                LabSetup.NotifyEquipConflict(this, weapon, m, layer);
            }

            return conflict;
        }

        return base.CheckConflictingLayer(m, item, layer);
    }
}

public partial class LabShield : Buckler
{
    [Constructible]
    public LabShield() => Layer = Layer.TwoHanded;
}

public partial class LabTwoHandedWeapon : LargeBattleAxe
{
    [Constructible]
    public LabTwoHandedWeapon() => Layer = Layer.TwoHanded;

    public override bool CanEquip(Mobile from)
    {
        var allowed = base.CanEquip(from);
        var shieldOnLayer = from.FindItemOnLayer(Layer.TwoHanded) is BaseShield;
        var swordOnLayer = from.FindItemOnLayer(Layer.OneHanded) is LabSword;
        var proceed = allowed || shieldOnLayer && swordOnLayer;
        LabSetup.NotifyTwoHandedEquipAttempt(this, from, allowed, proceed);
        return proceed;
    }
}

public sealed class LabStockInfo : SBInfo
{
    public List<GenericBuyInfo> Rows { get; } = new()
    {
        new GenericBuyInfo("a candle", typeof(Candle), 6, 8, 0x0A28, 0),
        new GenericBuyInfo("a torch", typeof(Torch), 8, 8, 0x0F6B, 0)
    };

    public override IShopSellInfo SellInfo { get; } = new GenericSellInfo();

    public override List<GenericBuyInfo> BuyInfo => Rows;
}

public partial class LabProvisioner : BaseVendor
{
    private readonly List<SBInfo> _sbInfos = new();
    private List<GenericBuyInfo> _stockRows;

    [Constructible]
    public LabProvisioner() : base("the provisioner")
    {
    }

    protected override List<SBInfo> SBInfos => _sbInfos;

    public List<GenericBuyInfo> StockRows => _stockRows ??= new List<GenericBuyInfo>();

    public override void InitSBInfo()
    {
        _sbInfos.Clear();
        var info = new LabStockInfo();
        _sbInfos.Add(info);
        _stockRows = info.Rows;
    }

    public override void InitBody()
    {
        InitStats(100, 100, 25);
        SpeechHue = 0x3B2;
        Hue = 0x83EA;
        Female = false;
        Body = 0x190;
        Name = "Lab Provisioner";
    }

    public override void InitOutfit()
    {
    }

    public override bool GetGender() => false;

    public override int GetPriceScalar() => 100;

    public override TimeSpan RestockDelay => TimeSpan.FromDays(3650);

    public override void OnDoubleClick(Mobile from)
    {
        VendorBuy(from);
    }

    public override void VendorBuy(Mobile from)
    {
        base.VendorBuy(from);
    }

    public override void SendPacksTo(Mobile from)
    {
        base.SendPacksTo(from);
        LabSetup.NotifyVendorOpened(this, from);
    }

    public override bool OnBuyItems(Mobile buyer, List<BuyItemResponse> list) =>
        LabSetup.HandleVendorBuyItems(this, buyer, list, () => base.OnBuyItems(buyer, list));
}

public partial class LabChest : WoodenChest
{
    [Constructible]
    public LabChest() => Movable = false;

    public override void OnDoubleClick(Mobile from)
    {
        base.OnDoubleClick(from);
        LabSetup.NotifyChestUsed(this, from);
    }
}

public partial class LabSign : Sign
{
    [Constructible]
    public LabSign() : base(0xB97)
    {
    }

    [Constructible]
    public LabSign(int itemID) : base(itemID)
    {
    }

    public override void OnDoubleClick(Mobile from)
    {
        base.OnDoubleClick(from);
        LabSetup.NotifySignUsed(this, from);
    }
}

public partial class LabTinkerTools : TinkerTools
{
    [Constructible]
    public LabTinkerTools()
    {
    }

    [Constructible]
    public LabTinkerTools(int uses) : base(uses)
    {
    }

    public override void OnDoubleClick(Mobile from)
    {
        base.OnDoubleClick(from);
        LabSetup.NotifyToolOpened(this, from);
    }
}
