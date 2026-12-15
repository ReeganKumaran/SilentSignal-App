"""Builds the README diagrams from one definition: SilentSignal.drawio (editable in draw.io) and one SVG per page.

    python docs/diagrams/build.py
"""
from __future__ import annotations

from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

OUT = Path(__file__).resolve().parent
FONT = "Helvetica, Arial, sans-serif"
DASH = ' stroke-dasharray="7 5"'
# style -> (fill, border, text)
STYLE = {
    "input": ("#E7F0F3", "#48707C", "#12262C"), "step": ("#FFFFFF", "#48707C", "#12262C"),
    "core": ("#12262C", "#12262C", "#FFFFFF"), "calm": ("#E4F3EA", "#1F7A4D", "#0F3D27"),
    "warn": ("#FFF0CC", "#B57A00", "#4A3200"), "alert": ("#B8231A", "#B8231A", "#FFFFFF"),
    "ack": ("#E3EDFB", "#2C5FA8", "#15325C"), "cloud": ("#F4EEFB", "#7A55AD", "#3A2459"),
    "ask": ("#FFFFFF", "#B57A00", "#4A3200"),
}


class Page:
    def __init__(self, name: str, file: str, title: str, w: int, h: int, top: int = 0):
        self.top = top  # empty space to cut off above the picture
        self.name, self.file, self.title, self.w, self.h = name, file, title, w, h
        self.groups, self.nodes, self.edges = [], {}, []

    def group(self, x, y, w, h, label, dashed=False):
        self.groups.append((x, y, w, h, label, dashed))

    def node(self, id_, x, y, w, h, text, style="step", shape="box"):
        self.nodes[id_] = (x, y, w, h, text.split("\n"), style, shape)

    def edge(self, a, b, label="", via=(), out="r", into="l", dashed=False, at=None, o=0.5, i=0.5):
        """out / into: side of the box (l r t b); o / i: position along that side (0..1); via: corner points."""
        self.edges.append((a, b, label, list(via), out, into, dashed, at, o, i))

    def port(self, id_, side, pos):
        x, y, w, h = self.nodes[id_][:4]
        return {"l": (x, y + h * pos), "r": (x + w, y + h * pos), "t": (x + w * pos, y), "b": (x + w * pos, y + h)}[side]


def svg(p: Page) -> str:
    s = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 {p.top} {p.w} {p.h - p.top}" width="{p.w}" height="{p.h - p.top}" role="img" '
         f'aria-label={quoteattr(p.title)} font-family="{FONT}">', f"<title>{escape(p.title)}</title>",
         '<defs><marker id="a" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="8" markerHeight="8" orient="auto">'
         '<path d="M0 0L10 5L0 10z" fill="#3B5560"/></marker></defs>', f'<rect width="{p.w}" height="{p.h}" fill="#FFFFFF"/>']
    for x, y, w, h, label, dashed in p.groups:
        s.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="10" fill="#F7F9FA" stroke="#B9C7CC" '
                 f'stroke-width="1.5"{DASH if dashed else ""}/>')
        s.append(f'<text x="{x + 14}" y="{y + 25}" font-size="16" font-weight="700" fill="#3B5560">{escape(label)}</text>')
    labels = []
    for a, b, label, via, out, into, dashed, at, o, i in p.edges:
        pts = [p.port(a, out, o), *via, p.port(b, into, i)]
        s.append(f'<polyline points="{" ".join(f"{x:g},{y:g}" for x, y in pts)}" fill="none" stroke="#3B5560" '
                 f'stroke-width="2"{DASH if dashed else ""} marker-end="url(#a)"/>')
        if label:
            x, y = at or ((pts[0][0] + pts[1][0]) / 2, (pts[0][1] + pts[1][1]) / 2)
            labels.append(f'<rect x="{x - len(label) * 3.9 - 4:g}" y="{y - 11:g}" width="{len(label) * 7.8 + 8:g}" height="21" '
                          f'fill="#FFFFFF" rx="3"/><text x="{x:g}" y="{y + 5:g}" font-size="14" text-anchor="middle" '
                          f'fill="#12262C">{escape(label)}</text>')
    for x, y, w, h, lines, style, shape in p.nodes.values():
        fill, border, ink = STYLE[style]
        if shape == "ask":
            s.append(f'<polygon points="{x + w / 2:g},{y} {x + w},{y + h / 2:g} {x + w / 2:g},{y + h} {x},{y + h / 2:g}" '
                     f'fill="{fill}" stroke="{border}" stroke-width="2"/>')
        else:
            s.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="7" fill="{fill}" stroke="{border}" stroke-width="2"/>')
        top = y + h / 2 - (len(lines) - 1) * 9.5 + 5
        for n, line in enumerate(lines):
            bold = ' font-weight="700"' if n == 0 else ""
            s.append(f'<text x="{x + w / 2:g}" y="{top + n * 19:g}" font-size="{16 if n == 0 else 14}"{bold} '
                     f'text-anchor="middle" fill="{ink}">{escape(line)}</text>')
    return "\n".join([*s, *labels, "</svg>"]) + "\n"


