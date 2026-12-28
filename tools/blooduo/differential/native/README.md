# Native ClassicUO differential harness on macOS

Use an interactive Mac desktop, the .NET 10 SDK, initialized submodules and
a local Ultima Online installation. The test uses synthetic world entry.
No shard login or RunUO server is required.

From the repository root, adjust the asset path as needed.

```sh
export PATH="$HOME/.dotnet:$HOME/.blood/bin:$PATH"
export BLOODUO_DATA_DIR="$HOME/Downloads/Ultima Online Classic"
python3 tools/blooduo/differential/cli.py probe-native
python3 tools/blooduo/differential/cli.py run tools/blooduo/differential/cases/drag-threshold --output /tmp/classicuo-drag --runs 2
```

To isolate the C# side, use the same Python runner without launching Blood.

```sh
PYTHONPATH=tools/blooduo/differential python3 - <<'NATIVE'
from runner import run_native_case
result = run_native_case("tools/blooduo/differential/cases/drag-threshold", "/tmp/classicuo-only")
print(result)
raise SystemExit(result["status"] != "completed")
NATIVE
```

The runner builds with `-p:BloodUoDiffHarness=true` and launches
`dotnet reference/ClassicUO/bin/Debug/net10.0/cuo.dll`. It passes the bundle client version,
local data path and a fresh temporary settings and profile directory.
The test build enables JSON reflection and replaces the x86-64 plugin bridge
with inactive callbacks. Regular builds keep their original plugin support.
Input uses logical coordinates without moving the desktop pointer.

A completed native run produces `metadata.json` and `observations.jsonl`.
A blocked run records the failing step in `native-blocked.json`. Read
`report.html` or `report.json` for the combined result. A nonzero comparison
exit can mean the two streams differ even though both clients ran.

The supported starting scene is the synthetic world player with a start
pick. The harness does not construct additional mobiles, raised statics or
backpack contents for the overlap and gold fixtures. The viewport and asset
labels reflect the requested configuration. This does not validate native
Retina pixel equivalence. Full state schemas still differ between clients.
