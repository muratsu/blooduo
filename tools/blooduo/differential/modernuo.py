"""Private loopback-only ModernUO instance used solely while recording.

The launcher also injects the committed local-only ``server_src/LabSetup.cs``
template into the ignored ModernUO checkout, can stage a named recording setup
before world entry, and can reset the local world save to a clean state.
"""

import contextlib
import hashlib
import json
import os
import pty
import shutil
import signal
import socket
import subprocess
import time
from pathlib import Path

try:
    import server_setups
except ImportError:  # imported as a package without the differential dir on sys.path
    from . import server_setups

ROOT = Path(__file__).resolve().parents[3]
HOME = ROOT / ".local-differential"
SERVER = HOME / "ModernUO"
DIST = SERVER / "Distribution"
PIN = "ad44b97a5866980a979b342c2ddaefdfcaf0e074"
PORT = 25934
SDK = HOME / "dotnet"
CONFIG = DIST / "Configuration/modernuo.json"

LAB_SOURCE = Path(__file__).resolve().parent / "server_src/LabSetup.cs"
LAB_TARGET = Path("Projects/UOContent/BloodUOLab/LabSetup.cs")
LAB_STAMP = HOME / "lab-build.json"


class SetupBlocked(RuntimeError):
    """Raised when a requested server setup was not staged or did not complete."""


def environment(setup_id=None, outcome=None, extra_env=None):
    values = dict(
        os.environ,
        DOTNET_ROOT=str(SDK),
        PATH=f"{SDK}:{os.environ['PATH']}",
        DYLD_FALLBACK_LIBRARY_PATH="/opt/homebrew/lib:/usr/local/lib:/usr/lib",
        DOTNET_CLI_TELEMETRY_OPTOUT="1",
    )
    for key in ("BLOODUO_LAB_SETUP", "BLOODUO_LAB_OUTCOME", "BLOODUO_LAB_SELFTEST"):
        values.pop(key, None)
    if setup_id is not None:
        values["BLOODUO_LAB_SETUP"] = str(setup_id)
        values["BLOODUO_LAB_OUTCOME"] = str(outcome)
    if extra_env:
        values.update({str(k): str(v) for k, v in extra_env.items()})
    return values


def _source_digest(source=None):
    path = Path(source or LAB_SOURCE)
    if not path.is_file():
        raise RuntimeError(f"Missing lab server source template: {path}")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def install_lab_source(server=None, source=None):
    """Install the managed LabSetup.cs into the private ModernUO checkout.

    Only the single managed file under Projects/UOContent/BloodUOLab/ is
    written; no existing ModernUO source file is modified.  Returns True when
    the installed file changed.
    """
    checkout = Path(server or SERVER)
    template = Path(source or LAB_SOURCE)
    if not template.is_file():
        raise RuntimeError(f"Missing lab server source template: {template}")
    target = checkout / LAB_TARGET
    content = template.read_bytes()
    if target.is_file() and target.read_bytes() == content:
        return False
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(content)
    return True


def _build_is_current():
    if not (DIST / "ModernUO.dll").is_file() or not (DIST / "Assemblies/UOContent.dll").is_file():
        return False
    if not LAB_STAMP.is_file():
        return False
    try:
        stamp = json.loads(LAB_STAMP.read_text())
    except (OSError, ValueError):
        return False
    return stamp == {"pin": PIN, "source_sha256": _source_digest()}


def build_server():
    subprocess.run(
        [SDK / "dotnet", "build", "Projects/Application", "-c", "Release"],
        cwd=SERVER,
        env=environment(),
        check=True,
    )
    LAB_STAMP.write_text(
        json.dumps({"pin": PIN, "source_sha256": _source_digest()}, sort_keys=True) + "\n"
    )


def _ensure_config(data):
    if not CONFIG.exists():
        CONFIG.parent.mkdir(exist_ok=True)
        CONFIG.write_text(
            json.dumps(
                {
                    "assemblyDirectories": [],
                    "dataDirectories": [str(data)],
                    "listeners": [f"127.0.0.1:{PORT}"],
                    "settings": {
                        "pingServer.enabled": "false",
                        "serverListing.address": "127.0.0.1",
                        "serverListing.autoDetect": "false",
                        "serverListing.serverName": "BloodUO Lab",
                        "pathfinding.prebakeMaps": "false",
                        "accountHandler.enableAutoAccountCreation": "true",
                    },
                },
                indent=2,
            )
        )


