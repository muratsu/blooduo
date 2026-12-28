# ClassicUO reference

This directory preserves the C# client, its solution, tests, native libraries
and tooling for comparison with [BloodUO](../../README.md). The workflows under
`.github/` are archived here and do not run on GitHub. The C# client includes
test hooks used to capture and replay behavior.

You can read the source without fetching submodules. To build the comparison
client, install the .NET 10 SDK and run these commands from the repository root.

```sh
git submodule update --init --recursive -- reference/ClassicUO/external
dotnet build reference/ClassicUO/src/ClassicUO.Client -c Debug \
  -p:BloodUoDiffHarness=true -p:BloodUoLocalLab=true
```

The local lab uses `reference/ClassicUO/bin/Differential/net10.0/cuo.dll`.
See the [differential testing guide](../../tools/blooduo/differential/README.md)
for recording and replay. Ordinary BloodUO builds and tests need none of these steps.
