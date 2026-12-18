"""Render a validated circuit netlist as SVG and plain text."""
from html import escape
from math import isfinite

def render_circuit(components):
    if not isinstance(components, list) or not 1 <= len(components) <= 40:
        raise ValueError("Invalid component count")
    nodes = {}
    rows = []
    names = set()
    for c in components:
        name, a, b = (str(c[k]) for k in ("name", "a", "b"))
        kind = c["kind"]
        value = float(c["value"])
        if not all(0 < len(s) <= 40 for s in (name,a,b)) or name in names or a == b:
            raise ValueError("Invalid component or nodes")
        if kind not in ("R","V","I") or not isfinite(value) or (kind == "R" and value <= 0):
            raise ValueError("Invalid component value")
        names.add(name)
        for n in (a,b):
            nodes.setdefault(n, len(nodes))
        rows.append((name,a,b,kind,value))
    degree = {n:0 for n in nodes}
    for _,a,b,_,_ in rows:
        degree[a]+=1
        degree[b]+=1
    if min(degree.values()) < 2:
        raise ValueError("Floating node")
    seen = {rows[0][1]}
    while True:
        expanded = seen | {b for _,a,b,_,_ in rows if a in seen} | {a for _,a,b,_,_ in rows if b in seen}
        if expanded == seen:
            break
        seen = expanded
    if len(seen) != len(nodes):
        raise ValueError("Disconnected circuit")
    # Each component is drawn on a separate row with explicit endpoint labels.
    # Repeated node labels denote the same electrical node.
    height = 54*len(rows)+45
    svg = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 640 {height}" role="img" aria-label="Circuit netlist diagram"><g stroke="currentColor" fill="none" stroke-width="2">']
    labels = []
    ascii_rows = []
    for i,(name,a,b,kind,value) in enumerate(rows):
        y=32+54*i
        svg.append(f'<path d="M110 {y} H280 M360 {y} H530"/>')
        if kind=="R":
            svg.append(f'<rect x="280" y="{y-10}" width="80" height="20"/>')
        else:
            svg.append(f'<path d="M280 {y} H300 M340 {y} H360"/><circle cx="320" cy="{y}" r="20"/>')
        for x in (110,530):
            svg.append(f'<circle cx="{x}" cy="{y}" r="3" fill="currentColor"/>')
        unit={"R":"Ω","V":"V","I":"A"}[kind]
        for x,dy,s in ((100,5,a),(540,5,b),(320,-15,f"{name} {value:g} {unit}"),(320,17,kind if kind=="R" else ("+  −" if kind=="V" else "→"))):
            anchor="end" if x==100 else ("start" if x==540 else "middle")
            labels.append(f'<text x="{x}" y="{y+dy}" text-anchor="{anchor}">{escape(s)}</text>')
        ascii_rows.append(f"{a} --[{name}: {value:g} {unit}]-- {b}")
    svg.append('</g><g fill="currentColor" font-family="sans-serif" font-size="12">')
    svg.extend(labels)
    svg.append('</g></svg>')
    return {"svg":"".join(svg),"ascii":"\n".join(ascii_rows),"nodes":list(nodes)}
