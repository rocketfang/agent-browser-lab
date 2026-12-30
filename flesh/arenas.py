"""Narrow internal arena storage for the optional, local forms profile."""
import re

# Only inactive interfaces. Keep numerical store, class and operation IDs
# unchanged so live objects cannot be confused with the next type.
INACTIVE = frozenset("""
animation_effect animation_timeline audio_buffer audio_buffer_source_node
audio_destination_node css_transform_component css_variable_reference_value
canvas_gradient canvas_pattern shared_worker visual_viewport
wake_lock_sentinel worker xml_http_request_upload media_metadata
message_channel offline_audio_context performance_server_timing
reporting_observer svg_angle svg_animated_length svg_preserve_aspect_ratio
style_property_map_read_only text_metrics
""".split())

OFF = "// Flesh inactive | "
DEFAULTS = "    Slots {} // Flesh field defaults\n"


def original(table):
    return table.replace(DEFAULTS.encode(), b"").replace(OFF.encode(), b"")


def prune(table):
    start = table.index(b"/// One arena per interface")
    end = table.index(b"pub fn indexed_len(", start)
    section = table[start:end].decode()
    slots = re.findall(r"pub (\w+): web\.Arena<web\.(\w+)>", section)
    names = {name for name, _ in slots}
    if len(slots) != 182 or not INACTIVE <= names or len(names) != len(slots):
        raise ValueError("Unexpected arena definitions")
    unused = {index for index, (name, _) in enumerate(slots, 1) if name in INACTIVE}

    # Preserve removed lines as comments so the unmodified input digest can
    # be checked on every build, even after an interrupted compiler run.
    def off(text):
        return "".join(OFF + line for line in text.splitlines(keepends=True))

    def field(match):
        return off(match[0]) if match[1] in INACTIVE else match[0]

    # The loader resolves names in every file before checking reachability.
    # Keep the accessor definitions intact. Any live caller referencing a
    # removed field will fail type checking instead of receiving a dummy.
    top, methods = section.split("/// Which arena a class", 1)
    top = re.sub(r"^    pub (\w+): web\.Arena<[^\n]*\n", field, top, flags=re.M)
    top = re.sub(r"^    if a\.(\w+)\.at\.len\(\)[^\n]*\n", field, top, flags=re.M)
    top = re.sub(r"^    Slots \{ [^\n]*\n", lambda m: off(m[0]) + DEFAULTS, top, flags=re.M)
    arm = re.compile(r"^        (\d+) => (?:\{\n(?:            [^\n]*\n)+        \}|[^\n]+)\n", re.M)
    methods = arm.sub(lambda m: off(m[0]) if int(m[1]) in unused else m[0], methods)
    body = top + "/// Which arena a class" + methods
    compiled = "".join(line for line in body.splitlines(True) if not line.startswith(OFF))
    if set(re.findall(r"pub (\w+): web\.Arena<", compiled)) != names - INACTIVE:
        raise ValueError("Unexpected arena fields")
    if {int(i) for i in re.findall(r"^        (\d+) =>", compiled, re.M)} != set(range(1, 183)) - unused:
        raise ValueError("Unexpected arena IDs")
    result = table[:start] + body.encode() + table[end:]
    if original(result) != table:
        raise ValueError("Staging must be reversible")
    return result
