# Implementation checklist

[Roadmap](README.md) · [Runtime design](runtime.md) · [Verification](testing.md)

Unchecked items include partial implementations and features still awaiting test coverage. Each number identifies one deliverable. Check an item when its behavior is documented and exercised by a test. Existing Blood helpers count as building blocks. The checklist tracks what a caller can use through the proposed interface.

## Phase 1 — Runtime and transport

- [x] 1. Add an opt-in embedded debug server to both interactive loops.
- [x] 2. Provide local IPC with a private socket or authenticated loopback transport.
- [x] 3. Define versioned JSON Lines requests, responses and events.
- [x] 4. Provide a CLI that attaches repeatedly to a long-lived game session.
- [x] 5. Discover running instances and remove obsolete discovery entries safely.
- [x] 6. Select clients explicitly and isolate simultaneous runs and artifacts.
- [x] 7. Drain a bounded command queue on the game thread at a defined point in each tick.
- [x] 8. Correlate requests, return structured errors and distinguish execution from observation failures.
- [x] 9. Report supported commands, modes, backends, protocol versions and limits.
- [x] 10. Execute ordered batches with per-step results and stop-on-error behavior.
- [x] 11. Disable the server by default and avoid extra frame copies or tree traversal when disabled.
- [ ] 12. Redact credentials before serialization, logging, recording or exporting artifacts.

## Phase 2 — Semantic accessibility

- [x] 13. Normalize LoginUi, character creation, in-game UI and server gumps into one tree format.
- [x] 14. Issue short session-scoped element references such as @e12.
- [x] 15. Assign stable semantic keys to known controls and scoped identities to dynamic entries.
- [x] 16. Map each control kind to a role, including windows, labels, lists, tabs, fields and items.
- [x] 17. Name unlabeled graphics using explicit metadata, associated labels or known asset mappings.
- [x] 18. Report effective visibility, enablement, focus, hover, selection, checked state and safe values.
- [x] 19. Expose local, screen and clipped bounds, scaling and an actionable point.
- [x] 20. Preserve parentage, owning gump, pages, layers and stacking order.
- [x] 21. List supported actions and their parameters per node.
- [x] 22. Explain actionability using the same checks as input dispatch.
- [x] 23. Identify blockers including modals, overlapping siblings and clipping ancestors.
- [x] 24. Resolve selectors by reference, key, role, name, text, graphic, kind and ancestor.
- [x] 25. Provide a compact view of actionable nodes with enough context to distinguish them.
- [x] 26. Offer a full tree including decorative, hidden and inactive-page nodes on request.
- [x] 27. Return additions, changes and removals since a snapshot revision.
- [ ] 28. Link controls to package, file and constructor or server layout origin.
- [x] 29. Audit every control kind and fixture for missing names, unsupported actions and unreachable nodes.
  - `blooduo audit --fixtures` checks ten offline fixture trees covering all 25 control kinds. The gallery scenario exercises scroll flag movement, dropdown selection and a cropped capture.
- [x] 30. Reject stale references after disposal, replacement, slot reuse or scene changes.

## Phase 3 — Input

- [x] 31. Click through pointer movement, press and release using normal hit testing.
- [x] 32. Double-click using the client's existing timing and distance rules.
- [x] 33. Right-click with normal close and context-menu behavior.
- [x] 34. Hover and expose tooltip state.
- [x] 35. Focus a field and report the resulting keyboard owner.
- [x] 36. Type Unicode through the text input path.
- [x] 37. Replace a field's contents while respecting edit restrictions.
- [x] 38. Clear editable fields and verify the result.
- [x] 39. Send keys and modifier combinations through normal shortcut handling.
- [x] 40. Support separate key-down and key-up events across ticks.
- [x] 41. Support separate pointer-down and pointer-up events with button selection.
- [x] 42. Drag and drop items and controls across valid targets.
- [x] 43. Route wheel events to the hovered scrollable region.
- [x] 44. Adjust sliders through their legal range and report the applied value.
- [x] 45. Select radio options and set checkboxes idempotently.
- [ ] 46. Move and resize supported windows through their handles.
- [x] 47. Accept viewport coordinates with explicit coordinate-space validation.
- [ ] 48. Execute timed sequences, gestures and concurrent held inputs.
- [ ] 49. Release automation-owned inputs and cancel incomplete gestures on reset or disconnect.
- [x] 50. Expose direct semantic activation separately and label it in traces.

## Phase 4 — Capture

