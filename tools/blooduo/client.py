"""Private, single-writer transport for the Blood game-loop command pump."""

import fcntl
import hashlib
import json
import os
import re
import secrets
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from accessibility import enrich_names

CHILDREN = {}
ROOT = Path(__file__).resolve().parents[2]
HOME = Path(
    os.environ.get(
        "BLOODUO_HOME", Path(tempfile.gettempdir()) / f"blooduo-{os.getuid()}"
    )
).absolute()


class Error(Exception):
    def __init__(self, code, **details):
        super().__init__(code)
        self.data = {"code": code, **details}


def private(path):
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    if (
        path.is_symlink()
        or path.stat().st_uid != os.getuid()
        or path.stat().st_mode & 0o077
    ):
        raise Error("INSECURE_DIRECTORY", path=str(path))
    return path


def atomic(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False))
    tmp.replace(path)


def load(path):
    return json.loads(path.read_text())


def sessions():
    for directory in sorted(private(HOME).iterdir()):
        if not re.fullmatch("[a-f0-9]{10}", directory.name) or directory.is_symlink():
            continue
        path = directory / "session.json"
        try:
            if not directory.is_dir() or path.is_symlink() or not path.is_file():
                continue
            private(directory)
            info = load(path)
            if not isinstance(info, dict) or info.get("session") != directory.name:
                continue
            pid = info.get("pid")
            if (
                type(pid) is not int
                or pid <= 0
                or any(
                    type(info.get(k)) is not bool
                    for k in ("window", "read_only", "offline")
                )
            ):
                continue
            closed = (directory / "closed").exists()
            if not closed:
                try:
                    os.kill(pid, 0)
                except ProcessLookupError:
                    closed = True
                except PermissionError:
                    continue
            if closed:
                # Session IDs are single-use. Preserve logs, images and recordings.
                path.unlink(missing_ok=True)
            else:
                yield info
        except (OSError, ValueError, OverflowError, Error):
            continue


def build(blood, log):
    """One executable per workspace, rebuilt if Blood or a source input changed."""
    workspace = ROOT / "blood"
    folder = private(HOME / ("build-" + digest(str(workspace))))
    binary = folder / "blooduo"
    with (folder / "build.lock").open("a+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        inputs = [
            Path(blood).resolve(),
            workspace / "workspace.blood",
            workspace / "package.lock",
        ]
        inputs.extend(
            sorted(x for x in (workspace / "packages").rglob("*") if x.is_file())
        )
        key = digest([(str(x), x.stat().st_size, x.stat().st_mtime_ns) for x in inputs])
        stamp = folder / "stamp"
        if binary.exists() and stamp.exists() and load(stamp) == key:
            return str(binary)
        staging = folder / "next"
        result = subprocess.run(
            [blood, "build", "classicuo.app.main", "--dev", "-o", str(staging)],
            cwd=workspace,
            stdout=log,
            stderr=log,
            stdin=subprocess.DEVNULL,
        )
        if result.returncode:
            raise Error("BUILD_FAILED", log=log.name)
        staging.replace(binary)
        atomic(stamp, key)
        return str(binary)


