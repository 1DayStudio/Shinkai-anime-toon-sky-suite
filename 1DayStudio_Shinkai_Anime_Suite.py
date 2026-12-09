"""
Makoto Shinkai (CoMix Wave Films) Full-Fledged Toon Shader & Anime Sky Suite
Target Engine: Blender Goo Engine (3.6 / 4.x) with automatic vanilla EEVEE fallback.

What this script creates:
1. Master Object Shader Node Group: `Shinkai_Toon_Object_Master` (29 exposed controllers)
   - Goo Engine `ShaderNodeShaderInfo` (Half-Lambert / Diffuse + Cast Shadows + Specular)
   - Goo Engine `ShaderNodeCurvature` (Cavity ink + Edge catchlights)
   - Dynamic `MapRange` cel terminator (Threshold + Painterly Feather + Terminator Bounce Band)
   - Procedural gouache/watercolor painterly brush variation
   - Lit-masked atmospheric rim light + sharp anime specular + aerial distance haze
2. Master Sky / World Node Group: `Shinkai_Anime_Sky_Master` (31 exposed controllers)
   - 4-band Zenith / Mid / Horizon / Ground atmospheric gradient
   - Sun Disc + Soft Atmospheric Halo
   - Perspective-projected towering Anime Cumulus Clouds with 3D directional self-shadowing
     toward `Sun Direction`, silver-lining sun rims, and slate-lavender undersides
   - Zenith Stars + Painterly sky grain
3. 3 Ready-to-Use Shinkai World Presets:
   - `World_Shinkai_Daylight` (Summer Azure)
   - `World_Shinkai_GoldenHour` (Your Name Sunset / Katawaredoki Glow)
   - `World_Shinkai_Twilight` (Deep Indigo + Stars)
4. Compositor Halation / Bloom (`FOG_GLOW` + subtle chromatic dispersion)
5. Interactive 3D Viewport N-Panel (`View3D > N > Shinkai`) to switch sky presets,
   sync `Shinkai_Sun` light to the sky, and convert selected objects to the Shinkai shader!

Safe to run in an existing scene — it does NOT delete your meshes. Enabling the add-on only registers the panel; click Build / Rebuild Suite to create scene assets.
"""

bl_info = {
    "name": "1DayStudio - Shinkai Anime Toon & Sky Suite",
    "author": "1DayStudio / Mohamed Farhan",
    "version": (1, 0, 0),
    "blender": (3, 6, 0),
    "location": "View3D > Sidebar > Shinkai",
    "description": "Anime toon materials, atmospheric sky presets, sun sync and compositor glow",
    "category": "Material",
}

import bpy
import math
from mathutils import Vector


# ==============================================================================
# 1. COLOR & NODE CONSTRUCTION HELPERS
# ==============================================================================

