# Free Blender MCP Add-on (100% Offline & Local)
# Zero external network requests, zero telemetry, zero cloud dependencies.

bl_info = {
    "name": "Free Blender MCP (Offline)",
    "author": "SelfMadeMCP",
    "version": (1, 0, 0),
    "blender": (3, 0, 0),
    "location": "View3D > Sidebar > FreeBlenderMCP",
    "description": "Connect Blender to AI assistants locally and 100% offline via MCP",
    "category": "Interface",
}

import bpy
import mathutils
import json
import threading
import socket
import time
import tempfile
import traceback
import os
import sys
import io
import queue
from contextlib import redirect_stdout, redirect_stderr
from bpy.props import IntProperty, BoolProperty, StringProperty
from bpy.types import Panel, Operator, AddonPreferences


# ============================================================================
# Main Thread Task Dispatcher (Ensures Thread Safety with bpy API)
# ============================================================================

_task_queue = queue.Queue()
_timer_registered = False


def _process_main_thread_tasks():
    """Processes queued commands safely on Blender's main thread."""
    while not _task_queue.empty():
        try:
            task = _task_queue.get_nowait()
            func, args, kwargs, result_holder, event = task
            try:
                result_holder["result"] = func(*args, **kwargs)
                result_holder["success"] = True
            except Exception as e:
                result_holder["error"] = f"{str(e)}\n{traceback.format_exc()}"
                result_holder["success"] = False
            finally:
                event.set()
        except queue.Empty:
            break
        except Exception as e:
            print(f"[FreeBlenderMCP] Error in task dispatcher: {e}")

    return 0.02  # Re-run timer every 20ms


def run_in_main_thread(func, *args, **kwargs):
    """Execute a function inside Blender's main thread and wait for result."""
    event = threading.Event()
    result_holder = {"result": None, "error": None, "success": False}
    _task_queue.put((func, args, kwargs, result_holder, event))
    
    # Wait for completion (up to 120 seconds for heavy ops)
    finished = event.wait(timeout=120.0)
    if not finished:
        raise TimeoutError("Blender main thread operation timed out after 120s")

    if not result_holder["success"]:
        raise Exception(result_holder.get("error", "Unknown main thread execution error"))

    return result_holder["result"]


# ============================================================================
# Command Handlers (Executed on Main Thread)
# ============================================================================