def launch(options):
    # The user explicitly chooses live mode by supplying an endpoint.
    directory = private(private(HOME) / secrets.token_hex(5))
    blood = shutil.which("blood") or str(Path.home() / ".blood/bin/blood")
    args = [
        "--interactive",
        "--debug-server",
        str(directory),
        "--window" if options.get("window") else "--headless",
        "--client-version",
        options.get("version", "7.0.60.0"),
        "--width",
        str(options.get("width", 640)),
        "--height",
        str(options.get("height", 480)),
        "--timeout",
        str(options.get("timeout", 7200)),
    ]
    if not all(64 <= options.get(k, 640) <= 4096 for k in ("width", "height")):
        raise Error("INVALID_SIZE")
    if options.get("playground") and options.get("connect"):
        raise Error("CONFLICTING_OPTIONS")
    if options.get("connect"):
        args += ["--connect", options["connect"]]
    else:
        args += ["--offline", "--no-encryption"]
    if options.get("playground"):
        args.append("--playground")
    if options.get("read_only"):
        args.append("--debug-read-only")
    data_dir = options.get("data_dir") or os.environ.get("BLOODUO_DATA_DIR")
    if data_dir:
        args += ["--data-dir", str(Path(data_dir).expanduser().resolve())]
    env = os.environ.copy()
    for name in ("BLOODUO_USERNAME", "BLOODUO_PASSWORD"):
        env.pop(name, None)
    runtime = private(directory / "runtime")
    # Keep settings, profiles, logs and screenshots inside this session instead of
    # touching the user's ~/Library/Application Support/BloodUO.
    env["BLOODUO_DATA_ROOT"] = str(runtime)
    with (directory / "runtime.log").open("wb") as log:
        binary = build(blood, log)
        process = subprocess.Popen(
            [binary, *args],
            # Legacy relative paths and session data belong to this session.
            cwd=runtime,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=log,
            env=env,
            start_new_session=True,
        )
    CHILDREN[directory.name] = process
    info = {
        "session": directory.name,
        "pid": process.pid,
        "offline": "--offline" in args,
        "window": "--window" in args,
        "read_only": "--debug-read-only" in args,
        "playground": "--playground" in args,
    }
    atomic(directory / "session.json", info)
    try:
        with Client(directory.name) as client:
            status = client.request(tree=False, deadline=120, process=process)
        return {**info, "screen": status["screen"], "directory": str(directory)}
    except Exception:
        if process.poll() is None:
            process.terminate()
        raise Error("LAUNCH_FAILED", log=str(directory / "runtime.log")) from None


ROLES = {
    "Gump": "window",
    "Button": "button",
    "HitBox": "button",
    "Checkbox": "checkbox",
    "RadioButton": "radio",
    "Label": "label",
    "CroppedText": "label",
    "HoveredLabel": "link",
    "ScrollArea": "list",
    "ScrollBar": "scrollbar",
    "ScrollFlag": "scrollbar",
    "Combobox": "combobox",
    "ClickableColorBox": "button",
    "DataBox": "group",
    "Base": "group",
    "Line": "separator",
    "ColorBox": "image",
    "StaticPic": "image",
    "ScissorControl": "group",
    "AlphaBlendControl": "image",
    "GumpPic": "image",
    "GumpPicTiled": "image",
    "GumpPicWithWidth": "image",
    "ResizePic": "image",
    "CheckerTrans": "image",
}
NAMES = {
    "login.window": "Account login",
    "servers.window": "Server selection",
    "characters.window": "Character selection",
    "login.background.quit": "Quit",
    "servers.list": "Server list",
    "servers.entries": "Server entries",
    "topbar": "Top bar",
    "topbar.expand": "Expand top bar",
    "topbar.minimize": "Minimize top bar",
    "topbar.background.1": "Top bar background",
    "topbar.background.2": "Minimized top bar background",
    "paperdoll.surface": "Paperdoll background",
    "paperdoll.minimize": "Minimize paperdoll",
    "paperdoll.virtues": "Virtues",
    "login.username": "Username",
    "login.password": "Password",
    "login.submit": "Login",
    "login.auto": "Auto login",
    "login.save": "Save account",
    "login.volume": "Volume",
    "creation.name": "Character name",
}


