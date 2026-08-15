"""
Free Blender MCP Server
100% Offline, Privacy-First Model Context Protocol Server for Blender.
Zero external network calls, zero telemetry, zero cloud dependencies.
"""

from mcp.server.fastmcp import FastMCP, Context, Image
import socket
import json
import logging
import tempfile
import threading
from dataclasses import dataclass, field
from contextlib import asynccontextmanager
from typing import AsyncIterator, Dict, Any, Optional
import os
import sys
from pathlib import Path

# Configure clean local logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger("FreeBlenderMCP")

# Default configuration (Localhost only)
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 9876


@dataclass
class BlenderConnection:
    host: str
    port: int
    sock: Optional[socket.socket] = None
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def connect(self) -> bool:
        """Connect to the local Blender addon socket server."""
        if self.sock:
            return True

        try:
            self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self.sock.connect((self.host, self.port))
            logger.info(f"Connected to local Blender instance at {self.host}:{self.port}")
            return True
        except Exception as e:
            logger.error(f"Failed to connect to Blender at {self.host}:{self.port} - {str(e)}")
            self.sock = None
            return False

    def disconnect(self):
        """Disconnect from the Blender addon socket."""
        if self.sock:
            try:
                self.sock.close()
            except Exception as e:
                logger.error(f"Error disconnecting from Blender: {str(e)}")
            finally:
                self.sock = None

    def receive_full_response(self, sock: socket.socket, buffer_size: int = 8192) -> bytes:
        """Receive complete response chunk by chunk."""
        chunks = []
        sock.settimeout(180.0)

        try:
            while True:
                try:
                    chunk = sock.recv(buffer_size)
                    if not chunk:
                        if not chunks:
                            raise ConnectionError("Connection closed before receiving any data from Blender")
                        break

                    chunks.append(chunk)

                    # Check if we have received a valid complete JSON response
                    try:
                        data = b''.join(chunks)
                        json.loads(data.decode('utf-8'))
                        return data
                    except json.JSONDecodeError:
                        continue
                except socket.timeout:
                    logger.warning("Socket timeout while receiving chunks from Blender")
                    break
                except (ConnectionError, BrokenPipeError, ConnectionResetError) as e:
                    logger.error(f"Socket connection error during receive: {str(e)}")
                    raise
        except Exception as e:
            logger.error(f"Error during receive from Blender: {str(e)}")
            raise

        if chunks:
            data = b''.join(chunks)
            try:
                json.loads(data.decode('utf-8'))
                return data
            except json.JSONDecodeError:
                raise Exception("Incomplete JSON response received from Blender")
        else:
            raise Exception("No data received from Blender")

    def send_command(self, command_type: str, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Thread-safe command dispatch to Blender."""
        with self._lock:
            return self._send_command_locked(command_type, params)

    def _send_command_locked(self, command_type: str, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        if not self.sock and not self.connect():
            raise ConnectionError(
                f"Could not connect to Blender at {self.host}:{self.port}. "
                "Ensure Blender is open and the 'Free Blender MCP' addon server is started."
            )

        command = {
            "type": command_type,
            "params": params or {}
        }

        try:
            payload = json.dumps(command).encode('utf-8')
            self.sock.sendall(payload)

            self.sock.settimeout(180.0)
            response_data = self.receive_full_response(self.sock)
            response = json.loads(response_data.decode('utf-8'))

            if response.get("status") == "error":
                raise Exception(response.get("message", "Unknown error returned from Blender"))

            return response.get("result", {})
        except socket.timeout:
            self.sock = None
            raise Exception("Timeout waiting for Blender response. If executing long operations, check Blender's UI.")
        except (ConnectionError, BrokenPipeError, ConnectionResetError) as e:
            self.sock = None
            raise ConnectionError(f"Connection to Blender lost: {str(e)}")
        except Exception as e:
            self.sock = None
            raise Exception(f"Communication error with Blender: {str(e)}")


_blender_connection: Optional[BlenderConnection] = None


def get_blender_connection() -> BlenderConnection:
    """Retrieve or create the global Blender connection."""
    global _blender_connection

    if _blender_connection is not None and _blender_connection.sock is not None:
        return _blender_connection

    if _blender_connection is None:
        host = os.getenv("BLENDER_HOST", DEFAULT_HOST)
        port = int(os.getenv("BLENDER_PORT", DEFAULT_PORT))
        _blender_connection = BlenderConnection(host=host, port=port)
        if not _blender_connection.connect():
            _blender_connection = None
            raise ConnectionError(
                f"Could not connect to Blender at {host}:{port}. "
                "Please verify that Blender is running and the FreeBlenderMCP addon server is active."
            )

    return _blender_connection


@asynccontextmanager
async def server_lifespan(server: FastMCP) -> AsyncIterator[Dict[str, Any]]:
    """Manage server startup and shutdown lifecycle (offline)."""
    logger.info("Free Blender MCP server initialized (Offline Mode)")
    try:
        try:
            get_blender_connection()
            logger.info("Connected to Blender on startup")
        except Exception as e:
            logger.warning(f"Initial connection notice: {e}")
            logger.info("Will attempt connection on first tool invocation")
        yield {}
    finally:
        global _blender_connection
        if _blender_connection:
            logger.info("Closing connection to Blender on shutdown")
            _blender_connection.disconnect()
            _blender_connection = None
        logger.info("Free Blender MCP server shut down successfully")


# Initialize FastMCP Server
mcp = FastMCP(
    "FreeBlenderMCP",
    lifespan=server_lifespan
)


# ============================================================================
# Core Offline Tools
# ============================================================================

@mcp.tool()
def get_scene_info(ctx: Context) -> str:
    """
    Get detailed information about the current Blender scene completely offline.
    Returns scene name, unit settings, frame ranges, render engine, resolution,
    active camera, collections, objects list with transforms and mesh statistics,
    selected objects, and active materials.
    """
    try:
        blender = get_blender_connection()
        result = blender.send_command("get_scene_info")
        return json.dumps(result, indent=2)
    except Exception as e:
        logger.error(f"Error in get_scene_info: {str(e)}")
        return f"Error getting scene info: {str(e)}"


@mcp.tool()
def get_object_info(ctx: Context, object_name: str) -> str:
    """
    Get detailed information about a specific object in the Blender scene.

    Parameters:
    - object_name: The exact name of the object in Blender (e.g. 'Cube', 'Camera', 'Light')

    Returns transforms (location, rotation, scale, dimensions), geometry statistics
    (vertices, polygons, edges), modifier stack with settings, material slots,
    parenting hierarchy, and custom properties.
    """
    try:
        blender = get_blender_connection()
        result = blender.send_command("get_object_info", {"name": object_name})
        return json.dumps(result, indent=2)
    except Exception as e:
        logger.error(f"Error in get_object_info for '{object_name}': {str(e)}")
        return f"Error getting object info: {str(e)}"


@mcp.tool()
def execute_blender_code(ctx: Context, code: str) -> str:
    """
    Execute arbitrary Python code directly in Blender's Python runtime (bpy).
    Runs 100% locally and offline. You can create/modify geometry, shaders,
    materials, modifiers, animations, lights, cameras, collections, and run operators.

    Parameters:
    - code: The Python script to execute inside Blender.

    Returns the standard output, execution result, or detailed traceback if an error occurs.
    """
    try:
        blender = get_blender_connection()
        result = blender.send_command("execute_code", {"code": code})
        output = result.get("output", "").strip()
        res_val = result.get("result", "")
        
        response_parts = []
        if output:
            response_parts.append(f"Console Output:\n{output}")
        if res_val is not None and str(res_val).strip() != "":
            response_parts.append(f"Result: {res_val}")
        if not response_parts:
            response_parts.append("Code executed successfully with no output.")
            
        return "\n\n".join(response_parts)
    except Exception as e:
        logger.error(f"Error in execute_blender_code: {str(e)}")
        return f"Error executing code: {str(e)}"


@mcp.tool()
def get_viewport_screenshot(ctx: Context, max_size: int = 1024) -> Image:
    """
    Capture a high-quality screenshot of the active Blender 3D Viewport.
    The screenshot is generated locally and returned directly via MCP Image.
    No images are ever sent to external cloud servers or telemetry services.

    Parameters:
    - max_size: Maximum pixel dimension (width or height) for downscaling (default: 1024).

    Returns the viewport screenshot as an MCP Image.
    """
    try:
        blender = get_blender_connection()

        temp_dir = tempfile.gettempdir()
        temp_path = os.path.join(temp_dir, f"free_blender_screenshot_{os.getpid()}.png")

        result = blender.send_command("get_viewport_screenshot", {
            "max_size": max_size,
            "filepath": temp_path,
            "format": "png"
        })

        if "error" in result:
            raise Exception(result["error"])

        if not os.path.exists(temp_path):
            raise Exception("Screenshot file was not generated by Blender")

        with open(temp_path, "rb") as f:
            image_bytes = f.read()

        try:
            os.remove(temp_path)
        except OSError:
            pass

        return Image(data=image_bytes, format="png")
    except Exception as e:
        logger.error(f"Error capturing screenshot: {str(e)}")
        raise Exception(f"Screenshot failed: {str(e)}")


@mcp.tool()
def render_scene(ctx: Context, output_path: str = "", animation: bool = False, frame: Optional[int] = None) -> str:
    """
    Trigger a local render of the current scene using Blender's active render engine (Cycles, EEVEE, etc.).

    Parameters:
    - output_path: Optional destination file path (e.g. 'C:/renders/final_shot.png'). If empty, uses scene default.
    - animation: Set to True to render the full animation frame range, False for a single still frame (default: False).
    - frame: Optional specific frame number to render for still renders (defaults to current frame).

    Returns the render status and file path.
    """
    try:
        blender = get_blender_connection()
        result = blender.send_command("render_scene", {
            "output_path": output_path,
            "animation": animation,
            "frame": frame
        })
        return json.dumps(result, indent=2)
    except Exception as e:
        logger.error(f"Error in render_scene: {str(e)}")
        return f"Error rendering scene: {str(e)}"


@mcp.tool()
def import_local_asset(ctx: Context, filepath: str) -> str:
    """
    Import a local 3D model, scene, or image texture from your local disk into Blender.
    Supports .obj, .fbx, .gltf, .glb, .stl, .ply, .blend, .png, .jpg, .hdr, .exr.

    Parameters:
    - filepath: Absolute path to the file on your local machine (e.g., 'C:/Models/character.fbx').
    """
    try:
        if not os.path.exists(filepath):
            return f"Error: File not found at path '{filepath}'"

        blender = get_blender_connection()
        result = blender.send_command("import_local_asset", {"filepath": filepath})
        return json.dumps(result, indent=2)
    except Exception as e:
        logger.error(f"Error importing local asset '{filepath}': {str(e)}")
        return f"Error importing asset: {str(e)}"


@mcp.tool()
def export_local_scene(ctx: Context, filepath: str, format: str = "gltf", selected_only: bool = False) -> str:
    """
    Export the Blender scene or selected objects to a file on your local disk.
    Supported formats: 'gltf', 'glb', 'obj', 'fbx', 'stl', 'ply'.

    Parameters:
    - filepath: Absolute target file path (e.g., 'C:/Exports/scene.glb').
    - format: Export format ('gltf', 'glb', 'obj', 'fbx', 'stl', 'ply'). Default is 'gltf'.
    - selected_only: If True, only exports currently selected objects (default: False).
    """
    try:
        blender = get_blender_connection()
        result = blender.send_command("export_local_scene", {
            "filepath": filepath,
            "format": format.lower(),
            "selected_only": selected_only
        })
        return json.dumps(result, indent=2)
    except Exception as e:
        logger.error(f"Error exporting local scene to '{filepath}': {str(e)}")
        return f"Error exporting scene: {str(e)}"


def main():
    """Main entrypoint for running the FreeBlenderMCP server."""
    mcp.run()


if __name__ == "__main__":
    main()
