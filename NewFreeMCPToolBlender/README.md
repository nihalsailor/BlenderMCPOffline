# 🎨 Free Blender MCP (100% Offline & Local)

[![Blender 3.0+](https://img.shields.io/badge/Blender-3.0%2B-orange.svg)](https://www.blender.org/)
[![MCP](https://img.shields.io/badge/Protocol-MCP-blue.svg)](https://modelcontextprotocol.io/)
[![100% Offline](https://img.shields.io/badge/Privacy-100%25%20Offline-success.svg)](#-privacy--offline-guarantee)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

A high-performance, private, and **100% offline Model Context Protocol (MCP)** integration for **Blender**.

Connect any AI assistant (**Antigravity**, **Claude Desktop**, **Cursor**, **Cline**, **VS Code**, etc.) directly to your active Blender session to build 3D scenes, write procedural shaders, inspect geometry, and capture real-time viewport renders—with **zero external cloud API calls, zero telemetry, and zero cost**.

---

## 🌟 Key Highlights

- 🔒 **100% Offline & Privacy-First**: All communication happens strictly over `localhost` (`127.0.0.1`). No cloud servers, no telemetry, no tracking.
- 💰 **100% Free**: No third-party API keys, paid credits, or subscription tiers required.
- ⚡ **Lightweight & Thread-Safe**: Pure Python socket bridge running smoothly inside Blender's main event loop via `bpy.app.timers`.
- 📸 **Direct Viewport Screenshots**: Instant real-time 3D viewport captures returned directly into the AI's context for visual inspection.
- 🛠️ **Full Blender Python (`bpy`) Control**: Procedural modeling, materials, lighting, animations, modifiers, constraints, physics, and camera control.
- 📂 **Local File Management**: Seamless import and export of `.obj`, `.fbx`, `.gltf`, `.glb`, `.stl`, `.ply`, and local image textures.

---

## 📁 Project Structure

```text
NewFreeMCPToolBlender/
├── addon.py               # Blender Addon (runs local socket server inside Blender)
├── pyproject.toml         # FastMCP Python project setup
├── requirements.txt       # Minimal dependencies (mcp, pillow)
├── main.py                # FastMCP server launcher
├── README.md              # Full installation & setup documentation
└── src/
    └── free_blender_mcp/
        ├── __init__.py
        └── server.py      # FastMCP tool definitions (100% local)
```

---

## 🛠️ Included Offline Tools

| Tool | Purpose |
|---|---|
| `execute_blender_code` | Runs arbitrary Python / `bpy` scripts inside Blender locally (create procedural meshes, materials, modifiers, animations, lights, cameras, etc.). |
| `get_scene_info` | Reads full scene hierarchy, object lists, vertex/poly counts, active materials, collections, and render settings. |
| `get_object_info` | Deep inspection of any object's geometry, modifier stack, material nodes, constraints, and transforms. |
| `get_viewport_screenshot` | Captures real-time 3D viewport screenshots locally and returns them directly to the AI without uploading anywhere. |
| `render_scene` | Triggers local still or animation renders using Cycles or EEVEE to your local disk. |
| `import_local_asset` | Imports `.fbx`, `.obj`, `.gltf`, `.glb`, `.stl`, `.ply`, `.blend`, or local textures directly from disk. |
| `export_local_scene` | Exports your scene or selected models to local formats (`.gltf`, `.glb`, `.obj`, `.fbx`, `.stl`, `.ply`). |

---

## 🚀 Quick Setup Guide

### 1. In Blender (Install & Start Add-on)

1. Open **Blender** (version 3.0 or newer).
2. Go to **Edit** > **Preferences** > **Add-ons**.
3. Click **Install...** (top right) and select `addon.py` from this project folder (`NewFreeMCPToolBlender/addon.py`).
4. Enable the checkbox for **"Free Blender MCP (Offline)"**.
5. In Blender's 3D Viewport, press `N` to open the sidebar, click the **FreeBlenderMCP** tab, and click **Start Server** (default port: `9876`).

> **Tip**: Alternatively, you can open Blender's **Scripting** tab, open `addon.py`, and click **Run Script**.

---

### 2. In your MCP Client Configuration

Add the server entry to your MCP client's configuration file (e.g. `claude_desktop_config.json`, Cursor MCP settings, or Antigravity settings):

#### Option A: Using `uv` (Recommended)

```json
{
  "mcpServers": {
    "free-blender": {
      "command": "uv",
      "args": [
        "run",
        "--directory",
        "C:/Developments/AI/OffilenBlenderMCP/NewFreeMCPToolBlender",
        "python",
        "main.py"
      ]
    }
  }
}
```

#### Option B: Using Python Virtual Environment (`venv`)

1. Create and activate a virtual environment:
   ```bash
   cd C:\Developments\AI\OffilenBlenderMCP\NewFreeMCPToolBlender
   python -m venv .venv
   .venv\Scripts\activate
   pip install -r requirements.txt
   pip install -e .
   ```

2. Add this configuration to your client:
   ```json
   {
     "mcpServers": {
       "free-blender": {
         "command": "C:/Developments/AI/OffilenBlenderMCP/NewFreeMCPToolBlender/.venv/Scripts/python.exe",
         "args": [
           "C:/Developments/AI/OffilenBlenderMCP/NewFreeMCPToolBlender/main.py"
         ]
       }
     }
   }
   ```

---

## 💡 Example Prompt Ideas

Once connected, you can prompt your AI with natural language requests:

- 🏝️ **Procedural Scene Generation**:
  > *"Create a low-poly tropical island with stylized water, palm trees, and warm sunset lighting in Blender."*
- 🎨 **Shading & Materials**:
  > *"Create a procedural brushed copper material with custom roughness and assign it to the selected object."*
- 📸 **Visual Inspection**:
  > *"Inspect the active scene, take a viewport screenshot, and verify the camera angle and lighting balance."*
- ⚙️ **Modifiers & Geometry**:
  > *"Add a Bevel modifier and a Subdivision Surface modifier to the active mesh and enable smooth shading."*
- 📂 **Local Asset Pipeline**:
  > *"Import the model from `C:/Assets/character.fbx`, position it at `(0, 0, 0)`, and export the final scene as a `.glb` file."*
- 🎬 **Rendering**:
  > *"Configure Cycles with 128 samples and render the current frame to `C:/Renders/shot_01.png`."*

---

## ⚙️ Environment Variables (Optional)

If you customize the host or port in Blender's addon UI, you can configure matching environment variables:

| Variable | Default | Description |
|---|---|---|
| `BLENDER_HOST` | `127.0.0.1` | Local IP address for the Blender socket server |
| `BLENDER_PORT` | `9876` | TCP port for the Blender socket server |

---

## 🔒 Privacy & Offline Guarantee

- **No Remote Calls**: The MCP server and Blender addon communicate purely via local loopback sockets (`127.0.0.1`).
- **No Cloud Dependencies**: No external APIs or accounts are accessed.
- **Your Files Stay Local**: Images, 3D assets, and renders remain strictly on your local disk.

---

## 📄 License

This project is open source and available under the [MIT License](LICENSE).