def srgb_to_linear(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def hex_rgba(hex_str: str, alpha: float = 1.0) -> tuple:
    h = hex_str.lstrip("#")
    return (
        srgb_to_linear(int(h[0:2], 16) / 255.0),
        srgb_to_linear(int(h[2:4], 16) / 255.0),
        srgb_to_linear(int(h[4:6], 16) / 255.0),
        alpha,
    )


class GroupInterfaceHelper:
    """Version-safe Node Group socket & panel builder (Blender 3.6 and 4.x)."""

    def __init__(self, node_tree):
        self.nt = node_tree
        self.use_iface = hasattr(node_tree, "interface")
        self.current_panel = None

    def clear(self):
        self.nt.nodes.clear()
        if self.use_iface:
            self.nt.interface.clear()
        else:
            self.nt.inputs.clear()
            self.nt.outputs.clear()

    def panel(self, name: str, closed: bool = False):
        if self.use_iface and hasattr(self.nt.interface, "new_panel"):
            self.current_panel = self.nt.interface.new_panel(name=name, default_closed=closed)
        return self.current_panel

    def add_input(
        self,
        name: str,
        sock_type: str,
        default=None,
        min_val=None,
        max_val=None,
        subtype: str = "NONE",
    ):
        if self.use_iface:
            sock = self.nt.interface.new_socket(
                name=name,
                in_out="INPUT",
                socket_type=sock_type,
                parent=self.current_panel,
            )
        else:
            sock = self.nt.inputs.new(sock_type, name)

        if default is not None and hasattr(sock, "default_value"):
            sock.default_value = default
        if min_val is not None and hasattr(sock, "min_value"):
            sock.min_value = min_val
        if max_val is not None and hasattr(sock, "max_value"):
            sock.max_value = max_val
        if subtype != "NONE" and hasattr(sock, "subtype"):
            try:
                sock.subtype = subtype
            except Exception:
                pass
        return sock

    def add_output(self, name: str, sock_type: str):
        if self.use_iface:
            return self.nt.interface.new_socket(name=name, in_out="OUTPUT", socket_type=sock_type)
        return self.nt.outputs.new(sock_type, name)


def _find_out(node, names):
    for n in names:
        if n in node.outputs:
            return node.outputs[n]
    return node.outputs[0] if len(node.outputs) else None


def math_node(nodes, links, op: str, a=None, b=None, clamp: bool = False, loc=(0, 0)):
    n = nodes.new("ShaderNodeMath")
    n.operation = op
    n.use_clamp = clamp
    n.location = loc
    if a is not None:
        if isinstance(a, (int, float)):
            n.inputs[0].default_value = a
        else:
            links.new(a, n.inputs[0])
    if b is not None and len(n.inputs) > 1:
        if isinstance(b, (int, float)):
            n.inputs[1].default_value = b
        else:
            links.new(b, n.inputs[1])
    return n.outputs["Value"]


def vec_math_node(nodes, links, op: str, a=None, b=None, scale: float = None, loc=(0, 0)):
    n = nodes.new("ShaderNodeVectorMath")
    n.operation = op
    n.location = loc
    if a is not None:
        if isinstance(a, (tuple, list)):
            n.inputs[0].default_value = a
        else:
            links.new(a, n.inputs[0])
    if b is not None and len(n.inputs) > 1:
        if isinstance(b, (tuple, list)):
            n.inputs[1].default_value = b
        else:
            links.new(b, n.inputs[1])
    if scale is not None and "Scale" in n.inputs:
        n.inputs["Scale"].default_value = scale
    return n


def map_range_node(
    nodes, links, val, from_min=0.0, from_max=1.0, to_min=0.0, to_max=1.0,
    clamp: bool = True, interp: str = "SMOOTHSTEP", loc=(0, 0)
):
    n = nodes.new("ShaderNodeMapRange")
    n.clamp = clamp
    n.interpolation_type = interp
    n.location = loc

    for sock, v in (
        (n.inputs["Value"], val),
        (n.inputs["From Min"], from_min),
        (n.inputs["From Max"], from_max),
        (n.inputs["To Min"], to_min),
        (n.inputs["To Max"], to_max),
    ):
        if isinstance(v, (int, float)):
            sock.default_value = v
        else:
            links.new(v, sock)
    return n.outputs["Result"]


def mix_color_node(nodes, links, fac, col_a, col_b, blend: str = "MIX", clamp: bool = True, loc=(0, 0)):
    n = nodes.new("ShaderNodeMix")
    n.data_type = "RGBA"
    n.blend_type = blend
    n.clamp_factor = clamp
    n.clamp_result = clamp
    n.location = loc

    if isinstance(fac, (int, float)):
        n.inputs[0].default_value = fac
    else:
        links.new(fac, n.inputs[0])

    if isinstance(col_a, (tuple, list)):
        n.inputs[6].default_value = col_a
    else:
        links.new(col_a, n.inputs[6])

    if isinstance(col_b, (tuple, list)):
        n.inputs[7].default_value = col_b
    else:
        links.new(col_b, n.inputs[7])

    return n.outputs[2]


def mix_float_node(nodes, links, fac, a, b, clamp: bool = True, loc=(0, 0)):
    n = nodes.new("ShaderNodeMix")
    n.data_type = "FLOAT"
    n.clamp_factor = clamp
    n.location = loc
    if isinstance(fac, (int, float)):
        n.inputs[0].default_value = fac
    else:
        links.new(fac, n.inputs[0])
    if isinstance(a, (int, float)):
        n.inputs[2].default_value = a
    else:
        links.new(a, n.inputs[2])
    if isinstance(b, (int, float)):
        n.inputs[3].default_value = b
    else:
        links.new(b, n.inputs[3])
    return n.outputs[0]


# ==============================================================================
# 2. OBJECT SHADER NODE GROUP: Shinkai_Toon_Object_Master
# ==============================================================================

def create_shinkai_object_node_group() -> bpy.types.ShaderNodeTree:
    name = "Shinkai_Toon_Object_Master"
    ng = bpy.data.node_groups.get(name) or bpy.data.node_groups.new(name, "ShaderNodeTree")

    iface = GroupInterfaceHelper(ng)
    iface.clear()

    # --- Output ---
    iface.add_output("Shader", "NodeSocketShader")
    iface.add_output("Final Color", "NodeSocketColor")

    # --- Panel 1: Base & Painterly Texture ---
    iface.panel("Base & Painterly Texture")
    iface.add_input("Base Color", "NodeSocketColor", default=hex_rgba("#D8B094"))
    iface.add_input("Shadow Color", "NodeSocketColor", default=hex_rgba("#6E5A82"))
    iface.add_input("Shadow Tint Mix", "NodeSocketFloat", default=0.35, min_val=0.0, max_val=1.0, subtype="FACTOR")
    iface.add_input("Painterly Brush Strength", "NodeSocketFloat", default=0.22, min_val=0.0, max_val=1.0, subtype="FACTOR")
    iface.add_input("Painterly Scale", "NodeSocketFloat", default=28.0, min_val=1.0, max_val=250.0)
    iface.add_input("Edge Bleed / Halation", "NodeSocketFloat", default=0.18, min_val=0.0, max_val=1.0, subtype="FACTOR")

    # --- Panel 2: Cel Terminator & Bounce Band ---
    iface.panel("Cel Terminator & Bounce")
    iface.add_input("Shadow Threshold", "NodeSocketFloat", default=0.48, min_val=0.0, max_val=1.0, subtype="FACTOR")
    iface.add_input("Shadow Feather", "NodeSocketFloat", default=0.035, min_val=0.001, max_val=0.40)
    iface.add_input("Shadow Opacity", "NodeSocketFloat", default=1.0, min_val=0.0, max_val=1.0, subtype="FACTOR")
    iface.add_input("Bounce Color", "NodeSocketColor", default=hex_rgba("#FF9B6A"))
    iface.add_input("Bounce Band Width", "NodeSocketFloat", default=0.075, min_val=0.001, max_val=0.40)
    iface.add_input("Bounce Band Strength", "NodeSocketFloat", default=0.32, min_val=0.0, max_val=1.0, subtype="FACTOR")
    iface.add_input("Cast Shadow Influence", "NodeSocketFloat", default=1.0, min_val=0.0, max_val=1.0, subtype="FACTOR")

    # --- Panel 3: Shinkai Atmospheric Rim Light ---
    iface.panel("Rim Light")
    iface.add_input("Rim Color", "NodeSocketColor", default=hex_rgba("#FFF0C8"))
    iface.add_input("Rim Threshold", "NodeSocketFloat", default=0.68, min_val=0.0, max_val=1.0, subtype="FACTOR")
    iface.add_input("Rim Feather", "NodeSocketFloat", default=0.04, min_val=0.001, max_val=0.35)
    iface.add_input("Rim Strength", "NodeSocketFloat", default=0.80, min_val=0.0, max_val=2.5)
    iface.add_input("Rim Light Masking", "NodeSocketFloat", default=0.75, min_val=0.0, max_val=1.0, subtype="FACTOR")

    # --- Panel 4: Anime Specular Gloss ---
    iface.panel("Specular Gloss")
    iface.add_input("Specular Color", "NodeSocketColor", default=hex_rgba("#FFF9EC"))
    iface.add_input("Specular Threshold", "NodeSocketFloat", default=0.88, min_val=0.0, max_val=1.0, subtype="FACTOR")
    iface.add_input("Specular Feather", "NodeSocketFloat", default=0.015, min_val=0.001, max_val=0.25)
    iface.add_input("Specular Strength", "NodeSocketFloat", default=0.35, min_val=0.0, max_val=2.5)

    # --- Panel 5: Curvature Crevice Ink & Edges ---
    iface.panel("Curvature & Ink")
    iface.add_input("Cavity Ink Color", "NodeSocketColor", default=hex_rgba("#1B1628"))
    iface.add_input("Cavity Ink Strength", "NodeSocketFloat", default=0.32, min_val=0.0, max_val=1.0, subtype="FACTOR")
    iface.add_input("Edge Highlight Strength", "NodeSocketFloat", default=0.18, min_val=0.0, max_val=1.0, subtype="FACTOR")

    # --- Panel 6: Aerial Perspective / Atmosphere Haze ---
    iface.panel("Aerial Perspective")
    iface.add_input("Atmosphere Haze Color", "NodeSocketColor", default=hex_rgba("#92BCE8"))
    iface.add_input("Atmosphere Distance", "NodeSocketFloat", default=85.0, min_val=1.0, max_val=1000.0)
    iface.add_input("Atmosphere Strength", "NodeSocketFloat", default=0.22, min_val=0.0, max_val=1.0, subtype="FACTOR")

    # --- Panel 7: Output Boost ---
    iface.panel("Output")
    iface.add_input("Shader Brightness", "NodeSocketFloat", default=1.0, min_val=0.05, max_val=5.0)

    nodes = ng.nodes
    links = ng.links

    g_in = nodes.new("NodeGroupInput")
    g_in.location = (-1600, 0)
    g_out = nodes.new("NodeGroupOutput")
    g_out.location = (1500, 0)

    # 1. Goo Engine Shader Info (with vanilla Diffuse->ShaderToRGB fallback)
    has_goo = False
    spec_driver = None
    shadow_driver = None
    try:
        s_info = nodes.new("ShaderNodeShaderInfo")
        s_info.location = (-1350, 360)
        has_goo = True
        light_col = _find_out(s_info, ("Half-Lambert", "Diffuse", "Light"))
        if "Shadows" in s_info.outputs:
            shadow_driver = s_info.outputs["Shadows"]
        if "Specular" in s_info.outputs:
            spec_driver = s_info.outputs["Specular"]
    except RuntimeError:
        pass

    if not has_goo:
        diff = nodes.new("ShaderNodeBsdfDiffuse")
        diff.inputs["Color"].default_value = (1, 1, 1, 1)
        diff.location = (-1350, 360)
        s2rgb = nodes.new("ShaderNodeShaderToRGB")
        s2rgb.location = (-1160, 360)
        links.new(diff.outputs["BSDF"], s2rgb.inputs["Shader"])
        light_col = s2rgb.outputs["Color"]

    bw = nodes.new("ShaderNodeRGBToBW")
    bw.location = (-960, 360)
    links.new(light_col, bw.inputs["Color"])
    light_val = bw.outputs["Val"]

    if shadow_driver is not None:
        shd_bw = nodes.new("ShaderNodeRGBToBW")
        shd_bw.location = (-960, 200)
        links.new(shadow_driver, shd_bw.inputs["Color"])
        shd_blend = mix_float_node(
            nodes, links, g_in.outputs["Cast Shadow Influence"],
            1.0, shd_bw.outputs["Val"], loc=(-780, 220)
        )
        light_val = math_node(nodes, links, "MULTIPLY", light_val, shd_blend, clamp=True, loc=(-600, 320))

    # 2. Painterly Gouache Brush Noise
    tex_coord = nodes.new("ShaderNodeTexCoord")
    tex_coord.location = (-1350, -260)
    brush_noise = nodes.new("ShaderNodeTexNoise")
    brush_noise.inputs["Detail"].default_value = 5.0
    brush_noise.inputs["Roughness"].default_value = 0.65
    brush_noise.location = (-1140, -260)
    links.new(tex_coord.outputs["Object"], brush_noise.inputs["Vector"])
    links.new(g_in.outputs["Painterly Scale"], brush_noise.inputs["Scale"])

    brush_centered = math_node(nodes, links, "SUBTRACT", brush_noise.outputs["Fac"], 0.5, loc=(-940, -260))
    brush_offset = math_node(
        nodes, links, "MULTIPLY", brush_centered,
        math_node(nodes, links, "MULTIPLY", g_in.outputs["Painterly Brush Strength"], 0.24, loc=(-940, -380)),
        loc=(-740, -260),
    )

    shaded_val = math_node(nodes, links, "ADD", light_val, brush_offset, clamp=True, loc=(-420, 260))

    # Subtle painterly color modulation on Base Color
    base_tint_fac = math_node(
        nodes, links, "MULTIPLY", brush_centered,
        math_node(nodes, links, "MULTIPLY", g_in.outputs["Painterly Brush Strength"], 0.16, loc=(-740, -480)),
        clamp=False, loc=(-560, -420),
    )
    base_warm = mix_color_node(
        nodes, links,
        math_node(nodes, links, "ADD", base_tint_fac, 0.5, clamp=True, loc=(-380, -420)),
        mix_color_node(nodes, links, 0.15, g_in.outputs["Base Color"], (0.85, 0.88, 1.0, 1.0), blend="MULTIPLY", loc=(-380, -560)),
        mix_color_node(nodes, links, 0.15, g_in.outputs["Base Color"], (1.0, 0.94, 0.85, 1.0), blend="SCREEN", loc=(-380, -700)),
        loc=(-180, -520),
    )

    # 3. Dynamic Feathered Cel Terminator (Map Range driven by Threshold & Feather)
    half_feath = math_node(nodes, links, "MULTIPLY", g_in.outputs["Shadow Feather"], 0.5, loc=(-620, 40))
    t_low = math_node(nodes, links, "SUBTRACT", g_in.outputs["Shadow Threshold"], half_feath, clamp=True, loc=(-420, 80))
    t_high = math_node(nodes, links, "ADD", g_in.outputs["Shadow Threshold"], half_feath, clamp=True, loc=(-420, -40))

    cel_mask = map_range_node(
        nodes, links, shaded_val, from_min=t_low, from_max=t_high,
        to_min=0.0, to_max=1.0, clamp=True, interp="SMOOTHSTEP", loc=(-220, 120)
    )

    # Shadow Color = blend between (Base * ShadowColor) and direct ShadowColor
    mult_shadow = mix_color_node(
        nodes, links, 1.0, base_warm, g_in.outputs["Shadow Color"], blend="MULTIPLY", loc=(-180, -140)
    )
    final_shadow = mix_color_node(
        nodes, links, g_in.outputs["Shadow Tint Mix"], mult_shadow, g_in.outputs["Shadow Color"], loc=(20, -140)
    )

    cel_lit = mix_color_node(nodes, links, cel_mask, final_shadow, base_warm, loc=(220, 100))
    surface_col = mix_color_node(
        nodes, links, g_in.outputs["Shadow Opacity"], base_warm, cel_lit, loc=(400, 100)
    )

    # 4. Shinkai Terminator Bounce Band & Halation Bleed
    dist_term = math_node(
        nodes, links, "ABSOLUTE",
        math_node(nodes, links, "SUBTRACT", shaded_val, g_in.outputs["Shadow Threshold"], loc=(-220, 320)),
        loc=(-40, 320),
    )
    band_mask = map_range_node(
        nodes, links, dist_term, from_min=0.0, from_max=g_in.outputs["Bounce Band Width"],
        to_min=1.0, to_max=0.0, clamp=True, interp="SMOOTHSTEP", loc=(140, 320)
    )
    band_str = math_node(
        nodes, links, "ADD",
        g_in.outputs["Bounce Band Strength"],
        math_node(nodes, links, "MULTIPLY", g_in.outputs["Edge Bleed / Halation"], 0.45, loc=(140, 440)),
        clamp=True, loc=(320, 380),
    )
    surface_col = mix_color_node(
        nodes, links,
        math_node(nodes, links, "MULTIPLY", band_mask, band_str, clamp=True, loc=(480, 340)),
        surface_col, g_in.outputs["Bounce Color"], blend="MIX", loc=(600, 160)
    )

    # 5. Anime Specular Gloss
    if spec_driver is not None:
        sp_bw = nodes.new("ShaderNodeRGBToBW")
        sp_bw.location = (-40, 560)
        links.new(spec_driver, sp_bw.inputs["Color"])
        spec_val = sp_bw.outputs["Val"]
    else:
        spec_val = shaded_val

    sp_half = math_node(nodes, links, "MULTIPLY", g_in.outputs["Specular Feather"], 0.5, loc=(120, 560))
    sp_mask = map_range_node(
        nodes, links, spec_val,
        from_min=math_node(nodes, links, "SUBTRACT", g_in.outputs["Specular Threshold"], sp_half, clamp=True, loc=(280, 620)),
        from_max=math_node(nodes, links, "ADD", g_in.outputs["Specular Threshold"], sp_half, clamp=True, loc=(280, 500)),
        to_min=0.0, to_max=1.0, clamp=True, interp="SMOOTHSTEP", loc=(460, 560),
    )
    surface_col = mix_color_node(
        nodes, links,
        math_node(nodes, links, "MULTIPLY", sp_mask, g_in.outputs["Specular Strength"], clamp=True, loc=(640, 520)),
        surface_col, g_in.outputs["Specular Color"], blend="ADD", clamp=True, loc=(780, 220)
    )

    # 6. Atmospheric Rim Light (Fresnel Facing + Lit Masking)
    lw = nodes.new("ShaderNodeLayerWeight")
    lw.inputs["Blend"].default_value = 0.35
    lw.location = (120, -420)
    rm_half = math_node(nodes, links, "MULTIPLY", g_in.outputs["Rim Feather"], 0.5, loc=(280, -420))
    rim_raw = map_range_node(
        nodes, links, lw.outputs["Facing"],
        from_min=math_node(nodes, links, "SUBTRACT", g_in.outputs["Rim Threshold"], rm_half, clamp=True, loc=(440, -360)),
        from_max=math_node(nodes, links, "ADD", g_in.outputs["Rim Threshold"], rm_half, clamp=True, loc=(440, -480)),
        to_min=0.0, to_max=1.0, clamp=True, interp="SMOOTHSTEP", loc=(620, -420),
    )
    rim_lit_gate = mix_float_node(nodes, links, g_in.outputs["Rim Light Masking"], 1.0, cel_mask, loc=(620, -260))
    rim_final = math_node(
        nodes, links, "MULTIPLY",
        math_node(nodes, links, "MULTIPLY", rim_raw, rim_lit_gate, loc=(780, -340)),
        g_in.outputs["Rim Strength"], clamp=True, loc=(920, -340),
    )
    surface_col = mix_color_node(
        nodes, links, rim_final, surface_col, g_in.outputs["Rim Color"], blend="ADD", clamp=True, loc=(960, 140)
    )

    # 7. Goo Engine Curvature Cavity Ink & Edge Catchlights (with AO fallback)
    try:
        curv = nodes.new("ShaderNodeCurvature")
        curv.location = (440, -680)
        valley_out = _find_out(curv, ("Valley", "Cavity", "Curvature"))
        edge_out = _find_out(curv, ("Edge", "Rim", "Curvature"))

        cav_mask = map_range_node(nodes, links, valley_out, 0.56, 0.72, 0.0, 1.0, clamp=True, loc=(660, -640))
        cav_fac = math_node(nodes, links, "MULTIPLY", cav_mask, g_in.outputs["Cavity Ink Strength"], clamp=True, loc=(840, -640))
        surface_col = mix_color_node(nodes, links, cav_fac, surface_col, g_in.outputs["Cavity Ink Color"], loc=(1080, 80))

        edg_mask = map_range_node(nodes, links, edge_out, 0.58, 0.76, 0.0, 1.0, clamp=True, loc=(660, -780))
        edg_fac = math_node(nodes, links, "MULTIPLY", edg_mask, g_in.outputs["Edge Highlight Strength"], clamp=True, loc=(840, -780))
        surface_col = mix_color_node(nodes, links, edg_fac, surface_col, g_in.outputs["Rim Color"], blend="ADD", clamp=True, loc=(1140, -40))
    except RuntimeError:
        ao = nodes.new("ShaderNodeAmbientOcclusion")
        ao.samples = 4
        ao.inputs["Distance"].default_value = 0.28
        ao.location = (660, -660)
        ao_inv = map_range_node(nodes, links, ao.outputs["AO"], 0.35, 0.90, 1.0, 0.0, clamp=True, loc=(840, -660))
        cav_fac = math_node(nodes, links, "MULTIPLY", ao_inv, g_in.outputs["Cavity Ink Strength"], clamp=True, loc=(1000, -660))
        surface_col = mix_color_node(nodes, links, cav_fac, surface_col, g_in.outputs["Cavity Ink Color"], loc=(1120, 60))

    # 8. Aerial Perspective / Distance Haze
    cam_data = nodes.new("ShaderNodeCameraData")
    cam_data.location = (840, -940)
    haze_norm = math_node(
        nodes, links, "DIVIDE", cam_data.outputs["View Z Depth"],
        math_node(nodes, links, "MAXIMUM", g_in.outputs["Atmosphere Distance"], 0.1, loc=(840, -1060)),
        clamp=True, loc=(1020, -940),
    )
    haze_curve = math_node(nodes, links, "POWER", haze_norm, 1.35, clamp=True, loc=(1180, -940))
    haze_fac = math_node(nodes, links, "MULTIPLY", haze_curve, g_in.outputs["Atmosphere Strength"], clamp=True, loc=(1320, -940))
    surface_col = mix_color_node(
        nodes, links, haze_fac, surface_col, g_in.outputs["Atmosphere Haze Color"], loc=(1260, 40)
    )

    # 9. Final Emission Shader Output
    emis = nodes.new("ShaderNodeEmission")
    emis.location = (1380, 120)
    links.new(surface_col, emis.inputs["Color"])
    links.new(g_in.outputs["Shader Brightness"], emis.inputs["Strength"])

    links.new(emis.outputs["Emission"], g_out.inputs["Shader"])
    links.new(surface_col, g_out.inputs["Final Color"])
    return ng


# ==============================================================================
# 3. ANIME SKY NODE GROUP: Shinkai_Anime_Sky_Master
# ==============================================================================

def create_shinkai_sky_node_group() -> bpy.types.ShaderNodeTree:
    name = "Shinkai_Anime_Sky_Master"
    ng = bpy.data.node_groups.get(name) or bpy.data.node_groups.new(name, "ShaderNodeTree")

    iface = GroupInterfaceHelper(ng)
    iface.clear()
    iface.add_output("Background", "NodeSocketShader")
    iface.add_output("Sky Color", "NodeSocketColor")

    # --- Panel 1: Atmospheric Gradient ---
    iface.panel("Sky Gradient")
    iface.add_input("Zenith Color", "NodeSocketColor", default=hex_rgba("#163A8A"))
    iface.add_input("Mid Sky Color", "NodeSocketColor", default=hex_rgba("#4A8CE0"))
    iface.add_input("Horizon Color", "NodeSocketColor", default=hex_rgba("#FFE2B0"))
    iface.add_input("Ground Color", "NodeSocketColor", default=hex_rgba("#232B45"))
    iface.add_input("Horizon Shift", "NodeSocketFloat", default=0.02, min_val=-0.5, max_val=0.5)
    iface.add_input("Horizon Sharpness", "NodeSocketFloat", default=1.6, min_val=0.2, max_val=6.0)

    # --- Panel 2: Sun Disc & Halo ---
    iface.panel("Sun & Halo")
    iface.add_input("Sun Direction", "NodeSocketVector", default=(0.45, 0.80, 0.35))
    iface.add_input("Sun Color", "NodeSocketColor", default=hex_rgba("#FFF9E6"))
    iface.add_input("Sun Size", "NodeSocketFloat", default=0.0022, min_val=0.0002, max_val=0.05)
    iface.add_input("Sun Sharpness", "NodeSocketFloat", default=0.0008, min_val=0.0001, max_val=0.02)
    iface.add_input("Sun Intensity", "NodeSocketFloat", default=5.5, min_val=0.0, max_val=25.0)
    iface.add_input("Halo Color", "NodeSocketColor", default=hex_rgba("#FFD89B"))
    iface.add_input("Halo Size", "NodeSocketFloat", default=0.32, min_val=0.02, max_val=1.5)
    iface.add_input("Halo Strength", "NodeSocketFloat", default=1.15, min_val=0.0, max_val=5.0)

    # --- Panel 3: Shinkai Cumulus Clouds ---
    iface.panel("Cumulus Clouds")
    iface.add_input("Cloud Enable", "NodeSocketFloat", default=1.0, min_val=0.0, max_val=1.0, subtype="FACTOR")
    iface.add_input("Cloud Coverage", "NodeSocketFloat", default=0.52, min_val=0.1, max_val=0.9, subtype="FACTOR")
    iface.add_input("Cloud Softness", "NodeSocketFloat", default=0.045, min_val=0.005, max_val=0.25)
    iface.add_input("Cloud Scale", "NodeSocketFloat", default=2.6, min_val=0.3, max_val=15.0)
    iface.add_input("Cloud Detail", "NodeSocketFloat", default=6.5, min_val=0.0, max_val=12.0)
    iface.add_input("Cloud Perspective Height", "NodeSocketFloat", default=1.5, min_val=0.2, max_val=5.0)
    iface.add_input("Cloud Lit Color", "NodeSocketColor", default=hex_rgba("#FFFDF8"))
    iface.add_input("Cloud Sun Rim Color", "NodeSocketColor", default=hex_rgba("#FFD996"))
    iface.add_input("Cloud Shadow Color", "NodeSocketColor", default=hex_rgba("#6476AA"))
    iface.add_input("Cloud Deep Shadow Color", "NodeSocketColor", default=hex_rgba("#384375"))
    iface.add_input("Cloud Shadow Contrast", "NodeSocketFloat", default=0.65, min_val=0.0, max_val=1.0, subtype="FACTOR")
    iface.add_input("Cloud Rim Width", "NodeSocketFloat", default=0.38, min_val=0.0, max_val=1.0, subtype="FACTOR")
    iface.add_input("Cloud Wind Offset", "NodeSocketVector", default=(0.0, 0.0, 0.0))

    # --- Panel 4: Stars, Grain & Exposure ---
    iface.panel("Stars & Exposure")
    iface.add_input("Stars Strength", "NodeSocketFloat", default=0.0, min_val=0.0, max_val=4.0)
    iface.add_input("Stars Scale", "NodeSocketFloat", default=180.0, min_val=20.0, max_val=600.0)
    iface.add_input("Painterly Sky Grain", "NodeSocketFloat", default=0.02, min_val=0.0, max_val=0.15)
    iface.add_input("Sky Exposure", "NodeSocketFloat", default=1.1, min_val=0.1, max_val=5.0)

    nodes = ng.nodes
    links = ng.links

    g_in = nodes.new("NodeGroupInput")
    g_in.location = (-1800, 0)
    g_out = nodes.new("NodeGroupOutput")
    g_out.location = (1650, 0)

    # 1. Unit Sky Ray Direction (TexCoord -> Generated normalized)
    tc = nodes.new("ShaderNodeTexCoord")
    tc.location = (-1800, 420)
    sky_dir = vec_math_node(nodes, links, "NORMALIZE", tc.outputs["Generated"], loc=(-1600, 420)).outputs["Vector"]
    sun_dir = vec_math_node(nodes, links, "NORMALIZE", g_in.outputs["Sun Direction"], loc=(-1600, 260)).outputs["Vector"]

    sep_dir = nodes.new("ShaderNodeSeparateXYZ")
    sep_dir.location = (-1400, 420)
    links.new(sky_dir, sep_dir.inputs["Vector"])
    dir_x, dir_y, dir_z = sep_dir.outputs["X"], sep_dir.outputs["Y"], sep_dir.outputs["Z"]

    # 2. Sky Gradient (Ground -> Horizon -> Mid -> Zenith)
    z_shifted = math_node(nodes, links, "SUBTRACT", dir_z, g_in.outputs["Horizon Shift"], loc=(-1180, 480))
    z_abs = math_node(nodes, links, "MAXIMUM", z_shifted, 0.0, loc=(-1000, 480))
    z_pow = math_node(
        nodes, links, "POWER", z_abs,
        math_node(nodes, links, "DIVIDE", 1.0, math_node(nodes, links, "MAXIMUM", g_in.outputs["Horizon Sharpness"], 0.1, loc=(-1180, 360)), loc=(-1000, 360)),
        clamp=True, loc=(-820, 460),
    )

    # Lower band (Horizon -> Mid) and Upper band (Mid -> Zenith)
    low_sky = mix_color_node(
        nodes, links,
        map_range_node(nodes, links, z_pow, 0.0, 0.48, 0.0, 1.0, clamp=True, loc=(-640, 520)),
        g_in.outputs["Horizon Color"], g_in.outputs["Mid Sky Color"], loc=(-440, 520)
    )
    upper_sky = mix_color_node(
        nodes, links,
        map_range_node(nodes, links, z_pow, 0.38, 1.0, 0.0, 1.0, clamp=True, loc=(-640, 360)),
        low_sky, g_in.outputs["Zenith Color"], loc=(-240, 460)
    )
    # Blend below horizon to Ground Color
    ground_mask = map_range_node(nodes, links, z_shifted, -0.12, 0.02, 0.0, 1.0, clamp=True, loc=(-440, 260))
    sky_col = mix_color_node(nodes, links, ground_mask, g_in.outputs["Ground Color"], upper_sky, loc=(-40, 380))

    # 3. Stars (Upper sky zenith)
    star_vor = nodes.new("ShaderNodeTexVoronoi")
    star_vor.feature = "F1"
    star_vor.location = (-840, 740)
    links.new(sky_dir, star_vor.inputs["Vector"])
    links.new(g_in.outputs["Stars Scale"], star_vor.inputs["Scale"])
    star_pin = math_node(
        nodes, links, "POWER",
        map_range_node(nodes, links, star_vor.outputs["Distance"], 0.0, 0.075, 1.0, 0.0, clamp=True, loc=(-640, 740)),
        4.5, clamp=True, loc=(-460, 740),
    )
    star_sky_mask = map_range_node(nodes, links, dir_z, 0.05, 0.45, 0.0, 1.0, clamp=True, loc=(-640, 620))
    star_amt = math_node(
        nodes, links, "MULTIPLY",
        math_node(nodes, links, "MULTIPLY", star_pin, star_sky_mask, loc=(-280, 700)),
        g_in.outputs["Stars Strength"], loc=(-120, 700),
    )
    sky_col = mix_color_node(nodes, links, star_amt, sky_col, (1.0, 0.98, 0.95, 1.0), blend="ADD", clamp=False, loc=(120, 480))

    # 4. Sun Disc & Atmospheric Halo
    sun_dot = vec_math_node(nodes, links, "DOT_PRODUCT", sky_dir, sun_dir, loc=(-1180, 140)).outputs["Value"]
    sun_dist = math_node(nodes, links, "SUBTRACT", 1.0, sun_dot, clamp=True, loc=(-980, 140))

    halo_t = map_range_node(nodes, links, sun_dist, 0.0, g_in.outputs["Halo Size"], 1.0, 0.0, clamp=True, loc=(-780, 80))
    halo_pow = math_node(nodes, links, "POWER", halo_t, 2.4, clamp=True, loc=(-580, 80))
    halo_amt = math_node(nodes, links, "MULTIPLY", halo_pow, g_in.outputs["Halo Strength"], loc=(-380, 80))
    sky_col = mix_color_node(nodes, links, halo_amt, sky_col, g_in.outputs["Halo Color"], blend="ADD", clamp=False, loc=(280, 360))

    sun_disc = map_range_node(
        nodes, links, sun_dist,
        from_min=g_in.outputs["Sun Size"],
        from_max=math_node(nodes, links, "ADD", g_in.outputs["Sun Size"], g_in.outputs["Sun Sharpness"], loc=(-780, 220)),
        to_min=1.0, to_max=0.0, clamp=True, loc=(-580, 220),
    )
    sun_amt = math_node(nodes, links, "MULTIPLY", sun_disc, g_in.outputs["Sun Intensity"], loc=(-380, 220))
    sky_col = mix_color_node(nodes, links, sun_amt, sky_col, g_in.outputs["Sun Color"], blend="ADD", clamp=False, loc=(460, 320))

    # 5. Perspective-Projected Anime Cumulus Clouds (3D Directional Self-Shadowing)
    z_proj = math_node(nodes, links, "MAXIMUM", dir_z, 0.07, loc=(-1180, -240))
    px = math_node(nodes, links, "DIVIDE", dir_x, z_proj, loc=(-980, -180))
    py = math_node(nodes, links, "DIVIDE", dir_y, z_proj, loc=(-980, -300))
    pz = math_node(nodes, links, "MULTIPLY", dir_z, g_in.outputs["Cloud Perspective Height"], loc=(-980, -420))

    comb_p = nodes.new("ShaderNodeCombineXYZ")
    comb_p.location = (-780, -280)
    links.new(px, comb_p.inputs["X"])
    links.new(py, comb_p.inputs["Y"])
    links.new(pz, comb_p.inputs["Z"])

    cloud_p = vec_math_node(nodes, links, "ADD", comb_p.outputs["Vector"], g_in.outputs["Cloud Wind Offset"], loc=(-580, -280)).outputs["Vector"]

    # Primary cloud shape
    c_noise = nodes.new("ShaderNodeTexNoise")
    c_noise.inputs["Roughness"].default_value = 0.58
    c_noise.inputs["Distortion"].default_value = 0.25
    c_noise.location = (-360, -240)
    links.new(cloud_p, c_noise.inputs["Vector"])
    links.new(g_in.outputs["Cloud Scale"], c_noise.inputs["Scale"])
    links.new(g_in.outputs["Cloud Detail"], c_noise.inputs["Detail"])

    # Secondary directional sample shifted toward Sun Direction for 3D cel shading
    sun_step = vec_math_node(nodes, links, "SCALE", sun_dir, scale=0.14, loc=(-580, -480)).outputs["Vector"]
    cloud_p_sun = vec_math_node(nodes, links, "ADD", cloud_p, sun_step, loc=(-360, -480)).outputs["Vector"]

    c_noise_sun = nodes.new("ShaderNodeTexNoise")
    c_noise_sun.inputs["Roughness"].default_value = 0.58
    c_noise_sun.inputs["Distortion"].default_value = 0.25
    c_noise_sun.location = (-160, -480)
    links.new(cloud_p_sun, c_noise_sun.inputs["Vector"])
    links.new(g_in.outputs["Cloud Scale"], c_noise_sun.inputs["Scale"])
    links.new(g_in.outputs["Cloud Detail"], c_noise_sun.inputs["Detail"])

    # Cloud silhouette mask (feathered cel edge + horizon fade)
    cov_inv = math_node(nodes, links, "SUBTRACT", 1.0, g_in.outputs["Cloud Coverage"], clamp=True, loc=(-360, -40))
    c_alpha_raw = map_range_node(
        nodes, links, c_noise.outputs["Fac"],
        from_min=math_node(nodes, links, "SUBTRACT", cov_inv, g_in.outputs["Cloud Softness"], clamp=True, loc=(-160, 0)),
        from_max=math_node(nodes, links, "ADD", cov_inv, g_in.outputs["Cloud Softness"], clamp=True, loc=(-160, -120)),
        to_min=0.0, to_max=1.0, clamp=True, loc=(40, -60),
    )
    horizon_fade = map_range_node(nodes, links, dir_z, 0.015, 0.16, 0.0, 1.0, clamp=True, loc=(40, -220))
    cloud_alpha = math_node(
        nodes, links, "MULTIPLY",
        math_node(nodes, links, "MULTIPLY", c_alpha_raw, horizon_fade, loc=(240, -120)),
        g_in.outputs["Cloud Enable"], clamp=True, loc=(420, -120),
    )

    # 3D Cloud Shading: Deep Shadow -> Cloud Shadow -> Cloud Lit -> Sun Rim
    # Where sun-shifted noise is denser than base noise, that area is self-shadowed
    diff_sun = math_node(nodes, links, "SUBTRACT", c_noise.outputs["Fac"], c_noise_sun.outputs["Fac"], loc=(60, -480))
    lit_raw = map_range_node(nodes, links, diff_sun, -0.06, 0.06, 0.0, 1.0, clamp=True, loc=(240, -480))
    # Combine directional relief with sun-alignment in sky
    sun_align = map_range_node(nodes, links, sun_dot, -0.4, 0.95, 0.25, 1.0, clamp=True, loc=(240, -640))
    cloud_lit_fac = mix_float_node(
        nodes, links, g_in.outputs["Cloud Shadow Contrast"], 0.75,
        math_node(nodes, links, "MULTIPLY", lit_raw, sun_align, clamp=True, loc=(440, -540)),
        loc=(620, -500),
    )

    c_shd = mix_color_node(
        nodes, links,
        map_range_node(nodes, links, cloud_lit_fac, 0.0, 0.35, 0.0, 1.0, clamp=True, loc=(620, -660)),
        g_in.outputs["Cloud Deep Shadow Color"], g_in.outputs["Cloud Shadow Color"], loc=(800, -560)
    )
    c_col = mix_color_node(
        nodes, links,
        map_range_node(nodes, links, cloud_lit_fac, 0.32, 0.62, 0.0, 1.0, clamp=True, loc=(800, -400)),
        c_shd, g_in.outputs["Cloud Lit Color"], loc=(980, -460)
    )

    # Silver-lining rim highlight along cloud edges facing sun
    edge_band = math_node(
        nodes, links, "MULTIPLY",
        map_range_node(nodes, links, c_alpha_raw, 0.10, 0.55, 1.0, 0.0, clamp=True, loc=(620, -280)),
        sun_align, clamp=True, loc=(800, -280),
    )
    rim_amt = math_node(nodes, links, "MULTIPLY", edge_band, g_in.outputs["Cloud Rim Width"], clamp=True, loc=(980, -280))
    c_col = mix_color_node(nodes, links, rim_amt, c_col, g_in.outputs["Cloud Sun Rim Color"], loc=(1140, -340))

    # Composite clouds onto sky
    sky_col = mix_color_node(nodes, links, cloud_alpha, sky_col, c_col, loc=(1200, 120))

    # 6. Subtle Painterly Gouache Sky Grain
    grain = nodes.new("ShaderNodeTexNoise")
    grain.inputs["Scale"].default_value = 140.0
    grain.inputs["Detail"].default_value = 3.0
    grain.location = (980, 420)
    links.new(sky_dir, grain.inputs["Vector"])
    g_val = math_node(
        nodes, links, "ADD",
        math_node(
            nodes, links, "MULTIPLY",
            math_node(nodes, links, "SUBTRACT", grain.outputs["Fac"], 0.5, loc=(1160, 420)),
            g_in.outputs["Painterly Sky Grain"], loc=(1300, 420),
        ),
        1.0, loc=(1420, 420),
    )
    # Apply subtle painterly grain via Hue/Sat Value socket
    hsv = nodes.new("ShaderNodeHueSaturation")
    hsv.location = (1380, 120)
    links.new(sky_col, hsv.inputs["Color"])
    links.new(g_val, hsv.inputs["Value"])

    bg = nodes.new("ShaderNodeBackground")
    bg.location = (1520, 120)
    links.new(hsv.outputs["Color"], bg.inputs["Color"])
    links.new(g_in.outputs["Sky Exposure"], bg.inputs["Strength"])

    links.new(bg.outputs["Background"], g_out.inputs["Background"])
    links.new(hsv.outputs["Color"], g_out.inputs["Sky Color"])
    return ng


# ==============================================================================
# 4. SHINKAI PRESETS, COMPOSITOR & SUN SYNC
# ==============================================================================

SKY_PRESETS = {
    "Daylight": {
        "Zenith Color": hex_rgba("#163C8E"),
        "Mid Sky Color": hex_rgba("#3D8AE0"),
        "Horizon Color": hex_rgba("#BCE6FF"),
        "Ground Color": hex_rgba("#24314A"),
        "Horizon Shift": 0.02,
        "Horizon Sharpness": 1.65,
        "Sun Direction": (0.45, 0.78, 0.44),
        "Sun Color": hex_rgba("#FFFDF2"),
        "Sun Size": 0.0020,
        "Sun Sharpness": 0.0007,
        "Sun Intensity": 6.0,
        "Halo Color": hex_rgba("#D6EEFF"),
        "Halo Size": 0.28,
        "Halo Strength": 0.85,
        "Cloud Lit Color": hex_rgba("#FFFFFF"),
        "Cloud Sun Rim Color": hex_rgba("#FFF7DC"),
        "Cloud Shadow Color": hex_rgba("#6A84BD"),
        "Cloud Deep Shadow Color": hex_rgba("#3D4E85"),
        "Stars Strength": 0.0,
        "Sky Exposure": 1.15,
    },
    "GoldenHour": {
        "Zenith Color": hex_rgba("#1B2866"),
        "Mid Sky Color": hex_rgba("#9B5888"),
        "Horizon Color": hex_rgba("#FFB070"),
        "Ground Color": hex_rgba("#271F33"),
        "Horizon Shift": 0.01,
        "Horizon Sharpness": 1.45,
        "Sun Direction": (0.52, 0.84, 0.16),
        "Sun Color": hex_rgba("#FFF4D4"),
        "Sun Size": 0.0028,
        "Sun Sharpness": 0.0012,
        "Sun Intensity": 7.5,
        "Halo Color": hex_rgba("#FF9E5E"),
        "Halo Size": 0.42,
        "Halo Strength": 1.45,
        "Cloud Lit Color": hex_rgba("#FFEAD6"),
        "Cloud Sun Rim Color": hex_rgba("#FFC878"),
        "Cloud Shadow Color": hex_rgba("#6E5C94"),
        "Cloud Deep Shadow Color": hex_rgba("#3B315E"),
        "Stars Strength": 0.15,
        "Sky Exposure": 1.15,
    },
    "Twilight": {
        "Zenith Color": hex_rgba("#0B0F2E"),
        "Mid Sky Color": hex_rgba("#3B357A"),
        "Horizon Color": hex_rgba("#E87C88"),
        "Ground Color": hex_rgba("#121324"),
        "Horizon Shift": -0.02,
        "Horizon Sharpness": 1.85,
        "Sun Direction": (0.48, 0.88, 0.04),
        "Sun Color": hex_rgba("#FFD6B8"),
        "Sun Size": 0.0024,
        "Sun Sharpness": 0.0015,
        "Sun Intensity": 3.5,
        "Halo Color": hex_rgba("#FF7A8A"),
        "Halo Size": 0.48,
        "Halo Strength": 1.10,
        "Cloud Lit Color": hex_rgba("#F2B8C6"),
        "Cloud Sun Rim Color": hex_rgba("#FF9E8A"),
        "Cloud Shadow Color": hex_rgba("#3A386E"),
        "Cloud Deep Shadow Color": hex_rgba("#1E1E42"),
        "Stars Strength": 1.8,
        "Sky Exposure": 1.05,
    },
}


def create_world_preset(preset_name: str, sky_ng: bpy.types.ShaderNodeTree) -> bpy.types.World:
    w_name = f"World_Shinkai_{preset_name}"
    world = bpy.data.worlds.get(w_name) or bpy.data.worlds.new(w_name)
    world.use_nodes = True
    nodes = world.node_tree.nodes
    links = world.node_tree.links
    nodes.clear()

    sky_node = nodes.new("ShaderNodeGroup")
    sky_node.node_tree = sky_ng
    sky_node.name = "Shinkai_Sky_Controller"
    sky_node.location = (0, 0)

    out = nodes.new("ShaderNodeOutputWorld")
    out.location = (320, 0)
    links.new(sky_node.outputs["Background"], out.inputs["Surface"])

    params = SKY_PRESETS.get(preset_name, {})
    for k, v in params.items():
        if k in sky_node.inputs:
            sky_node.inputs[k].default_value = v

    return world


def setup_shinkai_compositor(scene):
    scene.use_nodes = True
    nt = scene.node_tree
    nodes = nt.nodes
    links = nt.links
    nodes.clear()

    rl = nodes.new("CompositorNodeRLayers")
    rl.location = (-350, 0)

    glare = nodes.new("CompositorNodeGlare")
    glare.name = "Shinkai_Halation_Glow"
    glare.glare_type = "FOG_GLOW"
    glare.quality = "HIGH"
    glare.threshold = 0.95
    glare.size = 7
    glare.mix = -0.35
    glare.location = (-80, 0)

    lens = nodes.new("CompositorNodeLensdist")
    lens.name = "Shinkai_Chromatic_Edge"
    if "Distortion" in lens.inputs:
        lens.inputs["Distortion"].default_value = 0.0
    if "Dispersion" in lens.inputs:
        lens.inputs["Dispersion"].default_value = 0.003
    lens.location = (160, 0)

    comp = nodes.new("CompositorNodeComposite")
    comp.location = (400, 0)

    links.new(rl.outputs["Image"], glare.inputs["Image"])
    links.new(glare.outputs["Image"], lens.inputs["Image"])
    links.new(lens.outputs["Image"], comp.inputs["Image"])

    for area in bpy.context.screen.areas if bpy.context.screen else []:
        if area.type == "VIEW_3D":
            for space in area.spaces:
                if space.type == "VIEW_3D" and hasattr(space.shading, "use_compositor"):
                    space.shading.use_compositor = "ALWAYS"


def create_shinkai_material(
    name: str,
    base_rgba: tuple,
    shadow_rgba: tuple = None,
    bounce_rgba: tuple = None,
    rim_rgba: tuple = None,
    spec_strength: float = 0.35,
    brush_strength: float = 0.22,
) -> bpy.types.Material:
    """Create a material powered by `Shinkai_Toon_Object_Master`."""
    obj_ng = bpy.data.node_groups.get("Shinkai_Toon_Object_Master") or create_shinkai_object_node_group()
    mat = bpy.data.materials.get(name) or bpy.data.materials.new(name=name)
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    links = mat.node_tree.links
    nodes.clear()

    grp = nodes.new("ShaderNodeGroup")
    grp.node_tree = obj_ng
    grp.name = "Shinkai_Toon_Controller"
    grp.location = (0, 0)

    grp.inputs["Base Color"].default_value = base_rgba
    if shadow_rgba is not None:
        grp.inputs["Shadow Color"].default_value = shadow_rgba
    if bounce_rgba is not None:
        grp.inputs["Bounce Color"].default_value = bounce_rgba
    if rim_rgba is not None:
        grp.inputs["Rim Color"].default_value = rim_rgba
    grp.inputs["Specular Strength"].default_value = spec_strength
    grp.inputs["Painterly Brush Strength"].default_value = brush_strength

    out = nodes.new("ShaderNodeOutputMaterial")
    out.location = (320, 0)
    links.new(grp.outputs["Shader"], out.inputs["Surface"])
    return mat


def sync_sun_light_to_sky(scene=None):
    scene = scene or bpy.context.scene
    if not scene or not scene.world or not scene.world.use_nodes:
        return False
    sky_node = scene.world.node_tree.nodes.get("Shinkai_Sky_Controller")
    if not sky_node or "Sun Direction" not in sky_node.inputs:
        return False

    sun_obj = bpy.data.objects.get("Shinkai_Sun") or bpy.data.objects.get("Noir_Key_Sun")
    if not sun_obj:
        sun_obj = next((o for o in scene.objects if o.type == "LIGHT" and o.data.type == "SUN"), None)
    if not sun_obj:
        return False

    # Sun light shines along local -Z, so sun position in sky is local +Z
    sun_vec = (sun_obj.matrix_world.to_3x3() @ Vector((0.0, 0.0, 1.0))).normalized()
    sky_node.inputs["Sun Direction"].default_value = (sun_vec.x, sun_vec.y, sun_vec.z)
    return True


def ensure_sun_light(preset_name: str = "GoldenHour"):
    sun_obj = bpy.data.objects.get("Shinkai_Sun")
    if not sun_obj:
        sun_data = bpy.data.lights.new(name="Shinkai_Sun", type="SUN")
        sun_data.energy = 1.0
        sun_data.angle = math.radians(0.6)
        sun_obj = bpy.data.objects.new(name="Shinkai_Sun", object_data=sun_data)
        bpy.context.scene.collection.objects.link(sun_obj)

    dir_vec = Vector(SKY_PRESETS.get(preset_name, SKY_PRESETS["GoldenHour"])["Sun Direction"]).normalized()
    # Local +Z points toward dir_vec
    sun_obj.rotation_euler = dir_vec.to_track_quat("Z", "Y").to_euler()
    return sun_obj


# ==============================================================================
# 5. INTERACTIVE 3D VIEWPORT SIDEBAR PANEL (N-PANEL: SHINKAI)
# ==============================================================================

class SHINKAI_OT_ApplyPreset(bpy.types.Operator):
    bl_idname = "shinkai.apply_sky_preset"
    bl_label = "Apply Shinkai Sky Preset"
    preset_name: bpy.props.StringProperty(default="GoldenHour")

    def execute(self, context):
        sky_ng = bpy.data.node_groups.get("Shinkai_Anime_Sky_Master") or create_shinkai_sky_node_group()
        world = create_world_preset(self.preset_name, sky_ng)
        context.scene.world = world
        ensure_sun_light(self.preset_name)
        sync_sun_light_to_sky(context.scene)
        return {"FINISHED"}


class SHINKAI_OT_SyncSun(bpy.types.Operator):
    bl_idname = "shinkai.sync_sun_sky"
    bl_label = "Sync Sun Light -> Sky"

    def execute(self, context):
        ok = sync_sun_light_to_sky(context.scene)
        self.report({"INFO"} if ok else {"WARNING"}, "Synced Sun Direction to Sky" if ok else "No Sun light found")
        return {"FINISHED"}


class SHINKAI_OT_ConvertSelected(bpy.types.Operator):
    bl_idname = "shinkai.convert_selected"
    bl_label = "Convert Selected to Shinkai Toon"

    def execute(self, context):
        obj_ng = bpy.data.node_groups.get("Shinkai_Toon_Object_Master") or create_shinkai_object_node_group()
        count = 0
        for obj in context.selected_objects:
            if obj.type != "MESH":
                continue
            for slot in obj.material_slots:
                mat = slot.material
                if not mat or "Outline" in mat.name or mat.name.startswith("Shinkai_"):
                    continue
                # Extract approximate existing midtone color if possible
                base_col = hex_rgba("#D8B094")
                if mat.use_nodes:
                    for n in mat.node_tree.nodes:
                        if n.type == "VALTORGB" and len(n.color_ramp.elements) > 0:
                            mid_idx = len(n.color_ramp.elements) // 2
                            base_col = tuple(n.color_ramp.elements[mid_idx].color)
                            break
                        if n.type == "BSDF_PRINCIPLED" and "Base Color" in n.inputs:
                            base_col = tuple(n.inputs["Base Color"].default_value)
                            break
                new_mat = create_shinkai_material(
                    f"Shinkai_{mat.name}",
                    base_rgba=base_col,
                    shadow_rgba=hex_rgba("#5C5080"),
                    bounce_rgba=hex_rgba("#FF9B6A"),
                    rim_rgba=hex_rgba("#FFEBC2"),
                )
                slot.material = new_mat
                count += 1
        self.report({"INFO"}, f"Converted {count} material slot(s) to Shinkai Toon")
        return {"FINISHED"}


class SHINKAI_OT_BuildSuite(bpy.types.Operator):
    """Create the Shinkai node groups, worlds, sample material and compositor setup"""
    bl_idname = "shinkai.build_suite"
    bl_label = "Build / Install Shinkai Suite"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        try:
            main()
        except Exception as exc:
            self.report({"ERROR"}, "Suite setup failed: {}".format(exc))
            raise
        self.report({"INFO"}, "Shinkai Anime Suite created. Choose a sky preset below.")
        return {"FINISHED"}


class SHINKAI_PT_Panel(bpy.types.Panel):
    bl_label = "Makoto Shinkai Goo Suite"
    bl_idname = "SHINKAI_PT_main_panel"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Shinkai"

    def draw(self, context):
        layout = self.layout
        scene = context.scene

        setup_box = layout.box()
        setup_box.label(text="1DayStudio Anime Suite", icon="SHADING_RENDERED")
        setup_box.operator("shinkai.build_suite", text="Build / Rebuild Suite", icon="NODETREE")

        box = layout.box()
        box.label(text="Sky & Atmosphere Presets", icon="WORLD")
        row = box.row(align=True)
        for p_id, label in (("Daylight", "Day"), ("GoldenHour", "Sunset"), ("Twilight", "Twilight")):
            op = row.operator("shinkai.apply_sky_preset", text=label)
            op.preset_name = p_id
        box.operator("shinkai.sync_sun_sky", icon="LIGHT_SUN")

        if scene.world and scene.world.use_nodes:
            sky_node = scene.world.node_tree.nodes.get("Shinkai_Sky_Controller")
            if sky_node:
                sbox = layout.box()
                sbox.label(text="Live Sky Controllers", icon="NODE_COMPOSITING")
                for sock_name in (
                    "Cloud Coverage", "Cloud Softness", "Cloud Scale",
                    "Cloud Shadow Contrast", "Halo Strength", "Stars Strength", "Sky Exposure"
                ):
                    if sock_name in sky_node.inputs:
                        sbox.prop(sky_node.inputs[sock_name], "default_value", text=sock_name)

        obox = layout.box()
        obox.label(text="Object Shader Tools", icon="SHADING_RENDERED")
        obox.operator("shinkai.convert_selected", icon="MATERIAL")

        obj = context.active_object
        if obj and obj.active_material and obj.active_material.use_nodes:
            toon = obj.active_material.node_tree.nodes.get("Shinkai_Toon_Controller")
            if toon:
                tbox = layout.box()
                tbox.label(text=f"Active: {obj.active_material.name}", icon="NODE")
                for sock_name in (
                    "Base Color", "Shadow Color", "Shadow Threshold", "Shadow Feather",
                    "Bounce Color", "Bounce Band Strength", "Rim Color", "Rim Strength",
                    "Painterly Brush Strength", "Atmosphere Strength"
                ):
                    if sock_name in toon.inputs:
                        tbox.prop(toon.inputs[sock_name], "default_value", text=sock_name)


_CLASSES = (
    SHINKAI_OT_ApplyPreset,
    SHINKAI_OT_SyncSun,
    SHINKAI_OT_ConvertSelected,
    SHINKAI_OT_BuildSuite,
    SHINKAI_PT_Panel,
)


def register():
    """Register this add-on without changing the current scene."""
    for cls in _CLASSES:
        bpy.utils.register_class(cls)


def unregister():
    """Unregister classes in reverse order."""
    for cls in reversed(_CLASSES):
        try:
            bpy.utils.unregister_class(cls)
        except RuntimeError:
            pass


# ==============================================================================
# 6. MAIN ENTRYPOINT
# ==============================================================================

def main():
    scene = bpy.context.scene

    # Keep Standard view transform for faithful anime palette
    vt_items = {e.identifier for e in scene.view_settings.bl_rna.properties["view_transform"].enum_items}
    if "Standard" in vt_items:
        scene.view_settings.view_transform = "Standard"

    obj_ng = create_shinkai_object_node_group()
    sky_ng = create_shinkai_sky_node_group()

    # Build all 3 sky presets and activate GoldenHour
    create_world_preset("Daylight", sky_ng)
    golden = create_world_preset("GoldenHour", sky_ng)
    create_world_preset("Twilight", sky_ng)
    scene.world = golden

    ensure_sun_light("GoldenHour")
    sync_sun_light_to_sky(scene)
    setup_shinkai_compositor(scene)

    # Create a ready-to-assign example material
    sample_mat = create_shinkai_material(
        "Mat_Shinkai_Example",
        base_rgba=hex_rgba("#C8A88A"),
        shadow_rgba=hex_rgba("#5E5280"),
        bounce_rgba=hex_rgba("#FF9B6A"),
        rim_rgba=hex_rgba("#FFEAC2"),
    )

    # If scene has no mesh objects at all, spawn a quick preview sphere + ground plane
    has_meshes = any(o.type == "MESH" for o in scene.objects)
    if not has_meshes:
        bpy.ops.mesh.primitive_uv_sphere_add(segments=48, ring_count=32, radius=0.9, location=(0, 0, 1.0))
        sph = bpy.context.active_object
        sph.name = "Shinkai_Shader_Preview"
        bpy.ops.object.shade_smooth()
        sph.data.materials.append(sample_mat)

    print(
        f"[Shinkai Goo Suite] Created '{obj_ng.name}' (29 controls) & '{sky_ng.name}' (31 controls). "
        "Open View3D > N-Panel > Shinkai to control presets & materials!"
    )