def drawio(pages: list[Page]) -> str:
    out = ['<mxfile host="app.diagrams.net">']
    for n, p in enumerate(pages):
        c = [f'<diagram id="p{n}" name={quoteattr(p.name)}><mxGraphModel dx="1200" dy="800" grid="1" gridSize="10" page="1" '
             f'pageWidth="{p.w}" pageHeight="{p.h}" background="#FFFFFF"><root><mxCell id="0"/><mxCell id="1" parent="0"/>']
        geo = '<mxGeometry x="{}" y="{}" width="{}" height="{}" as="geometry"/>'
        for k, (x, y, w, h, label, dashed) in enumerate(p.groups):
            c.append(f'<mxCell id="g{k}" value={quoteattr(label)} style="rounded=1;arcSize=3;html=1;fillColor=#F7F9FA;strokeColor=#B9C7CC;'
                     f'dashed={int(dashed)};verticalAlign=top;align=left;spacingLeft=10;spacingTop=4;fontStyle=1;fontSize=16;'
                     f'fontColor=#3B5560;" vertex="1" parent="1">{geo.format(x, y, w, h)}</mxCell>')
        for id_, (x, y, w, h, lines, style, shape) in p.nodes.items():
            fill, border, ink = STYLE[style]
            html = f"<b>{escape(lines[0])}</b>" + "".join(f'<br><font style="font-size:14px">{escape(t)}</font>' for t in lines[1:])
            kind = "rhombus;" if shape == "ask" else "rounded=1;arcSize=10;"
            c.append(f'<mxCell id="{id_}" value={quoteattr(html)} style="{kind}whiteSpace=wrap;html=1;fillColor={fill};strokeColor={border};'
                     f'fontColor={ink};strokeWidth=2;fontSize=16;" vertex="1" parent="1">{geo.format(x, y, w, h)}</mxCell>')
        xy = {"l": lambda t: (0, t), "r": lambda t: (1, t), "t": lambda t: (t, 0), "b": lambda t: (t, 1)}
        for k, (a, b, label, via, o_, i_, dashed, _, o, i) in enumerate(p.edges):
            (ex, ey), (nx, ny) = xy[o_](o), xy[i_](i)
            pts = "".join(f'<mxPoint x="{x:g}" y="{y:g}"/>' for x, y in via)
            c.append(f'<mxCell id="e{k}" value={quoteattr(label)} style="edgeStyle=none;html=1;strokeColor=#3B5560;strokeWidth=2;fontSize=14;'
                     f'labelBackgroundColor=#FFFFFF;endArrow=block;endFill=1;dashed={int(dashed)};exitX={ex:g};exitY={ey:g};entryX={nx:g};'
                     f'entryY={ny:g};" edge="1" parent="1" source="{a}" target="{b}"><mxGeometry relative="1" as="geometry">'
                     f'<Array as="points">{pts}</Array></mxGeometry></mxCell>')
        out.append("".join(c) + "</root></mxGraphModel></diagram>")
    return "\n".join([*out, "</mxfile>"]) + "\n"


