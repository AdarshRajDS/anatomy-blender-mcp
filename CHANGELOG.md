# Changelog

## 2026-05-23

### Phase 1 groundwork
- Added `blender_scripts/export_utils.py` to centralize JSON-safe serialization, custom property extraction, matrix/vector serialization, bounding-box export, and JSON writing helpers for Blender-side scripts.
- Added `blender_scripts/scan_scene_full.py` to produce a study-grade full scene inventory from `Startup.blend` into `exports/scene_scan/`.
- Updated `blender_scripts/scan_z_anatomy.py` to reuse the shared export utilities instead of duplicating property serialization helpers.
- Added explicit `sys.path` bootstrapping in Blender scan scripts so shared local modules can be imported reliably when Blender runs them directly.
- Updated `scan_scene_full.py` to use `material.node_tree` for material-node detection, avoiding Blender 5.1 deprecation warnings from `Material.use_nodes`.
- Updated [config.py](C:/Users/Admin/Documents/blendermcp/config.py:1) with Phase 1 output locations:
  `SCENE_SCAN_DIR`, `MANIFESTS_DIR`, `PACKAGES_DIR`, and `SCAN_SCENE_FULL_SCRIPT`.

### Planned next phases
- Phase 2: annotation-focused scene scan
- Phase 3: study package export for a resolved anatomy target
- Phase 4: MCP tool support for study-grade package exports

### Phase 2 groundwork
- Added `blender_scripts/scan_annotations_full.py` to export annotation-like objects into `exports/scene_scan/annotations_full.json` and `exports/scene_scan/annotation_candidates.csv`.
- Added `SCAN_ANNOTATIONS_FULL_SCRIPT` to [config.py](C:/Users/Admin/Documents/blendermcp/config.py:1) for Phase 2 script discovery.
- Encoded initial annotation heuristics based on object suffixes (`.t`, `.j`, `.i`, `.s`, `.g`), object types (`FONT`, `EMPTY`), keyword matching, collection path hints, and nearest mesh-object linking.
- Hardened the annotation scan against problematic Blender text-body values so a single malformed text object does not abort the entire scan.

### Phase 3 groundwork
- Added `blender_scripts/export_study_package.py` to export a study-oriented anatomy package with:
  `anatomy.glb`, optional `anatomy_original_materials.glb`, filtered annotations, subset object/collection metadata, relations, query resolution, manifest, preview, and optional per-object GLBs.
- Added `EXPORT_STUDY_PACKAGE_SCRIPT` to [config.py](C:/Users/Admin/Documents/blendermcp/config.py:1) for upcoming MCP/server integration.
- Implemented preview isolation and direct-collection annotation filtering so package previews stay focused and annotation bundles avoid broad ancestor-system overmatching.
- Refined study-package selection so annotation marker/helper suffix objects stay out of exported anatomy geometry while parent-chain aware filtering keeps liver-owned labels and drops nearby non-liver false positives.

### Phase 4 groundwork
- Added `export_anatomy_package` to [server.py](C:/Users/Admin/Documents/blendermcp/server.py:1) so MCP clients can request full study packages directly from the server.
- Added shared server helpers for export preflight validation and viewer URL construction, and expanded runtime directory creation to cover `scene_scan`, `manifests`, and `packages`.
- Wired study-package MCP responses to return package manifest URLs, viewer URLs, preview URLs, selected objects/collections, annotation counts, and public URLs for each generated package file.

### MCP client chatbot
- Added a separate `mcp_lmstudio_chatbot/` app that acts as a thin MCP client in front of a local LM Studio model.
- Added [mcp_lmstudio_chatbot/app.py](C:/Users/Admin/Documents/blendermcp/mcp_lmstudio_chatbot/app.py:1) to launch [server.py](C:/Users/Admin/Documents/blendermcp/server.py:1) over MCP stdio, list tools, expose them to LM Studio as function tools, and execute anatomy actions only through MCP.
- Added a lightweight browser UI under `mcp_lmstudio_chatbot/static/` plus `start.ps1`, `.env.example`, and local setup docs.
- Added local URL rewriting and static mounts for `/viewer` and `/exports` so tool-returned viewer and package links can be opened directly from the chatbot app.