- [x] 51. Capture on demand while the client continues running.
- [x] 52. Encode complete headless software frames as PNG.
- [x] 53. Capture the Metal world and matching UI overlay with correct presentation transforms.
- [x] 54. Crop a capture to the visible bounds of an element or gump.
- [x] 55. Crop to a validated rectangle in viewport pixels.
- [x] 56. Export UI alone with optional transparency.
- [x] 57. Export the world before UI composition.
- [x] 58. Annotate a copy with element references and bounds from the same observation.
- [ ] 59. Include or omit game cursor, drag and targeting indicators where available.
- [x] 60. Scale captures and return original dimensions and coordinate transforms.
- [x] 61. Offer bounded raw pixel output with format, stride and dimensions for local comparisons.
- [x] 62. Fingerprint frames so callers can skip unchanged images.
- [ ] 63. Cache identical capture variants within a frame and invalidate on relevant changes.
- [x] 64. Return pixels, tree and state stamped with one coherent observation ID.
- [x] 65. Compare two captures and report changed pixels, regions and a difference image.
- [x] 66. Mask sensitive regions before cropping, scaling, caching or publishing pixels.

## Phase 5 — Session and world

- [x] 67. Report scene, login step, popup and session lifecycle.
- [x] 68. Expose player position, direction, vitals and available stats.
- [x] 69. List loaded entities with filters, range limits and pagination.
- [x] 70. Traverse known containers, quantities, item properties and equipment without opening them.
- [x] 71. List open gumps, serials, server identifiers and active pages.
- [ ] 72. Report connection phase, pending work, available latency and disconnect reasons.
- [ ] 73. Inspect target cursor type, pending selection and cancellation.
- [x] 74. Report held item, drag source and current drop target.
- [ ] 75. Query recent journal entries and system messages with a bounded cursor.
- [ ] 76. Report camera origin, zoom and viewport transforms.
- [ ] 77. Project world objects to screen coordinates with visibility information.
- [ ] 78. Pick the UI or world target at a pixel and explain the result.
- [ ] 79. Use normal input to click, use, target and drag visible world objects.
- [ ] 80. Diff player, inventory, UI and world state by revision.
- [ ] 81. Offer read-only queries over allowlisted properties with explicit unavailable values.

## Phase 6 — Controlled execution

- [ ] 82. Inject a virtual clock into offline client timers and update paths.
- [x] 83. Pause and resume offline execution while keeping commands responsive.
- [x] 84. Step an exact number of simulation ticks and report presented frames separately.
- [x] 85. Advance virtual milliseconds with defined tick rounding.
- [ ] 86. Remove real-time pacing from offline headless runs.
- [ ] 87. Seed and record random inputs that affect a scenario.
- [x] 88. Run until a condition matches and report why progression stopped.
- [x] 89. Detect stable UI properties across ticks without waiting for the whole world to stop animating.
- [ ] 90. Inspect animation frames, tooltip delays and double-click thresholds at boundary times.
- [x] 91. Fingerprint canonical observable state at chosen ticks.
- [ ] 92. Limit ticks, wall time, output size and pending work, including cancellation.

## Phase 7 — Scenarios

- [x] 93. Wait for an element to exist, be visible or become actionable.
- [x] 94. Distinguish hidden, removed and no-longer-matching elements.
- [x] 95. Wait for a screen or session transition.
- [x] 96. Wait for a typed state comparison.
- [x] 97. Wait for an event after a specified sequence number.
- [x] 98. Assert text, focus, role, state, geometry and accessibility.
- [x] 99. Assert session, world, player and inventory conditions.
- [x] 100. Compare screenshots to approved baselines with masks and thresholds.
- [x] 101. Parse and validate versioned, declarative scenario files before running them.
- [x] 102. Provide login, character selection, in-game and server-gump fixtures.
- [x] 103. Run filtered suites with independent setup and cleanup.
- [x] 104. Capture a synchronized image, tree, state and recent diagnostics on failure.
- [x] 105. Explain timeouts with expected and last observed values, candidates and blockers.
- [x] 106. Emit machine-readable results, artifact paths, durations and meaningful exit codes.

## Phase 8 — Reproduction

- [x] 107. Record ordered inputs with their original tick, intra-tick order and semantic intent.
- [ ] 108. Record sanitized inbound session events with timing and schema versions.
- [ ] 109. Feed supported recorded packet fixtures into an offline transport with no external network.
- [ ] 110. Script loopback server responses, delays, disconnects and failure cases.
- [ ] 111. Save named offline checkpoints with bounded retention.
- [ ] 112. Restore offline state, timers, input ownership and fixture position.
- [ ] 113. Replay a selected range from a compatible checkpoint.
- [ ] 114. Maintain an opt-in rolling history bounded by time and bytes.
- [ ] 115. Export a sanitized reproduction bundle with manifest, actions, observations and environment metadata.
- [x] 116. Verify replay against recorded expectations and state fingerprints.
- [ ] 117. Identify the first divergent tick and report differing properties.
- [ ] 118. Generate an editable scenario from a human recording with stable selectors and assertions.