def system() -> Page:
    p = Page("1 System", "system", "SilentSignal system: bedside sensors, on-device features, fusion, alerts and people", 1440, 700)
    p.group(20, 20, 230, 560, "Bedside")
    p.group(280, 20, 830, 560, "Laptop at the ward: raw video and audio never leave memory", True)
    p.group(1140, 20, 280, 560, "People")
    p.node("cam", 40, 70, 190, 80, "Camera\nwebcam, 30 fps", "input")
    p.node("mic", 40, 190, 190, 80, "Microphone\n16 kHz", "input")
    p.node("pi", 40, 310, 190, 110, "Raspberry Pi 5\npulse sensor + ADS1115\nOLED, buzzer", "input")
    p.node("face", 300, 60, 220, 70, "Face\nMediaPipe, pain action units")
    p.node("move", 300, 150, 220, 70, "Movement\nMediaPipe pose")
    p.node("sound", 300, 240, 220, 70, "Sound\nYAMNet: groan, cry, scream")
    p.node("pulse", 300, 330, 220, 70, "Pulse\nonly if steady and still")
    p.node("fuse", 590, 140, 210, 170, "Fusion, every second\npersonal baseline\nscore 0 to 1\nconfidence\nplain reasons", "core")
    p.node("sm", 870, 170, 210, 110, "Alert state machine\nhold time, cooldown\nescalation, recovery", "alert")
    p.node("scale", 590, 370, 210, 70, "Pain scale for nurses\nPAINAD, FLACC, CPOT")
    p.node("db", 590, 480, 210, 70, "SQLite\nnumbers and events only")
    p.node("learn", 870, 400, 210, 90, "Learns from the ward\nfalse alarms raise the bar\nwhat care helped", "ack")
    p.node("dash", 1160, 60, 240, 70, "Dashboard\nwhat, why, what to do", "ack")
    p.node("call", 1160, 150, 240, 70, "Phone call\npress 1 to acknowledge", "ack")
    p.node("app", 1160, 240, 240, 70, "Phone app, Telegram\nsame alert, same button", "ack")
    p.node("alarm", 1160, 330, 240, 70, "Central alarm\nif nobody takes the call", "alert")
    p.node("nurse", 1160, 460, 240, 90, "Nurse goes to the bed\nrecords check and care", "calm")
    p.node("gem", 590, 610, 210, 70, "Gemini\nwrites the sentence only", "cloud")
    p.node("tw", 1160, 610, 240, 70, "Twilio / ElevenLabs\nplaces the call, speaks", "cloud")
    p.edge("cam", "face", via=[(262, 110), (262, 95)])
    p.edge("cam", "move", via=[(262, 110), (262, 185)])
    p.edge("mic", "sound", via=[(262, 230), (262, 275)])
    p.edge("pi", "pulse")
    for n, at in (("face", .15), ("move", .38), ("sound", .62), ("pulse", .85)):
        y = p.port(n, "r", .5)[1]
        t = p.port("fuse", "l", at)[1]
        p.edge(n, "fuse", via=[(555, y), (555, t)], i=at)
    p.edge("fuse", "sm")
    p.edge("fuse", "scale", out="b", into="t")
    p.edge("scale", "db", out="b", into="t")
    for n in ("dash", "call", "app", "alarm"):
        y = p.port(n, "l", .5)[1]
        p.edge("sm", n, via=[(1120, 225), (1120, y)])
    p.edge("alarm", "nurse", out="b", into="t")
    p.edge("nurse", "learn", via=[(1120, 505), (1120, 445)], out="l", into="r")
    p.edge("learn", "sm", out="t", into="b")
    p.edge("sm", "gem", "reasons, no media", via=[(835, 245), (835, 645)], out="l", into="r", o=.68, dashed=True, at=(918, 600))
    p.edge("sm", "tw", via=[(1105, 258), (1105, 645)], out="r", into="l", o=.8, dashed=True)
    return p