def setup(data, *, force=False):
    HOME.mkdir(mode=0o700, exist_ok=True)
    HOME.chmod(0o700)
    if not SERVER.exists():
        subprocess.run(
            ["git", "clone", "https://github.com/modernuo/ModernUO.git", SERVER],
            check=True,
        )
        subprocess.run(["git", "checkout", "--detach", PIN], cwd=SERVER, check=True)
    if (
        subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=SERVER, text=True
        ).strip()
        != PIN
    ):
        raise RuntimeError("Unexpected ModernUO revision in private checkout")
    changed = install_lab_source()
    _ensure_config(data)
    if force or changed or not _build_is_current():
        build_server()


def ensure_ready(data):
    """Make sure the private server build matches the committed lab template."""
    if (
        not SERVER.exists()
        or not CONFIG.exists()
        or install_lab_source()
        or not _build_is_current()
    ):
        setup(data)


def clean_world_path():
    """Return the private world save directory the lab resets between cases."""
    config = json.loads(CONFIG.read_text())
    save_path = config.get("settings", {}).get("world.savePath", "Saves")
    saves = (DIST / save_path).resolve()
    dist = DIST.resolve()
    if saves == dist or dist not in saves.parents:
        raise RuntimeError(f"Refusing to reset save path outside Distribution: {saves}")
    return saves


def reset_world():
    """Remove the private ModernUO world save so the next boot is a clean world.

    Only the lab's own save directory under the private checkout is removed;
    captures, recordings, credentials and user files are never touched.
    """
    saves = clean_world_path()
    if saves.exists():
        if saves.is_symlink() or not saves.is_dir():
            raise RuntimeError(f"Refusing to reset non-directory save path: {saves}")
        shutil.rmtree(saves)
    return saves


def _stop_process(proc):
    if proc.poll() is None:
        proc.send_signal(signal.SIGINT)
        try:
            proc.wait(timeout=12)
        except subprocess.TimeoutExpired:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)


def _wait_for_listener(proc, master, log_path):
    deadline = time.monotonic() + 90
    sent = {}
    while time.monotonic() < deadline and proc.poll() is None:
        text = log_path.read_text(errors="replace")
        now = time.monotonic()
        for prompt, answer in [
            ("Please choose an expansion", b"\n"),
            ("and enter to toggle", b"\n"),
            ("create the owner account now", b"n\n"),
        ]:
            if prompt not in text:
                continue
            last = sent.get(prompt)
            # The console input pump reads lines on a background thread; a
            # prompt answer written before AccountPrompt registers can be
            # consumed as an unknown console command. Retry the idempotent
            # owner-account decline until the listener starts.
            retry = (
                prompt == "create the owner account now"
                and last is not None
                and now - last >= 0.5
            )
            if last is None or retry:
                try:
                    os.write(master, answer)
                except OSError:
                    pass
                sent[prompt] = now
        if f"Listening: 127.0.0.1:{PORT}" in text:
            with socket.socket() as sock:
                if sock.connect_ex(("127.0.0.1", PORT)) == 0:
                    return
        time.sleep(0.2)
    raise RuntimeError(f"ModernUO startup failed. See {log_path}")


def _read_outcome(path):
    try:
        return json.loads(Path(path).read_text())
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        return None


def _setup_problem(setup_id, outcome_path, *, require_triggers, required_triggers=None):
    outcome = _read_outcome(outcome_path)
    if outcome is None:
        return (
            f"Setup {setup_id} was not applied; recording blocked "
            f"(missing setup outcome {outcome_path})"
        )
    problems = server_setups.validate_outcome(
        outcome,
        setup_id,
        require_triggers=require_triggers,
        required_triggers=required_triggers,
    )
    if problems:
        return f"Setup {setup_id} blocked: " + "; ".join(problems)
    return None


def _outcome_path(setup_id, outcome):
    if outcome is not None:
        path = Path(outcome)
        path.parent.mkdir(parents=True, exist_ok=True)
        return path
    path = HOME / "setups" / str(setup_id) / "outcome.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _resolve_setup(setup_id):
    if setup_id is None:
        setup_id = os.environ.get("BLOODUO_LAB_SETUP") or None
    if setup_id is None:
        return None
    setup_id = str(setup_id)
    try:
        server_setups.definition(setup_id)
    except ValueError as error:
        raise SetupBlocked(str(error)) from error
    return setup_id