def enrich(obs, session):
    nodes = {n["id"]: n for n in obs["nodes"]}
    children = {}
    scope = [session, obs["generation"], obs["view_epoch"], obs["screen"]]
    versions = {}
    for n in nodes.values():
        children.setdefault(n["parent"], []).append(n["id"])
    for n in reversed(list(nodes.values())):
        parent = nodes.get(n["parent"])
        if (
            parent
            and not parent["name"]
            and n["kind"] in ("Label", "HoveredLabel")
            and not n["editable"]
        ):
            if parent["kind"] in ("Button", "Base", "HitBox") and parent["id"]:
                parent["name"] = n["name"]
    for n in nodes.values():
        # The game owns instance IDs. Scope them to a process and active UI tree.
        key = n["key"]
        if (
            obs["screen"] == "login"
            and n["kind"] == "Button"
            and not key
            and n["hit"] == n["id"]
        ):
            key = {1: "login.quit", 2: "login.credits"}.get(n["button"], "")
        if obs["screen"] != "in-game" and not key:
            if n["kind"] == "Button" and n["graphic"] == 0x1589 and n["button"] == 0:
                key = "login.background.quit"
            elif obs["screen"] == "server-selection":
                if n["kind"] == "ScrollArea":
                    key = "servers.list"
                elif (
                    n["kind"] == "DataBox"
                    and nodes.get(n["parent"], {}).get("kind") == "ScrollArea"
                ):
                    key = "servers.entries"
        if not n.get("via_child"):
            n.pop("via_child", None)
        if n.get("option_source") is None:
            n.pop("option_source", None)
            n.pop("option_index", None)
        if n.get("target_page") is None:
            n.pop("target_page", None)
        if "option_source" in n:
            role = "option"
            n["current"] = n["option_index"] == n["selected"]
        elif "target_page" in n:
            role = "tab"
        elif key == "login.password":
            role = "password"
        elif n["editable"] or key in ("login.username", "creation.name"):
            role = "textbox"
        elif key == "login.volume":
            role = "slider"
        elif key.startswith(
            ("server.", "character.", "profession.", "city.")
        ) and not key.endswith(".back"):
            role = "row"
        else:
            role = ROLES.get(n["kind"], "unknown")
        ancestor = n
        while ancestor["kind"] != "Gump" and ancestor["parent"] in nodes:
            ancestor = nodes[ancestor["parent"]]
        clip = [n.pop("clip_" + edge) for edge in ("left", "top", "right", "bottom")]
        gallery = (
            obs["offline"]
            and ancestor["gump_type"] == "Debug"
            and ancestor["tooltip"] == "Control gallery"
        )
        if gallery:
            if role == "window":
                key = "gallery"
            elif n["parent"] == ancestor["id"]:
                key = "gallery." + n["kind"].lower()
                if n["kind"] == "ScissorControl":
                    key += f".{n['order']}"
        elif ancestor["key"] == "topbar":
            if role == "tab":
                role = "button"
                key = "topbar.expand" if n["target_page"] == 1 else "topbar.minimize"
            elif n["kind"] == "ResizePic":
                key = f"topbar.background.{n['page']}"
            elif role == "button":
                key = f"topbar.button.{n['button']}"
        elif ancestor["gump_type"] == "PaperDoll":
            if role == "window":
                key = "paperdoll"
            elif n["kind"] == "GumpPic" and n["graphic"] in (0x07D0, 0x07D1):
                key = "paperdoll.surface"
            elif n["kind"] == "GumpPic" and n["graphic"] == 0x0071:
                key = "paperdoll.virtues"
            elif n["kind"] == "HitBox" and (n["local_x"], n["local_y"]) == (228, 260):
                key = "paperdoll.minimize"
            elif n["kind"] == "Button" and 0 <= n["button"] <= 7:
                key = (
                    "paperdoll."
                    + [
                        "help",
                        "options",
                        "logout",
                        "journal" if n["graphic"] == 0x7DC else "quests",
                        "skills",
                        "guild",
                        "war",
                        "status",
                    ][n["button"]]
                )
        elif n["server"] or ancestor["serial"]:
            stem = f"gump.{ancestor['serial']}.{ancestor['local']}"
            suffix = n["button"] if role == "button" else n["local"]
            key = stem if role == "window" else f"{stem}.{role}.{suffix}"
            if role == "tab":
                n["legacy_key"] = f"{stem}.button.{n['button']}"
                key = f"{stem}.tab.{n['target_page']}"
        if role == "tab":
            n["current"] = ancestor["active"] == n["target_page"]
            if not n["name"] and not n["tooltip"]:
                n["name"] = f"Page {n['target_page']}"
        if ancestor["gump_type"] == "Container" and ancestor["serial"]:
            stem = f"container.{ancestor['serial']}"
            n["legacy_key"] = key
            if role == "window":
                key = stem
            elif n["local"] and n["kind"] in ("StaticPic", "GumpPic"):
                key = f"{stem}.item.{n['local']}"
                role = "item"
            elif n["movable"] and role == "image":
                key = f"{stem}.surface"
        if n["editable"] and not key.startswith("login."):
            n["value"], n["name"] = n["name"], ""
        name = (
            NAMES.get(key)
            or n["name"]
            or n["tooltip"]
            or key.replace(".", " ").capitalize()
        )
        if key.startswith("gump.") and not n["name"] and not n["tooltip"]:
            n["name_fallback"] = True
        if not name and n["mouse"] and n["graphic"]:
            name = f"{role.title()} 0x{n['graphic']:04X}"
            n["name_fallback"] = True
        n["children"] = sorted(
            children.get(n["id"], []), key=lambda i: nodes[i]["order"]
        )
        reached = (
            n["hit"] == n["id"]
            or n.get("via_child", False)
            or (
                obs["screen"] == "character-selection"
                and nodes.get(n["hit"], {}).get("parent") == n["id"]
            )
        )
        actionable = (
            n["visible"]
            and n["enabled"]
            and n["mouse"]
            and reached
            and not obs["read_only"]
        )
        actions = (
            [
                "click",
                "rightclick",
                "dblclick",
                "hover",
                "scroll",
                "mousedown",
                "mouseup",
            ]
            if actionable
            else []
        )
        if (
            obs["screen"] == "in-game"
            and not obs["read_only"]
            and n["visible"]
            and n["enabled"]
            and (n["kind"] in ("Button", "Checkbox", "RadioButton") or n["editable"])
        ):
            actions.append("activate")
        if actionable and role in ("textbox", "password"):
            actions.extend(["fill", "clear", "focus"])
        if actionable and (
            role in ("item", "slider", "scrollbar")
            or (n["movable"] and ancestor["movable"] and obs["screen"] == "in-game")
        ):
            actions.append("drag")
        if actionable and role == "checkbox":
            actions.append("uncheck")
        if actionable and role == "slider":
            actions.append("set")
        if actionable and role in ("checkbox", "radio"):
            actions.append("check")
        if obs["screen"] == "in-game":
            source = (
                "packets/server_gump.blood"
                if ancestor["serial"]
                else "session/ui.blood"
            )
        else:
            source = {
                "login": "gumps/login_gump.blood",
                "server-selection": "gumps/server_selection_gump.blood",
                "character-selection": "gumps/character_selection_gump.blood",
                "popup": "gumps/loading_gump.blood",
            }.get(obs["screen"], "login_ui/build.blood")
        if gallery:
            source = "session/control_gallery.blood"
        elif ancestor["key"] == "topbar":
            source = "gumps/top_bar_gump.blood"
        elif ancestor["gump_type"] == "PaperDoll":
            source = "gumps/paperdoll_gump.blood"
        if ancestor["gump_type"] == "Container":
            source = "session/adapters.blood"
        if role == "window" and not name and n["gump_type"] != "None":
            name = n["gump_type"]
        version = n["content_version"]
        if version not in versions:
            versions[version] = digest([*scope, version])[:10]
        n.update(
            key=key,
            role=role,
            name=name,
            ref=f"@e{n['id']}-{versions[version]}",
            owner=ancestor["id"],
            clip=clip,
            actionable=actionable,
            actions=actions,
            source="blood/packages/" + source,
        )
        if not actionable:
            n["reason"] = (
                "hidden"
                if not n["visible"]
                else "disabled"
                if not n["enabled"]
                else "no mouse input"
                if not n["mouse"]
                else "fully clipped"
                if clip[2] <= clip[0] or clip[3] <= clip[1]
                else "read only"
                if obs["read_only"]
                else f"blocked or missed, hit {n['hit']}"
            )
    for n in nodes.values():
        if n["role"] == "option" and (owner := nodes.get(n["option_source"])):
            n["name"] = n["name"].strip()
            if owner["key"]:
                n["key"] = f"{owner['key']}.option.{n['option_index']}"
    enrich_names(nodes)
    for field in ("keyboard_owner", "hover_owner"):
        owner = nodes.get(obs[field])
        if field == "hover_owner":
            obs["tooltip"] = None
            if owner and (owner["tooltip"] or owner["tooltip_entity"] is not None):
                obs["tooltip"] = {
                    "text": owner["tooltip"],
                    "entity": owner["tooltip_entity"],
                }
        obs[field] = owner["ref"] if owner else None
    obs["revision"] = digest(obs["nodes"])
    return obs