class CommandExecutor:

    @staticmethod
    def execute_code(code: str) -> dict:
        """Executes arbitrary Python code within Blender."""
        stdout_capture = io.StringIO()
        stderr_capture = io.StringIO()

        exec_globals = {
            "bpy": bpy,
            "mathutils": mathutils,
            "context": bpy.context,
            "data": bpy.data,
            "ops": bpy.ops,
        }
        exec_locals = {}

        try:
            with redirect_stdout(stdout_capture), redirect_stderr(stderr_capture):
                # Try evaluating as an expression first
                try:
                    compiled = compile(code, "<mcp_code>", "eval")
                    res = eval(compiled, exec_globals, exec_locals)
                except SyntaxError:
                    # If not an expression, execute as script
                    compiled = compile(code, "<mcp_code>", "exec")
                    res = exec(compiled, exec_globals, exec_locals)

            out = stdout_capture.getvalue()
            err = stderr_capture.getvalue()

            combined_output = out
            if err:
                combined_output += ("\n" if combined_output else "") + f"[Stderr]: {err}"

            return {
                "status": "success",
                "output": combined_output,
                "result": str(res) if res is not None else ""
            }
        except Exception as e:
            tb = traceback.format_exc()
            out = stdout_capture.getvalue()
            return {
                "status": "error",
                "message": f"Execution error: {str(e)}\n\nTraceback:\n{tb}",
                "output": out
            }

    @staticmethod
    def get_scene_info() -> dict:
        """Collects scene details, hierarchy, materials, and active settings."""
        scene = bpy.context.scene
        if not scene:
            return {"error": "No active scene found"}

        # Camera
        camera_name = scene.camera.name if scene.camera else None

        # Render settings
        render_info = {
            "engine": scene.render.engine,
            "resolution_x": scene.render.resolution_x,
            "resolution_y": scene.render.resolution_y,
            "resolution_percentage": scene.render.resolution_percentage,
            "fps": scene.render.fps,
            "frame_current": scene.frame_current,
            "frame_start": scene.frame_start,
            "frame_end": scene.frame_end,
        }

        # Active & Selected Objects
        active_obj_name = bpy.context.active_object.name if bpy.context.active_object else None
        selected_obj_names = [obj.name for obj in bpy.context.selected_objects]

        # Collections
        collections_info = []
        for col in bpy.data.collections:
            collections_info.append({
                "name": col.name,
                "objects": [o.name for o in col.objects]
            })

        # All Objects Summary
        objects_info = []
        for obj in scene.objects:
            obj_data = {
                "name": obj.name,
                "type": obj.type,
                "location": [round(v, 4) for v in obj.location],
                "rotation_euler": [round(v, 4) for v in obj.rotation_euler],
                "scale": [round(v, 4) for v in obj.scale],
                "visible": not obj.hide_viewport and not obj.hide_get(),
                "materials": [slot.material.name for slot in obj.material_slots if slot.material]
            }

            if obj.type == 'MESH' and obj.data:
                obj_data["vertex_count"] = len(obj.data.vertices)
                obj_data["polygon_count"] = len(obj.data.polygons)
            elif obj.type == 'LIGHT' and obj.data:
                obj_data["light_type"] = obj.data.type
                obj_data["energy"] = obj.data.energy
            elif obj.type == 'CAMERA' and obj.data:
                obj_data["lens"] = obj.data.lens

            objects_info.append(obj_data)

        # Materials list
        materials_list = [mat.name for mat in bpy.data.materials]

        # World lighting
        world_info = {}
        if scene.world:
            world_info["name"] = scene.world.name
            if scene.world.node_tree:
                for node in scene.world.node_tree.nodes:
                    if node.type == 'BACKGROUND':
                        world_info["color"] = [round(v, 3) for v in node.inputs['Color'].default_value[:3]]
                        world_info["strength"] = round(node.inputs['Strength'].default_value, 3)
                        break

        return {
            "scene_name": scene.name,
            "render": render_info,
            "active_camera": camera_name,
            "active_object": active_obj_name,
            "selected_objects": selected_obj_names,
            "total_objects_count": len(scene.objects),
            "objects": objects_info,
            "collections": collections_info,
            "materials": materials_list,
            "world": world_info
        }

    @staticmethod
    def get_object_info(name: str) -> dict:
        """Retrieves comprehensive details for a specific object."""
        obj = bpy.data.objects.get(name)
        if not obj:
            return {"error": f"Object '{name}' not found in scene."}

        info = {
            "name": obj.name,
            "type": obj.type,
            "location": [round(v, 4) for v in obj.location],
            "rotation_euler": [round(v, 4) for v in obj.rotation_euler],
            "scale": [round(v, 4) for v in obj.scale],
            "dimensions": [round(v, 4) for v in obj.dimensions],
            "parent": obj.parent.name if obj.parent else None,
            "children": [c.name for c in obj.children],
            "visible_viewport": not obj.hide_viewport,
            "visible_render": not obj.hide_render,
            "material_slots": []
        }

        # Material slots
        for idx, slot in enumerate(obj.material_slots):
            slot_info = {"slot_index": idx, "material": None, "node_tree": []}
            if slot.material:
                slot_info["material"] = slot.material.name
                if slot.material.use_nodes and slot.material.node_tree:
                    slot_info["node_tree"] = [
                        {"name": n.name, "type": n.type} for n in slot.material.node_tree.nodes
                    ]
            info["material_slots"].append(slot_info)

        # Mesh specific
        if obj.type == 'MESH' and obj.data:
            mesh = obj.data
            info["mesh_stats"] = {
                "vertices": len(mesh.vertices),
                "edges": len(mesh.edges),
                "polygons": len(mesh.polygons),
                "materials_count": len(mesh.materials)
            }
            # Bounding box
            info["bounding_box"] = [[round(coord, 4) for coord in pt] for pt in obj.bound_box]

        # Light specific
        elif obj.type == 'LIGHT' and obj.data:
            light = obj.data
            info["light_data"] = {
                "type": light.type,
                "energy": light.energy,
                "color": [round(c, 4) for c in light.color],
                "specular_factor": getattr(light, "specular_factor", 1.0)
            }

        # Camera specific
        elif obj.type == 'CAMERA' and obj.data:
            cam = obj.data
            info["camera_data"] = {
                "lens": cam.lens,
                "sensor_width": cam.sensor_width,
                "sensor_height": cam.sensor_height,
                "clip_start": cam.clip_start,
                "clip_end": cam.clip_end,
                "type": cam.type
            }

        # Modifiers
        modifiers_info = []
        for mod in obj.modifiers:
            mod_data = {
                "name": mod.name,
                "type": mod.type,
                "show_viewport": mod.show_viewport,
                "show_render": mod.show_render
            }
            modifiers_info.append(mod_data)
        info["modifiers"] = modifiers_info

        # Constraints
        constraints_info = []
        for con in obj.constraints:
            constraints_info.append({
                "name": con.name,
                "type": con.type,
                "enabled": con.enabled,
                "influence": getattr(con, "influence", 1.0)
            })
        info["constraints"] = constraints_info

        # Custom properties
        custom_props = {}
        for key in obj.keys():
            if not key.startswith("_") and key not in {"cycles", "cycles_visibility"}:
                try:
                    custom_props[key] = str(obj[key])
                except Exception:
                    pass
        info["custom_properties"] = custom_props

        return info

    @staticmethod
    def get_viewport_screenshot(filepath: str, max_size: int = 1024, format: str = "png") -> dict:
        """Captures active 3D Viewport screenshot locally."""
        try:
            # Set render settings for screenshot
            scene = bpy.context.scene
            orig_filepath = scene.render.filepath

            scene.render.filepath = filepath
            scene.render.image_settings.file_format = 'PNG'

            # Try OpenGL render of active viewport
            window = bpy.context.window
            screen = window.screen if window else None
            area = None
            if screen:
                for a in screen.areas:
                    if a.type == 'VIEW_3D':
                        area = a
                        break

            if area:
                override = bpy.context.copy()
                override['area'] = area
                override['region'] = area.regions[-1]
                with bpy.context.temp_override(area=area, region=area.regions[-1]):
                    bpy.ops.render.opengl(write_still=True)
            else:
                bpy.ops.render.opengl(write_still=True)

            scene.render.filepath = orig_filepath

            if not os.path.exists(filepath):
                # Fallback: standard still render
                scene.render.filepath = filepath
                bpy.ops.render.render(write_still=True)
                scene.render.filepath = orig_filepath

            return {"status": "success", "filepath": filepath}
        except Exception as e:
            return {"status": "error", "error": f"Screenshot failed: {str(e)}"}

    @staticmethod
    def render_scene(output_path: str = "", animation: bool = False, frame: int = None) -> dict:
        """Performs a local render."""
        scene = bpy.context.scene
        orig_path = scene.render.filepath

        try:
            if frame is not None:
                scene.frame_set(frame)

            if output_path:
                scene.render.filepath = output_path
            else:
                if not scene.render.filepath:
                    temp_dir = tempfile.gettempdir()
                    scene.render.filepath = os.path.join(temp_dir, "render_output.png")

            target_path = scene.render.filepath

            bpy.ops.render.render(write_still=True, animation=animation)

            return {
                "status": "success",
                "rendered_path": target_path,
                "frame": scene.frame_current,
                "engine": scene.render.engine
            }
        except Exception as e:
            return {"status": "error", "error": f"Render failed: {str(e)}"}
        finally:
            if output_path:
                scene.render.filepath = orig_path

    @staticmethod
    def import_local_asset(filepath: str) -> dict:
        """Imports local 3D files or textures."""
        if not os.path.exists(filepath):
            return {"status": "error", "error": f"File does not exist: {filepath}"}

        ext = os.path.splitext(filepath)[1].lower()
        
        try:
            if ext in {".gltf", ".glb"}:
                bpy.ops.import_scene.gltf(filepath=filepath)
            elif ext == ".fbx":
                bpy.ops.import_scene.fbx(filepath=filepath)
            elif ext == ".obj":
                # Check for modern obj importer in Blender 3.4+
                if hasattr(bpy.ops.wm, "obj_import"):
                    bpy.ops.wm.obj_import(filepath=filepath)
                else:
                    bpy.ops.import_scene.obj(filepath=filepath)
            elif ext == ".stl":
                if hasattr(bpy.ops.wm, "stl_import"):
                    bpy.ops.wm.stl_import(filepath=filepath)
                else:
                    bpy.ops.import_mesh.stl(filepath=filepath)
            elif ext == ".ply":
                if hasattr(bpy.ops.wm, "ply_import"):
                    bpy.ops.wm.ply_import(filepath=filepath)
                else:
                    bpy.ops.import_mesh.ply(filepath=filepath)
            elif ext == ".blend":
                with bpy.data.libraries.load(filepath) as (data_from, data_to):
                    data_to.objects = data_from.objects
                for obj in data_to.objects:
                    if obj is not None:
                        bpy.context.collection.objects.link(obj)
            elif ext in {".png", ".jpg", ".jpeg", ".hdr", ".exr", ".tif", ".tiff"}:
                img = bpy.data.images.load(filepath)
                return {"status": "success", "imported_type": "image", "image_name": img.name}
            else:
                return {"status": "error", "error": f"Unsupported file extension: {ext}"}

            return {
                "status": "success",
                "imported_file": filepath,
                "active_object": bpy.context.active_object.name if bpy.context.active_object else None
            }
        except Exception as e:
            return {"status": "error", "error": f"Failed to import '{filepath}': {str(e)}"}

    @staticmethod
    def export_local_scene(filepath: str, format: str = "gltf", selected_only: bool = False) -> dict:
        """Exports scene or selection locally."""
        format = format.lower()
        os.makedirs(os.path.dirname(os.path.abspath(filepath)), exist_ok=True)

        try:
            if format in {"gltf", "glb"}:
                export_format = 'GLB' if (format == "glb" or filepath.endswith(".glb")) else 'GLTF_EMBEDDED'
                bpy.ops.export_scene.gltf(
                    filepath=filepath,
                    export_format=export_format,
                    use_selection=selected_only
                )
            elif format == "fbx":
                bpy.ops.export_scene.fbx(filepath=filepath, use_selection=selected_only)
            elif format == "obj":
                if hasattr(bpy.ops.wm, "obj_export"):
                    bpy.ops.wm.obj_export(filepath=filepath, export_selected_objects=selected_only)
                else:
                    bpy.ops.export_scene.obj(filepath=filepath, use_selection=selected_only)
            elif format == "stl":
                if hasattr(bpy.ops.wm, "stl_export"):
                    bpy.ops.wm.stl_export(filepath=filepath, export_selected_objects=selected_only)
                else:
                    bpy.ops.export_mesh.stl(filepath=filepath, use_selection=selected_only)
            elif format == "ply":
                if hasattr(bpy.ops.wm, "ply_export"):
                    bpy.ops.wm.ply_export(filepath=filepath, export_selected_objects=selected_only)
                else:
                    bpy.ops.export_mesh.ply(filepath=filepath, use_selection=selected_only)
            else:
                return {"status": "error", "error": f"Unsupported export format: {format}"}

            return {"status": "success", "exported_path": filepath, "format": format}
        except Exception as e:
            return {"status": "error", "error": f"Export failed: {str(e)}"}