def run_selftest(data, setup_id, outcome=None, *, reset=True, extra_env=None):
    """Boot ModernUO with the setup self-test hook and return its outcome.

    The server creates a temporary PlayerMobile, stages the setup, writes the
    outcome and exits.  Used by live loopback tests to verify a setup twice
    from a clean world without a client connection.
    """
    setup_id = _resolve_setup(setup_id)
    if setup_id is None:
        raise ValueError("setup_id is required")
    ensure_ready(data)
    config = json.loads(CONFIG.read_text())
    if (
        config["listeners"] != [f"127.0.0.1:{PORT}"]
        or config["settings"]["pingServer.enabled"] != "false"
        or config["settings"]["serverListing.address"] != "127.0.0.1"
        or config["dataDirectories"] != [str(data)]
    ):
        raise RuntimeError("Local lab listener or asset configuration changed")
    if reset:
        reset_world()
    outcome_path = _outcome_path(setup_id, outcome)
    outcome_path.unlink(missing_ok=True)
    env = environment(
        setup_id,
        outcome_path,
        {"BLOODUO_LAB_SELFTEST": "1", **(extra_env or {})},
    )
    with socket.socket() as probe:
        if hasattr(probe, "setsockopt"):
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        probe.bind(("127.0.0.1", PORT))
    master, slave = pty.openpty()
    log_path = HOME / "server.log"
    with log_path.open("wb", buffering=0) as log:
        proc = subprocess.Popen(
            [SDK / "dotnet", "ModernUO.dll"],
            cwd=DIST,
            env=env,
            stdin=slave,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        os.close(slave)
        try:
            _wait_for_listener(proc, master, log_path)
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline and proc.poll() is None:
                time.sleep(0.1)
            if proc.poll() is None:
                _stop_process(proc)
        finally:
            _stop_process(proc)
            os.close(master)
    result = _read_outcome(outcome_path)
    if result is None:
        raise RuntimeError(f"ModernUO self-test wrote no outcome. See {log_path}")
    return result


@contextlib.contextmanager
def running(
    data,
    setup_id=None,
    outcome=None,
    *,
    reset=None,
    require_triggers=True,
    required_triggers=None,
    extra_env=None,
):
    """Run the private ModernUO server on loopback.

    When ``setup_id`` is supplied the server stages that setup before world
    entry, writes its outcome to ``outcome`` (default
    ``.local-differential/setups/<id>/outcome.json``) and the context raises
    ``SetupBlocked`` on exit if the setup was not ready or its required triggers
    did not fire.  A clean world save is used by default when a setup is
    requested.
    """
    setup_id = _resolve_setup(setup_id)
    ensure_ready(data)
    config = json.loads(CONFIG.read_text())
    if (
        config["listeners"] != [f"127.0.0.1:{PORT}"]
        or config["settings"]["pingServer.enabled"] != "false"
        or config["settings"]["serverListing.address"] != "127.0.0.1"
        or config["dataDirectories"] != [str(data)]
    ):
        raise RuntimeError("Local lab listener or asset configuration changed")
    if reset is None:
        reset = setup_id is not None
    if reset:
        reset_world()
    outcome_path = None
    if setup_id is not None:
        outcome_path = _outcome_path(setup_id, outcome)
        outcome_path.unlink(missing_ok=True)
    with socket.socket() as probe:
        if hasattr(probe, "setsockopt"):
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        probe.bind(("127.0.0.1", PORT))
    master, slave = pty.openpty()
    log_path = HOME / "server.log"
    error = None
    started = False
    with log_path.open("wb", buffering=0) as log:
        proc = subprocess.Popen(
            [SDK / "dotnet", "ModernUO.dll"],
            cwd=DIST,
            env=environment(setup_id, outcome_path, extra_env),
            stdin=slave,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        os.close(slave)
        try:
            _wait_for_listener(proc, master, log_path)
            started = True
            try:
                yield proc
            except BaseException as exc:  # noqa: BLE001 - preserve and annotate failures
                error = exc
                raise
            finally:
                _stop_process(proc)
        finally:
            if proc.poll() is None:
                _stop_process(proc)
            os.close(master)
            if setup_id is not None and started:
                problem = _setup_problem(
                    setup_id,
                    outcome_path,
                    require_triggers=require_triggers,
                    required_triggers=required_triggers,
                )
                if problem:
                    blocked = SetupBlocked(problem)
                    if error is not None:
                        raise blocked from error
                    raise blocked