### Timeout tuning
- Moved Blender export timeouts into [config.py](C:/Users/Admin/Documents/blendermcp/config.py:1) as `BLENDER_EXPORT_TIMEOUT_SECONDS` and `BLENDER_STUDY_PACKAGE_TIMEOUT_SECONDS`.
- Raised the default lightweight export timeout from `180` to `300` seconds.
- Raised the default study-package timeout from `300` to `900` seconds for heavier structures like thalamus and brain.
- Updated [server.py](C:/Users/Admin/Documents/blendermcp/server.py:1) to use the configurable timeout constants and include the actual timeout value in timeout log entries and MCP error responses.

### Timing instrumentation
- Added stage-by-stage timing events to [blender_scripts/export_part.py](C:/Users/Admin/Documents/blendermcp/blender_scripts/export_part.py:1) and [blender_scripts/export_study_package.py](C:/Users/Admin/Documents/blendermcp/blender_scripts/export_study_package.py:1).
- Blender export scripts now emit flushed JSON timing records during long-running stages and include final `timings` data in successful results.
- Updated [server.py](C:/Users/Admin/Documents/blendermcp/server.py:1) to parse those timing events, attach them to success responses, and preserve partial timing data in timeout/error responses and export logs.

### Cache and preview controls
- Added durable timing sidecar files for both lightweight exports and study-package exports so partial stage data can survive Blender timeouts.
- Added cache directories under `exports/cache/` and wired [server.py](C:/Users/Admin/Documents/blendermcp/server.py:1) to return cached anatomy exports and cached study packages when an exact option match already exists.
- Added `include_preview` to `export_anatomy_package` and made study-package preview generation optional so heavy exports can skip synchronous rendering by default.

### Blend load timing
- Changed MCP-triggered Blender commands to start with `--factory-startup` and pass `Startup.blend` into export scripts through `--blend-path`.
- Updated [blender_scripts/export_part.py](C:/Users/Admin/Documents/blendermcp/blender_scripts/export_part.py:1) and [blender_scripts/export_study_package.py](C:/Users/Admin/Documents/blendermcp/blender_scripts/export_study_package.py:1) to explicitly time `bpy.ops.wm.open_mainfile(...)`.
- This makes `.blend` cold-load time visible in timing sidecars and timeout logs before object gathering or GLB export begins.
- Added server-side timing sidecar writes immediately before launching Blender, plus the exact Blender command and repo working directory, so timeout logs can distinguish Blender startup hangs from Python script execution hangs.

### Viewer and annotation cleanup
- Updated [viewer/viewer.js](C:/Users/Admin/Documents/blendermcp/viewer/viewer.js:1) to support study-package annotations that use `id`/`label` without an `index`, preventing `undefined` badges.
- Added study-package annotation deduplication in [blender_scripts/export_study_package.py](C:/Users/Admin/Documents/blendermcp/blender_scripts/export_study_package.py:1), preferring text label objects over marker objects when both share the same visible label.
- Updated study-package viewer URLs in [server.py](C:/Users/Admin/Documents/blendermcp/server.py:1) to prefer `anatomy_original_materials.glb` when available, so the viewer loads original Blender materials instead of the clean material export.

### Study package visual quality
- Added fallback anatomical materials in [blender_scripts/export_study_package.py](C:/Users/Admin/Documents/blendermcp/blender_scripts/export_study_package.py:1) for selected meshes whose source materials are missing or nearly white.
- Tightened study-package annotation filtering so nearby annotations are not included solely from nearest-object proximity unless they also share target parentage or collection context.
- Added `CACHE_SCHEMA_VERSION` to [config.py](C:/Users/Admin/Documents/blendermcp/config.py:1) so exporter changes can bypass stale cached packages without deleting existing cache folders.
- Updated [mcp_lmstudio_chatbot/app.py](C:/Users/Admin/Documents/blendermcp/mcp_lmstudio_chatbot/app.py:1) to rewrite every nested `localhost:8123` URL to the chatbot host, fixing mixed-port viewer links.
- URL-encoded nested `model` and `annotations` values in [server.py](C:/Users/Admin/Documents/blendermcp/server.py:1) viewer URLs so copied links do not turn query strings into invalid static-file paths.