def digest(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True).encode()).hexdigest()[:16]


class Client:
    def __init__(self, session=None):
        matches = [s for s in sessions() if session is None or s["session"] == session]
        if len(matches) != 1:
            raise Error("SELECT_SESSION", sessions=matches)
        self.info = matches[0]
        self.id = self.info["session"]
        if not re.fullmatch("[a-f0-9]{10}", self.id):
            raise Error("INVALID_SESSION")
        self.path = private(HOME / self.id)

    def __enter__(self):
        self.lock = (self.path / "lock").open("a+")
        fcntl.flock(self.lock, fcntl.LOCK_EX)
        self.cache = {}
        self.generation = 0
        self.view_epoch = 0
        return self

    def __exit__(self, *args):
        self.lock.close()

    def request(self, op="observe", deadline=15, process=None, fresh=False, **params):
        # Only one writer holds this lock. A paused headless fixture cannot
        # change between reads. Invalidate on every attempted mutation.
        key = digest(params)
        if op != "observe":
            self.cache.clear()
        elif not fresh and key in self.cache:
            import copy

            return copy.deepcopy(self.cache[key])
        seqfile = self.path / "seq"
        seq = load(seqfile) if seqfile.exists() else 1

        def part(ext):
            return self.path / f"{seq}.{ext}"

        if part("req").exists():
            if not part("done").exists():
                raise Error("PENDING_REQUEST", id=seq, applied="unknown")
            # A previous caller went away. Never repeat its action.
            atomic(seqfile, seq + 1)
            for file in self.path.glob(f"{seq}.*"):
                file.unlink()
            seq += 1
        # Same UID, paused, headless and no intervening command. Reuse only
        # complete observations. An interrupted request always advances seq.
        memo = self.path / "observation.json"
        pixels = self.path / "observation.rgba"
        if (
            self.info["offline"]
            and not self.info["window"]
            and op == "observe"
            and not fresh
            and memo.exists()
        ):
            saved = load(memo)
            if (
                saved["next"] == seq
                and saved["key"] == key
                and not (self.path / "closed").exists()
            ):
                obs = saved["data"]
                self.generation = obs["generation"]
                self.view_epoch = obs["view_epoch"]
                if params.get("layer"):
                    from PIL import Image

                    obs["_image"] = Image.frombytes(
                        "RGBA", (obs["width"], obs["height"]), pixels.read_bytes()
                    )
                return obs
        if "target" in params:
            params.setdefault("generation", self.generation)
            params.setdefault("view_epoch", self.view_epoch)
        payload = {"op": op, **params}
        if len(json.dumps(payload)) > 300000:
            raise Error("REQUEST_TOO_LARGE")
        start = time.monotonic()
        atomic(part("req"), payload)
        while not part("done").exists():
            if process and process.poll() is not None:
                raise Error("EXITED")
            if (self.path / "closed").exists() and not part("done").exists():
                raise Error("SESSION_CLOSED", id=seq)
            if time.monotonic() - start > deadline:
                raise Error("TIMEOUT", id=seq, applied="unknown")
            time.sleep(0.002)
        try:
            obs = enrich(load(part("json")), self.id)
            self.generation = obs["generation"]
            self.view_epoch = obs["view_epoch"]
            event = {
                "id": seq,
                "tick": obs["tick"],
                "frame": obs["frame"],
                "screen": obs["screen"],
                "op": op,
                "error": obs["error"],
                "ms": round((time.monotonic() - start) * 1000, 2),
                "packets_in": obs["packets_in"],
                "packets_out": obs["packets_out"],
            }
            if op == "activate":
                event["input_mode"] = "direct"
            history = self.path / "events.json"
            atomic(
                history, ((load(history) if history.exists() else []) + [event])[-512:]
            )
            if obs["error"] in ("DOUBLE_CLICK_TARGET_CHANGED", "DOUBLE_CLICK_MISSED"):
                raise Error(
                    obs["error"],
                    **event,
                    applied=True,
                    clicks_completed=1,
                    hint="Inspect the new UI before sending further input",
                )
            if obs["error"]:
                raise Error(obs["error"], **event)
            if op == "stop":
                (self.path / "closed").touch()
                child = CHILDREN.pop(self.id, None)
                if child:
                    child.wait(timeout=15)
            if params.get("layer"):
                from PIL import Image

                size = obs["width"], obs["height"]
                image = Image.frombytes("RGBA", size, part("rgba").read_bytes())
                if obs["overlay"]:
                    image.alpha_composite(
                        Image.frombytes("RGBA", size, part("overlay").read_bytes())
                    )
                obs["_image"] = image
            if op == "observe" and obs["paused"] and not self.info["window"]:
                import copy

                if len(self.cache) >= 4:
                    self.cache.clear()
                self.cache[key] = copy.deepcopy(obs)
                if not fresh:
                    if "_image" in obs:
                        pixels.write_bytes(obs["_image"].tobytes())
                    atomic(
                        memo,
                        {
                            "key": key,
                            "next": seq + 1,
                            "data": {k: v for k, v in obs.items() if k != "_image"},
                        },
                    )
            return obs
        finally:
            atomic(seqfile, seq + 1)
            for file in self.path.glob(f"{seq}.*"):
                file.unlink()


