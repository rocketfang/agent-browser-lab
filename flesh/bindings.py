"""Coalesce small generated IDL handlers in grouped and compact builds.

Blood closes over the transitive types of js.Runtime for every handler.
Each new handler accepts the original numeric ID, then runs the corresponding
body in a separate match arm. Keep the original definitions for verification.
"""
import re

CORE = {"document": 22, "dom": 171, "events": 57, "fetch": 27,
        "fileapi": 16, "html": 433, "navigation": 32, "storage": 63,
        "streams": 21, "url": 25, "window": 47}
OPTIONAL = {"animations": 21, "canvas": 149, "crypto": 4, "cssom": 119, "device": 24,
            "geometry": 77, "observers": 8, "performance": 23, "svg": 382, "typedom": 166,
            "webaudio": 7, "websockets": 5, "workers": 11, "xhr": 19}
AREAS = CORE | OPTIONAL
CHUNK = 12
START = "\n// Flesh compact IDL groups\n"
BODY = re.compile(r"^priv fn (\w+?)_(\d+)\(mut rt: js\.Runtime, a: js\.Args\)"
                  r" fails \{ js\.Throw \} \{\n((?:    .*\n)+)\}\n", re.M)
CALL = re.compile(r"^            (\d+) => (\w+?)_(\d+)\(mut rt, a\)\?\n", re.M)
GROUP = re.compile(r"^            (\d+) => flesh_group_([a-z]+)_\d+\(mut rt, a, id\)\?\n", re.M)


def original(content):
    src = content.decode().split(START)[0]
    return GROUP.sub(r"            \1 => \2_\1(mut rt, a)?\n", src).encode()


def grouped(area, content):
    source = content.decode()
    bodies = BODY.findall(source)
    calls = CALL.findall(source)
    if (len(bodies) != AREAS[area] or len({key for _, key, _ in bodies}) != len(bodies)
            or calls != [(key, area, key) for _, key, _ in bodies]
            or any(namespace != area for namespace, _, _ in bodies)):
        raise ValueError(f"Unexpected generated functions in {area}")
    groups = {}
    lines = []
    for first in range(0, len(bodies), CHUNK):
        function = f"flesh_group_{area}_{first}"
        lines.extend(["@inline(never)", f"priv fn {function}(mut rt: js.Runtime, a: js.Args, flesh_id: u32)"
                      " fails { js.Throw } {", "    match flesh_id {"])
        for _, key, body in bodies[first:first + CHUNK]:
            groups[key] = function
            lines.append(f"        {key} => {{")
            lines.extend("        " + line for line in body.splitlines())
            lines.append("        }")
        lines.extend(["        _ => web.bind.missing(mut rt)?", "    }", "}", ""])

    def redirect(match):
        key = match[1]
        return f"            {key} => {groups[key]}(mut rt, a, id)?\n"

    result = (CALL.sub(redirect, source) + START + "\n".join(lines)).encode()
    if original(result) != content or len(GROUP.findall(result.decode())) != len(bodies):
        raise ValueError("The grouped handler map must be reversible")
    return result
