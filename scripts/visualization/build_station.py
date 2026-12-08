"""Build original low-poly Blender assets for the Three.js station."""
from pathlib import Path

import bpy

OUTPUT = Path(__file__).resolve().parents[2] / "frontend/src/station/station.glb"
bpy.ops.wm.read_factory_settings(use_empty=True)


def material(name, color, metallic=0.0):
    value = bpy.data.materials.new(name)
    value.diffuse_color = (*color, 1)
    value.use_nodes = True
    shader = value.node_tree.nodes.get("Principled BSDF")
    shader.inputs["Base Color"].default_value = (*color, 1)
    shader.inputs["Metallic"].default_value = metallic
    return value


def box(name, location, size, color, bevel=0.0):
    bpy.ops.mesh.primitive_cube_add(size=1, location=location)
    obj = bpy.context.object
    obj.name = name
    obj.dimensions = size
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    obj.data.materials.append(color)
    if bevel:
        modifier = obj.modifiers.new("Rounded edges", "BEVEL")
        modifier.width = bevel
        modifier.segments = 2


asphalt = material("Asphalt", (0.045, 0.061, 0.084))
concrete = material("Concrete", (0.20, 0.27, 0.32))
stripe = material("Paint", (0.78, 0.88, 0.95))
teal = material("Charging bays", (0.037, 0.24, 0.21))
canopy = material("Solar canopy", (0.025, 0.11, 0.19), 0.4)
frame = material("Brushed aluminum", (0.35, 0.46, 0.53), 0.5)
island = material("Planted verge", (0.055, 0.18, 0.12))
accent = material("Charger trim", (0.04, 0.68, 0.48))

box("Platform", (0, 0, -0.44), (42, 23, 0.7), concrete, 0.30)
box("Road", (0, -6.3, -0.055), (41.3, 8.0, 0.09), asphalt)
box("Apron", (0, 1, -0.055), (27, 9.5, 0.09), asphalt)
for x, y in [(-16.5, -7.7), (16.5, -5.2)]:
    box("Direction arrow stem", (x - 0.2, y, 0.006), (1.8, 0.13, 0.014), accent)
    for angle, offset in [(0.57, -0.22), (-0.57, 0.22)]:
        box("Direction arrow tip", (x + 0.44, y + offset, 0.006), (0.88, 0.13, 0.014), accent)
        bpy.context.object.rotation_euler.z = angle
for x in (-19, 19):
    box("Road bollard", (x, -9.5, 0.48), (0.24, 0.24, 0.9), frame, 0.035)
    box("Road bollard lamp", (x, -9.5, 0.92), (0.25, 0.25, 0.16), accent, 0.035)
for x in range(-18, 20, 4):
    box("Lane marking", (x, -6.4, 0.003), (1.9, 0.09, 0.012), stripe)
for x in (-7, 0, 7):
    box("Bay", (x, 1.7, 0.005), (5.7, 6.2, 0.022), teal, 0.14)
    for edge in (-2.85, 2.85):
        box("Bay boundary", (x + edge, 1.7, 0.024), (0.08, 6.15, 0.012), stripe)
    box("Charger housing", (x, 4.92, 0.95), (0.65, 0.55, 1.88), stripe, 0.12)
    box("Charger display", (x, 4.63, 1.23), (0.33, 0.05, 0.45), canopy, 0.03)
    box("Charger LED", (x, 4.59, 1.59), (0.32, 0.04, 0.08), accent, 0.02)
for x in (-11, -3.5, 3.5, 11):
    box("Canopy column", (x, 5.95, 1.8), (0.22, 0.28, 3.6), frame, 0.04)
box("Canopy frame", (0, 5.45, 3.52), (23.8, 3.2, 0.19), frame, 0.08)
for x in range(-11, 12, 2):
    box("Solar panel", (x, 5.45, 3.67), (1.91, 2.95, 0.13), canopy, 0.035)
for x in (-16, 16):
    box("Landscape planter", (x, 6.9, 0.25), (5.6, 3.1, 0.48), island, 0.18)
    for dx, depth in [(-1.5, 0.9), (0, 1.25), (1.5, 0.85)]:
        bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=2, radius=depth, location=(x + dx, 6.9, 0.55))
        bpy.context.object.data.materials.append(island)

OUTPUT.parent.mkdir(parents=True, exist_ok=True)
bpy.ops.export_scene.gltf(filepath=str(OUTPUT), export_format="GLB")