def select(obs, selector, multiple=False, include_hidden=False):
    nodes = {n["id"]: n for n in obs["nodes"]}

    def matches_node(node, query):
        if isinstance(query, str):
            if query.startswith("@"):
                return query == node["ref"]
            return bool(query) and query in (
                node["key"],
                node["name"],
                node.get("legacy_key"),
                node.get("base_key"),
            )
        if not isinstance(query, dict) or not query:
            raise Error("INVALID_SELECTOR")
        for key, value in query.items():
            if key == "ancestor":
                if isinstance(value, dict) and "ancestor" in value:
                    raise Error("INVALID_SELECTOR")
                parent = nodes.get(node["parent"])
                while parent is not None and not matches_node(parent, value):
                    parent = nodes.get(parent["parent"])
                if parent is None:
                    return False
            elif (
                key == "key"
                and value
                and value in (node.get("legacy_key"), node.get("base_key"))
            ):
                continue
            elif key == "text":
                if not value or value not in (node.get("value"), node["name"]):
                    return False
            elif key not in node or node[key] != value:
                return False
        return True

    matches = [
        n
        for n in nodes.values()
        if (include_hidden or n["visible"]) and matches_node(n, selector)
    ]
    if multiple:
        return matches
    # A single control and its associated caption share the same name. Preserve
    # explicit label queries and ambiguity between different controls.
    if len(matches) == 2 and isinstance(selector, str):
        for target, label in (matches, reversed(matches)):
            if (
                target.get("label_id") == label["id"]
                and target["name"] == selector == label["name"]
            ):
                return target
    if len(matches) != 1:
        import difflib

        options = [n["key"] or n["name"] for n in obs["nodes"] if n["visible"]]
        raise Error(
            "AMBIGUOUS"
            if matches
            else "STALE_REF"
            if str(selector).startswith("@")
            or (
                isinstance(selector, dict)
                and "ref" in selector
                and not any(n["ref"] == selector["ref"] for n in nodes.values())
            )
            else "NOT_FOUND",
            candidates=[n["ref"] for n in matches[:10]]
            or difflib.get_close_matches(str(selector), options),
            hint="Refresh snapshot and scope to an owner",
        )
    return matches[0]