# ============================================================================
# Local Socket Server
# ============================================================================

class FreeBlenderMCPServer:
    def __init__(self, host="127.0.0.1", port=9876):
        self.host = host
        self.port = port
        self.running = False
        self.sock = None
        self.server_thread = None

    def start(self):
        """Start listening for local MCP client connections."""
        if self.running:
            return

        global _timer_registered
        if not _timer_registered:
            bpy.app.timers.register(_process_main_thread_tasks)
            _timer_registered = True

        self.running = True
        self.server_thread = threading.Thread(target=self._run_server, daemon=True)
        self.server_thread.start()
        print(f"[FreeBlenderMCP] Local server started on {self.host}:{self.port}")

    def stop(self):
        """Stop socket server."""
        self.running = False
        if self.sock:
            try:
                self.sock.close()
            except Exception:
                pass
            self.sock = None
        print("[FreeBlenderMCP] Server stopped.")

    def _run_server(self):
        try:
            self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self.sock.bind((self.host, self.port))
            self.sock.listen(5)
            self.sock.settimeout(1.0)

            while self.running:
                try:
                    client_sock, client_addr = self.sock.accept()
                    client_thread = threading.Thread(
                        target=self._handle_client,
                        args=(client_sock, client_addr),
                        daemon=True
                    )
                    client_thread.start()
                except socket.timeout:
                    continue
                except Exception as e:
                    if self.running:
                        print(f"[FreeBlenderMCP] Accept error: {e}")
                    break
        except Exception as e:
            print(f"[FreeBlenderMCP] Server socket initialization error: {e}")
        finally:
            if self.sock:
                self.sock.close()
                self.sock = None
            self.running = False

    def _handle_client(self, client_sock: socket.socket, client_addr):
        client_sock.settimeout(180.0)
        buffer = []

        try:
            while self.running:
                chunk = client_sock.recv(8192)
                if not chunk:
                    break

                buffer.append(chunk)

                # Try parsing complete JSON command
                try:
                    data_str = b''.join(buffer).decode('utf-8')
                    command = json.loads(data_str)
                    buffer = []  # Clear for next command

                    # Dispatch command
                    response = self._dispatch_command(command)
                    payload = json.dumps(response).encode('utf-8')
                    client_sock.sendall(payload)

                except json.JSONDecodeError:
                    continue  # Keep accumulating chunks
                except Exception as e:
                    err_resp = {"status": "error", "message": str(e)}
                    client_sock.sendall(json.dumps(err_resp).encode('utf-8'))
                    buffer = []

        except (ConnectionError, BrokenPipeError, ConnectionResetError):
            pass
        except Exception as e:
            print(f"[FreeBlenderMCP] Client handler error: {e}")
        finally:
            try:
                client_sock.close()
            except Exception:
                pass

    def _dispatch_command(self, command: dict) -> dict:
        cmd_type = command.get("type", "")
        params = command.get("params", {})

        try:
            if cmd_type == "execute_code":
                code = params.get("code", "")
                result = run_in_main_thread(CommandExecutor.execute_code, code)
                return {"status": "success", "result": result}

            elif cmd_type == "get_scene_info":
                result = run_in_main_thread(CommandExecutor.get_scene_info)
                return {"status": "success", "result": result}

            elif cmd_type == "get_object_info":
                name = params.get("name", "")
                result = run_in_main_thread(CommandExecutor.get_object_info, name)
                return {"status": "success", "result": result}

            elif cmd_type == "get_viewport_screenshot":
                filepath = params.get("filepath", "")
                max_size = params.get("max_size", 1024)
                fmt = params.get("format", "png")
                result = run_in_main_thread(CommandExecutor.get_viewport_screenshot, filepath, max_size, fmt)
                return {"status": "success", "result": result}

            elif cmd_type == "render_scene":
                output_path = params.get("output_path", "")
                animation = params.get("animation", False)
                frame = params.get("frame", None)
                result = run_in_main_thread(CommandExecutor.render_scene, output_path, animation, frame)
                return {"status": "success", "result": result}

            elif cmd_type == "import_local_asset":
                filepath = params.get("filepath", "")
                result = run_in_main_thread(CommandExecutor.import_local_asset, filepath)
                return {"status": "success", "result": result}

            elif cmd_type == "export_local_scene":
                filepath = params.get("filepath", "")
                fmt = params.get("format", "gltf")
                selected_only = params.get("selected_only", False)
                result = run_in_main_thread(CommandExecutor.export_local_scene, filepath, fmt, selected_only)
                return {"status": "success", "result": result}

            else:
                return {"status": "error", "message": f"Unknown command type: {cmd_type}"}

        except Exception as e:
            return {"status": "error", "message": str(e)}