def decision() -> Page:
    p = Page("2 Decision", "decision", "How SilentSignal turns one second of signals into a level, and what stops false alarms", 1440, 520)
    p.node("in", 20, 200, 190, 110, "One second\nface, sound,\nmovement, pulse", "input")
    p.node("see", 250, 185, 200, 140, "Can we see or\nhear the patient?", "ask", "ask")
    p.node("blind", 250, 420, 200, 80, "Unable to assess\nnever shown as calm", "warn")
    p.node("base", 490, 200, 200, 110, "Compare with this\npatient's own calm\n2 min baseline", "step")
    p.node("w", 730, 120, 260, 120, "Weighted score\nface 0.4, sound 0.3\nmovement 0.2, pulse 0.1", "core")
    p.node("f", 730, 290, 260, 120, "Pain face alone\nstrong, brows lowered,\nnot smiling or laughing", "core")
    p.node("thr", 1030, 185, 170, 140, "Over the\nthreshold?", "ask", "ask")
    p.node("calm", 1030, 420, 170, 80, "Calm or watch\nearly warning", "calm")
    p.node("hold", 1240, 120, 180, 100, "Must last\n15 s, or 5 s for\nface + groan", "warn")
    p.node("al", 1240, 290, 180, 100, "Alert\nwith reasons", "alert")
    p.node("cap", 730, 20, 260, 60, "Pulse adds 0.10 at most", "step")
    p.node("fb", 1030, 20, 390, 60, "Each false-alarm tap makes this bed stricter", "ack")
    p.edge("in", "see")
    p.edge("see", "base", "yes", at=(468, 238))
    p.edge("see", "blind", "no", out="b", into="t", at=(370, 372))
    p.edge("base", "w", via=[(710, 255), (710, 180)])
    p.edge("base", "f", via=[(710, 255), (710, 350)])
    p.edge("cap", "w", out="b", into="t")
    p.edge("w", "thr", via=[(1010, 180), (1010, 255)])
    p.edge("f", "thr", via=[(1010, 350), (1010, 255)])
    p.edge("fb", "thr", out="b", into="t", o=85 / 390)
    p.edge("thr", "calm", "no", out="b", into="t", at=(1135, 372))
    p.edge("thr", "hold", "yes", via=[(1220, 255), (1220, 170)], at=(1219, 215))
    p.edge("hold", "al", out="b", into="t")
    return p


def response() -> Page:
    p = Page("3 Response", "response", "What happens after an alert: call, escalation, central alarm, acknowledgement, follow-up", 1440, 600, top=65)
    p.node("al", 20, 110, 180, 90, "Alert\nbed, reasons, scale", "alert")
    p.node("n1", 250, 110, 200, 90, "Nurse 1's phone rings\nat once", "step")
    p.node("take", 500, 85, 200, 140, "Takes\nthe call?", "ask", "ask")
    p.node("one", 750, 110, 200, 90, "Hears the reasons\npresses 1", "step")
    p.node("ack", 1000, 110, 200, 90, "Acknowledged\nall calls stop", "ack")
    p.node("bed", 1250, 110, 170, 90, "Nurse at the bed\ncheck and care note", "calm")
    p.node("alarm", 500, 300, 200, 110, "Central alarm\nsiren on the dashboard\nbuzzer at the bedside", "alert")
    p.node("n2", 250, 310, 200, 90, "Nurse 2\nafter 2 min", "warn")
    p.node("gu", 250, 460, 200, 90, "Guardian\nafter 4 min", "warn")
    p.node("go", 750, 310, 200, 90, "Anyone: I am going\ndashboard or phone app", "step")
    p.node("fol", 1250, 300, 170, 110, "Follow-up\n30 minutes:\ndid it help?", "step")
    p.node("ok", 1250, 490, 170, 80, "Back to baseline\nlearned for next time", "calm")
    p.node("again", 1000, 310, 200, 90, "Still high\nalert again", "alert")
    p.edge("al", "n1")
    p.edge("n1", "take")
    p.edge("take", "one", "yes", at=(722, 136))
    p.edge("one", "ack")
    p.edge("ack", "bed")
    p.edge("take", "alarm", "no, or 45 s", out="b", into="t", at=(600, 262))
    p.edge("n1", "n2", "not acknowledged", out="b", into="t", at=(350, 255))
    p.edge("n2", "gu", out="b", into="t")
    p.edge("n2", "alarm")
    p.edge("alarm", "go")
    p.edge("go", "ack", via=[(975, 355), (975, 255), (1100, 255)], into="b")
    p.edge("bed", "fol", out="b", into="t")
    p.edge("fol", "ok", "yes", out="b", into="t", at=(1335, 450))
    p.edge("fol", "again", "no", out="l", into="r", at=(1225, 338))
    p.edge("again", "al", via=[(1100, 580), (110, 580)], out="b", into="b")
    return p


if __name__ == "__main__":
    pages = [system(), decision(), response()]
    (OUT / "SilentSignal.drawio").write_text(drawio(pages), encoding="utf-8")
    for page in pages:
        (OUT / f"{page.file}.svg").write_text(svg(page), encoding="utf-8")
    print("wrote SilentSignal.drawio and", ", ".join(f"{q.file}.svg" for q in pages))
