# End-to-End Architecture

This repo turns a natural-language anatomy request into web-viewable anatomy files by combining a local chatbot, LM Studio, Model Context Protocol, Blender, and a browser viewer.

## System Diagram

```mermaid
flowchart TD
    User["User in browser chat UI"]
    ChatUI["mcp_lmstudio_chatbot/static<br/>index.html, app.js, styles.css"]
    ChatAPI["mcp_lmstudio_chatbot/app.py<br/>FastAPI chatbot backend"]
    LMStudio["LM Studio<br/>qwen2.5-7b-instruct-1m<br/>http://127.0.0.1:1234/v1"]
    MCPClient["MCP client bridge<br/>stdio_client + ClientSession"]
    MCPServer["server.py<br/>FastMCP server"]
    Resolver["Query resolver<br/>label_index/z_anatomy_index.json"]
    Cache["exports/cache<br/>cached GLB, annotations, previews, packages"]
    BlenderCLI["Blender background process<br/>Blender 5.1 + Startup.blend"]
    BlendFile["Z-Anatomy Startup.blend<br/>source geometry, hierarchy, annotations"]
    ExportPart["blender_scripts/export_part.py<br/>lightweight GLB + annotations"]
    ExportPackage["blender_scripts/export_study_package.py<br/>study package export"]
    SceneScan["blender_scripts/scan_scene_full.py<br/>full scene inventory"]
    AnnotationScan["blender_scripts/scan_annotations_full.py<br/>annotation inventory"]
    SceneOutputs["exports/scene_scan<br/>objects, collections, materials, relations, annotations"]
    Outputs["exports<br/>glb, annotations, preview, packages, timings"]
    Logs["logs/exports.log<br/>status, errors, timing events"]
    Viewer["viewer/index.html + viewer.js<br/>Three.js GLB viewer"]

    User --> ChatUI
    ChatUI -->|POST /api/chat| ChatAPI
    ChatAPI -->|OpenAI-compatible chat completion| LMStudio
    LMStudio -->|tool_calls| ChatAPI
    ChatAPI --> MCPClient
    MCPClient -->|MCP stdio| MCPServer

    MCPServer --> Resolver
    MCPServer -->|check exact option match| Cache
    Cache -->|cache hit| ChatAPI

    MCPServer -->|cache miss, subprocess.run| BlenderCLI
    BlenderCLI --> BlendFile
    BlenderCLI --> ExportPart
    BlenderCLI --> ExportPackage
    ExportPart --> Outputs
    ExportPackage --> Outputs
    ExportPackage --> Cache
    ExportPart --> Cache

    SceneScan --> BlendFile
    AnnotationScan --> BlendFile
    SceneScan --> SceneOutputs
    AnnotationScan --> SceneOutputs
    ExportPackage --> SceneOutputs

    MCPServer --> Logs
    MCPServer -->|viewer_url, package URLs, file URLs| ChatAPI
    ChatAPI --> ChatUI
    ChatUI --> Viewer
    Viewer --> Outputs
```

## Request Flow

```mermaid
sequenceDiagram
    participant U as User
    participant UI as Browser Chat UI
    participant API as FastAPI Chatbot
    participant LLM as LM Studio
    participant MCP as server.py MCP Server
    participant IDX as z_anatomy_index.json
    participant Cache as exports/cache
    participant B as Blender + Startup.blend
    participant V as Viewer

    U->>UI: "Export thalamus as a study package"
    UI->>API: POST /api/chat
    API->>LLM: messages + MCP-derived tool schemas
    LLM-->>API: tool_call export_anatomy_package
    API->>MCP: MCP call_tool(export_anatomy_package)
    MCP->>IDX: resolve "thalamus"
    IDX-->>MCP: match_type=collection, collection_names=["Thalamus"]
    MCP->>Cache: check exact package cache key
    alt cache hit
        Cache-->>MCP: package files already exist
    else cache miss
        MCP->>B: launch Blender background export
        B-->>MCP: GLB, annotations, metadata, timings, preview if requested
        MCP->>Cache: save successful export for reuse
    end
    MCP-->>API: structured tool result with URLs
    API->>LLM: tool result
    LLM-->>API: final answer
    API-->>UI: reply + used_tools
    UI->>V: open returned viewer_url
```

## Components

`mcp_lmstudio_chatbot/`

- `app.py` is the thin chatbot backend.
- It connects to LM Studio through the OpenAI-compatible API.
- It launches `server.py` as an MCP stdio server and calls tools through `ClientSession.call_tool`.
- It serves `/viewer` and `/exports` so returned URLs can be opened from the same local app.

`server.py`

- Exposes the MCP tools:
- `export_anatomy_part`: lightweight GLB + annotation JSON export.
- `export_anatomy_package`: study-grade package export.
- Resolves user terms through `label_index/z_anatomy_index.json`.
- Checks `exports/cache` before launching Blender.
- Starts Blender as a background subprocess on cache misses.
- Writes request status and timing data into `logs/exports.log`.

`config.py`

- Centralizes local paths for Blender, `Startup.blend`, exports, cache, logs, and scripts.
- Holds timeout settings:
- `BLENDER_EXPORT_TIMEOUT_SECONDS = 300`
- `BLENDER_STUDY_PACKAGE_TIMEOUT_SECONDS = 900`

`blender_scripts/`

- `scan_z_anatomy.py` creates the shallow search index.
- `scan_scene_full.py` creates full scene inventory JSON files.
- `scan_annotations_full.py` creates annotation candidate inventories.
- `export_part.py` exports the lightweight viewer artifact.
- `export_study_package.py` exports a study package with geometry, metadata, annotations, relations, manifest, and timing sidecar.
- `export_utils.py` contains shared JSON and Blender serialization helpers.

`exports/`

- `glb/`: lightweight exported models.
- `annotations/`: lightweight annotation sidecars.
- `preview/`: preview PNGs.
- `packages/`: study-grade package outputs.
- `scene_scan/`: full source scene inventories.
- `cache/`: reusable cached exports and packages.

`viewer/`

- Browser-based Three.js viewer.
- Loads `.glb` plus annotation JSON.
- Can be opened directly or through returned `viewer_url`.

## Data Products

Lightweight export:

```text
exports/glb/<export_id>.glb
exports/annotations/<export_id>.annotations.json
exports/preview/<export_id>.png optional
exports/glb/<export_id>.timings.json
```

Study package:

```text
exports/packages/<export_id>/
  anatomy.glb
  anatomy_original_materials.glb
  annotations.json
  objects.json
  collections.json
  relations.json
  query_resolution.json
  package_manifest.json
  timings.json
  preview.png optional
```

Scene scan:

```text
exports/scene_scan/
  scene_manifest.json
  collections_full.json
  objects_full.json
  materials_full.json
  relations_full.json
  annotations_full.json
  annotation_candidates.csv
```

## Current Performance Note

The MCP and chatbot layers are working. The current bottleneck is Blender-side export for large collection-based structures such as `Brain` or `Thalamus`.

The expensive path is:

```text
cold Blender launch
-> open full Startup.blend
-> gather collection objects
-> filter annotations and metadata
-> export GLB
-> optionally render preview
-> write package files
```

Recent mitigations:

- Study-package preview is optional and defaults to `false`.
- Successful exports are cached under `exports/cache`.
- Timing sidecars are written during export so partial progress can survive timeout.
- Timeout values are configurable in `config.py`.

Longer-term improvement:

- Keep Blender alive as a persistent worker process instead of cold-launching Blender for every MCP request.