# Global Server Instance
_global_server = None


def get_server() -> FreeBlenderMCPServer:
    global _global_server
    if _global_server is None:
        port = bpy.context.scene.free_blendermcp_port if hasattr(bpy.context.scene, "free_blendermcp_port") else 9876
        _global_server = FreeBlenderMCPServer(host="127.0.0.1", port=port)
    return _global_server


# ============================================================================
# Blender UI & Operators
# ============================================================================

class FREE_BLENDERMCP_OT_StartServer(Operator):
    """Start Free Blender MCP Socket Server"""
    bl_idname = "free_blendermcp.start_server"
    bl_label = "Start MCP Server"
    bl_description = "Start the local offline MCP server for AI communication"

    def execute(self, context):
        server = get_server()
        server.port = context.scene.free_blendermcp_port
        if not server.running:
            server.start()
            self.report({'INFO'}, f"Free Blender MCP server started on port {server.port}")
        return {'FINISHED'}


class FREE_BLENDERMCP_OT_StopServer(Operator):
    """Stop Free Blender MCP Socket Server"""
    bl_idname = "free_blendermcp.stop_server"
    bl_label = "Stop MCP Server"
    bl_description = "Stop the local MCP server"

    def execute(self, context):
        server = get_server()
        if server.running:
            server.stop()
            self.report({'INFO'}, "Free Blender MCP server stopped")
        return {'FINISHED'}