## Phase 9 — Rendering and layout

- [x] 119. Explain layout from local coordinates through ancestor transforms to final pixels.
- [ ] 120. Trace pointer routing, rejected candidates and the winning target.
- [ ] 121. Report drawing order and stacking conflicts.
- [x] 122. Show the clip chain and where an element was cropped.
- [ ] 123. Inspect texture identifiers, dimensions, lookup results and ownership.
- [ ] 124. Report missing art, gumps, fonts, placeholders and unexpected synthetic fallback.
- [ ] 125. Inspect hues, alpha and blending inputs.
- [ ] 126. Identify text overflow, truncation and font measurement mismatches.
- [x] 127. Detect empty bounds, zero opacity and off-screen placement.
- [ ] 128. Flag visible controls whose advertised interactions cannot reach them.
- [ ] 129. Trace draw commands back to controls or world objects on demand.
- [ ] 130. Inspect pixel RGBA and identify contributing draw operations where supported.
- [ ] 131. Compare software and Metal output from equivalent fixture states.
- [ ] 132. Run viewport, scale, aspect-ratio and resize matrices.
- [ ] 133. Maintain reviewed golden images and flag unintended visual changes.
- [ ] 134. Compare matched C# and Blood captures from the same data, state and viewport.

## Phase 10 — Diagnostics and performance

- [ ] 135. Query a bounded, structured log buffer by level, component and cursor.
- [ ] 136. Subscribe to UI, input, world and connection events with gap reporting.
- [ ] 137. Trace packet direction, type, size and timing without raw authentication payloads.
- [ ] 138. Correlate requests with input dispatch, UI events and resulting session changes.
- [ ] 139. Collect recoverable failures and rendering fallbacks that otherwise go unnoticed.
- [ ] 140. Measure update, network, world, UI, capture and presentation durations.
- [ ] 141. Report available draw counts, sprites, textures, gumps and UI nodes.
- [ ] 142. Sample available allocation, memory and resource counters.
- [ ] 143. Measure asset lookup hits, misses, decode costs and duplicate work.
- [ ] 144. Save bounded diagnostics when a configurable frame budget is exceeded.
- [ ] 145. Benchmark fixed scenarios and compare distributions across revisions.
- [ ] 146. Inspect emitted audio events and mixer activity without audible output.
- [ ] 147. Preserve the last safe observation and recent diagnostics for crash analysis.

## Phase 11 — Agent integration

- [x] 148. Implement an MCP adapter over the same runtime protocol as the CLI.
- [ ] 149. Provide a repository agent skill with discovery, inspection, action and recovery examples.
- [ ] 150. Offer compact observations, selected fields and explicit truncation markers.
- [x] 151. Combine action, bounded wait and resulting observation in a single request.
- [ ] 152. Publish machine-readable parameter, result and error schemas.
- [ ] 153. Suggest a useful next command on failure without silently retrying side effects.
- [ ] 154. Return nearby selector matches and scoped alternatives for ambiguity.
- [x] 155. Attach relevant evidence automatically to failed agent requests.
- [ ] 156. Link diagnostics to the responsible source or dynamic server control.
- [ ] 157. Enforce read-only inspection permissions in the runtime, including nested batches.

## Phase 12 — Iteration speed

- [ ] 158. Save launch profiles for data path, version, viewport, endpoint and mode.
- [x] 159. Resolve credentials through a protected local source without putting values in arguments or tracked files.
- [ ] 160. Reuse immutable assets across offline scenarios with data-version checks.
- [x] 161. Reset mutable simulation state without restarting the process.
- [ ] 162. Watch relevant source and fixture changes and rerun selected tests.
- [ ] 163. Rebuild, relaunch and restore a compatible offline scenario after code edits.
- [x] 164. Preview individual gumps in a fixture gallery independent of login.
  - `--playground` (also `blooduo launch --playground`) stages a black-backed offline demo world and cycles centered ported gumps with the persistent Prev/Next shell or Left/Right arrows.
- [ ] 165. Render isolated normal, focused, hovered, pressed, disabled and selected controls.
- [ ] 166. Produce local before, after and difference reports with links to failure evidence.
- [x] 167. Run isolated headless workers in parallel with separate state and output directories.
- [ ] 168. Provide an optional local inspector for tree, image, events and timings.
- [ ] 169. Reload supported UI resources, invalidate affected caches and report restart requirements.
- [ ] 170. Select tests from changed packages and recorded dependencies, with a full-suite fallback.