class FREE_BLENDERMCP_PT_MainPanel(Panel):
    """Free Blender MCP 3D Viewport Sidebar Panel"""
    bl_label = "Free Blender MCP (Offline)"
    bl_idname = "FREE_BLENDERMCP_PT_main_panel"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "FreeBlenderMCP"

    def draw(self, context):
        layout = self.layout
        scene = context.scene
        server = get_server()

        # Status Box
        box = layout.box()
        col = box.column(align=True)
        if server.running:
            col.label(text=f"Status: RUNNING (Port {server.port})", icon='CHECKMARK')
            col.label(text="Mode: 100% Offline & Private", icon='LOCKED')
            layout.operator("free_blendermcp.stop_server", text="Stop Server", icon='CANCEL')
        else:
            col.label(text="Status: STOPPED", icon='X')
            col.label(text="Mode: 100% Offline & Private", icon='LOCKED')
            layout.prop(scene, "free_blendermcp_port", text="Port")
            layout.operator("free_blendermcp.start_server", text="Start Server", icon='PLAY')

        # Features info
        info_box = layout.box()
        info_col = info_box.column(align=True)
        info_col.label(text="Local Capabilities:", icon='INFO')
        info_col.label(text="• Execute Python Code (bpy)")
        info_col.label(text="• Scene & Object Inspection")
        info_col.label(text="• Viewport Screenshots")
        info_col.label(text="• Local Render & Import/Export")
        info_col.label(text="• Zero Telemetry / No Internet")


class FreeBlenderMCPPreferences(AddonPreferences):
    bl_idname = __name__

    default_port: IntProperty(
        name="Default Port",
        description="Default TCP port for local MCP communication",
        default=9876,
        min=1024,
        max=65535
    )

    autostart: BoolProperty(
        name="Auto-start Server on Blender Launch",
        description="Automatically start the MCP server when Blender opens",
        default=True
    )

    def draw(self, context):
        layout = self.layout
        layout.prop(self, "default_port")
        layout.prop(self, "autostart")


classes = (
    FreeBlenderMCPPreferences,
    FREE_BLENDERMCP_OT_StartServer,
    FREE_BLENDERMCP_OT_StopServer,
    FREE_BLENDERMCP_PT_MainPanel,
)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)

    bpy.types.Scene.free_blendermcp_port = IntProperty(
        name="Port",
        description="Port for local MCP socket connection",
        default=9876,
        min=1024,
        max=65535
    )

    # Autostart check
    prefs = bpy.context.preferences.addons.get(__name__)
    if prefs and getattr(prefs.preferences, "autostart", True):
        # Schedule server start shortly after UI loads
        def start_later():
            server = get_server()
            server.port = getattr(prefs.preferences, "default_port", 9876)
            server.start()
            return None
        bpy.app.timers.register(start_later, first_interval=1.0)


def unregister():
    server = get_server()
    if server.running:
        server.stop()

    global _timer_registered
    if _timer_registered and bpy.app.timers.is_registered(_process_main_thread_tasks):
        bpy.app.timers.unregister(_process_main_thread_tasks)
        _timer_registered = False

    if hasattr(bpy.types.Scene, "free_blendermcp_port"):
        del bpy.types.Scene.free_blendermcp_port

    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)


if __name__ == "__main__":
    register()
