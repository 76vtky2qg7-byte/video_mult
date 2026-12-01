#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Кардиолог Виталий — выпуск №1. Canvas-style 2D renderer (PIL) -> ffmpeg."""
import json, math, os, subprocess, sys
from PIL import Image, ImageDraw, ImageFilter

W, H, FPS = 1080, 1920, 30
DUR = 102.269375
NFRAMES = int(round(DUR * FPS))  # 3068

FONT_SANS = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
FONT_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
def F(path, size): return ImageFont.load_default() if False else ImageFont.truetype(path, size)
from PIL import ImageFont

TR = json.load(open("transcript.json", encoding="utf-8"))
WORDS = []
for seg in TR:
    WORDS.extend(seg["words"])

def word_time(sub):
    for w in WORDS:
        if sub.lower() in w["word"].lower():
            return w["start"]
    raise KeyError(sub)

# ---------------- helpers ----------------
def clamp(x, a=0.0, b=1.0): return max(a, min(b, x))
def lerp(a, b, t): return a + (b - a) * t
def ease(t): t = clamp(t); return t * t * (3 - 2 * t)
def ease_in_out(t): t = clamp(t); return t * t * t * (t * (6 * t - 15) + 10)

def seg_alpha(t, t0, t1, fade=0.4):
    """fade-in/out alpha for a scene interval"""
    if t < t0 or t > t1: return 0.0
    return ease(min((t - t0) / fade, (t1 - t) / fade, 1.0))

def multi_alpha(t, spans, fade=0.4):
    return max(seg_alpha(t, a, b, fade) for a, b in spans)

def bezier_points(p0, p1, p2, n=60):
    pts = []
    for i in range(n + 1):
        u = i / n
        x = (1-u)**2*p0[0] + 2*(1-u)*u*p1[0] + u*u*p2[0]
        y = (1-u)**2*p0[1] + 2*(1-u)*u*p1[1] + u*u*p2[1]
        pts.append((x, y))
    return pts

def poly_path(draw, pts, width, fill=None, outline=None, joint="curve"):
    draw.line(pts, fill=outline, width=width, joint=joint)

def rounded_card(img, box, radius, fill, outline=None, ow=0, shadow=True):
    d = ImageDraw.Draw(img)
    if shadow:
        sh = Image.new("RGBA", img.size, (0,0,0,0))
        sd = ImageDraw.Draw(sh)
        sd.rounded_rectangle([box[0]+8, box[1]+14, box[2]+8, box[3]+14], radius, fill=(0,0,0,90))
        sh = sh.filter(ImageFilter.GaussianBlur(10))
        img.alpha_composite(sh)
    d.rounded_rectangle(box, radius, fill=fill, outline=outline, width=ow)

def text_center(d, cx, cy, s, font, fill, stroke=0, scolor=(20,25,45)):
    d.text((cx, cy), s, font=font, fill=fill, anchor="mm", stroke_width=stroke, stroke_fill=scolor)

# ---------------- heart anatomy model ----------------
# Cross-section coordinate space (design units ~ px at scale 1.0, origin center)
# Viewer's left = patient's RIGHT side (venous, blue-ish deoxy). Viewer's right = LEFT side (arterial, red).
CHAMBERS = {
    "AD": dict(name_ru="Правое предсердие", name_la="Atrium dextrum",
               poly=[(-250,-330),(-60,-360),(-40,-120),(-260,-100)], color=(122,150,205)),
    "AS": dict(name_ru="Левое предсердие", name_la="Atrium sinistrum",
               poly=[(60,-350),(260,-310),(280,-90),(50,-110)], color=(235,110,105)),
    "VD": dict(name_ru="Правый желудочек", name_la="Ventriculus dexter",
               poly=[(-270,-70),(-40,-90),(-20,240),(-200,300),(-290,120)], color=(100,130,195)),
    "VS": dict(name_ru="Левый желудочек", name_la="Ventriculus sinister",
               poly=[(50,-80),(290,-60),(300,150),(160,330),(30,250)], color=(225,80,75)),
}
VALVES = {  # position, angle(radians of leaflet hinge), open_by phase
    "TV": dict(pos=(-150,-95), span=110, kind="av"),      # tricuspid: atrium->ventricle right side
    "MV": dict(pos=(170,-85),  span=110, kind="av"),      # mitral
    "PV": dict(pos=(-95,-330), span=80,  kind="sl"),      # pulmonary (opens systole)
    "AV": dict(pos=(120,-330), span=80,  kind="sl"),      # aortic valve at aorta root
}

def beat_phase(t):
    """cardiac cycle ~0.85s; returns (phase 0..1, systole 0..1 weight)"""
    P = 0.85
    ph = (t % P) / P
    # systole 0.0-0.40, diastole 0.40-1.0
    sys_w = 1.0 if ph < 0.40 else 0.0
    sys_smooth = math.exp(-((ph-0.2)**2)/0.012)          # contraction bump
    return ph, sys_smooth

def valve_open(t, key):
    ph, _ = beat_phase(t)
    if key in ("TV","MV"):   # open during diastole
        return 1.0 if (0.45 <= ph or ph <= 0.05) else 0.0
    else:                    # semilunar open during systole
        return 1.0 if 0.05 < ph < 0.45 else 0.0

def draw_heart_scene(img, t, *, scale=1.0, center=(W//2, 900), highlight=None,
                     show_labels=False, valves_visible=True, blood_dots=True,
                     av_open_boost=0.0, global_alpha=1.0):
    """Draw anatomical heart cross-section onto RGBA img."""
    layer = Image.new("RGBA", img.size, (0,0,0,0))
    d = ImageDraw.Draw(layer)
    ph, sysw = beat_phase(t)
    pulse = 1.0 + 0.05 * sysw
    S = scale * pulse

    def P(x, y):
        return (center[0] + x*S, center[1] + y*S)

    # -- great vessels behind heart --
    # Vena cavae (into AD)
    d.line([P(-300,-520), P(-260,-360)], fill=(90,115,175,255), width=int(58*S), joint="curve")
    d.line([P(-330,-430), P(-270,-330)], fill=(90,115,175,255), width=int(50*S), joint="curve")
    # Pulmonary artery from VD up-left then branches to lungs
    pa = [P(-95,-330), P(-120,-470), P(-260,-560)]
    d.line(pa, fill=(95,120,185,255), width=int(52*S), joint="curve")
    pb = [P(-120,-470), P(40,-590)]
    d.line(pb, fill=(95,120,185,255), width=int(44*S), joint="curve")
    # Pulmonary veins into AS (red)
    d.line([P(430,-500), P(280,-330)], fill=(225,120,110,255), width=int(34*S), joint="curve")
    d.line([P(450,-420), P(290,-280)], fill=(225,120,110,255), width=int(34*S), joint="curve")
    # Aorta: arch from LV root over to the right(down)
    aort_pts = bezier_points(P(120,-330), P(150,-620), P(330,-560), 40)
    aort_pts += bezier_points(P(330,-560), P(430,-500), P(420,-330), 30)[-1:]
    aort_pts += bezier_points(P(420,-330), P(430,-120), P(400,120), 30)[-1:]
    d.line(aort_pts, fill=(214,70,66,255), width=int(64*S), joint="curve")
    d.line(aort_pts, fill=(240,120,110,120), width=int(30*S), joint="curve")

    # -- chambers --
    for key, ch in CHAMBERS.items():
        pts = [P(x,y) for x,y in ch["poly"]]
        col = ch["color"]
        hl = (highlight == key)
        if hl:
            glow = Image.new("RGBA", img.size, (0,0,0,0))
            gd = ImageDraw.Draw(glow)
            gd.polygon(pts, fill=(255,235,120,180))
            glow = glow.filter(ImageFilter.GaussianBlur(26))
            layer.alpha_composite(glow)
            d = ImageDraw.Draw(layer)
        base = tuple(int(c*lerp(1.0,1.18,sysw)) for c in col) + (int(255*global_alpha),)
        d.polygon(pts, fill=base, outline=(70,40,55,int(255*global_alpha)), width=max(3,int(5*S)))
        # inner shading
        d.polygon([(px+int(10*S),py+int(10*S)) for px,py in pts], outline=(255,255,255,40), width=max(2,int(4*S)))

    # myocardium wall between ventricles (septum)
    d.line([P(5,-90), P(10,250)], fill=(150,80,90,int(255*global_alpha)), width=int(34*S))

    # -- valves --
    if valves_visible:
        for key, v in VALVES.items():
            op = valve_open(t, key)
            op = max(op, av_open_boost if key in ("AV","PV") else 0.0)
            cx, cy = P(*v["pos"]); sp = v["span"]*S
            if v["kind"] == "av":  # atrioventricular: two leaflets swing down when open
                ang = lerp(0.15, 1.05, op)
                for sgn in (-1, 1):
                    ex = cx + sgn*sp*0.5*math.cos(ang*0.6)
                    ey = cy + sp*0.55*math.sin(max(ang,0.2))
                    d.line([(cx - sgn*sp*0.5, cy), (ex, ey)], fill=(250,225,200,int(255*global_alpha)), width=int(14*S), joint="curve")
            else:  # semilunar: two cusps open upward
                gap = lerp(0.06, 0.5, op)
                for sgn in (-1, 1):
                    x1 = cx + sgn*sp*0.5; y1 = cy
                    x2 = cx + sgn*sp*gap; y2 = cy - sp*0.55
                    d.line([(x1,y1),(x2,y2)], fill=(250,225,200,int(255*global_alpha)), width=int(12*S), joint="curve")

    # -- flowing blood dots along correct route --
    if blood_dots:
        route_blue = [P(-300,-520), P(-250,-340), P(-150,-150), P(-150,-95), P(-120,120), P(-95,-320), P(-130,-480), P(-260,-560)]
        route_red  = [P(430,-500), P(270,-320), P(170,-120), P(170,-85), P(150,140), P(120,-320), P(300,-560), P(420,-350), P(405,100)]
        for route, col in ((route_blue,(150,180,240)), (route_red,(255,120,110))):
            for k in range(5):
                u = ((t*0.11 + k/5) % 1.0)
                idx = u*(len(route)-1); i0 = int(idx); fr = idx-i0
                p0 = route[i0]; p1 = route[min(i0+1,len(route)-1)]
                x = lerp(p0[0],p1[0],fr); y = lerp(p0[1],p1[1],fr)
                r = int(13*S)
                d.ellipse([x-r,y-r,x+r,y+r], fill=col+(int(230*global_alpha),))

    # -- labels --
    if show_labels and highlight:
        ch = CHAMBERS[highlight]
        xs = [P(x,y)[0] for x,y in ch["poly"]]; ys = [P(x,y)[1] for x,y in ch["poly"]]
        lx, ly = sum(xs)/len(xs), sum(ys)/len(ys)
        f1 = F(FONT_BOLD, int(44)); f2 = F(FONT_SANS, int(36))
        text_center(d, lx, ly-int(26*S), ch["name_ru"], f1, (255,255,255,int(255*global_alpha)), stroke=3)
        text_center(d, lx, ly+int(24*S), ch["name_la"], f2, (255,238,170,int(255*global_alpha)), stroke=3)
    elif show_labels:
        f1 = F(FONT_BOLD, int(40))
        for key in CHAMBERS:
            ch = CHAMBERS[key]
            xs = [P(x,y)[0] for x,y in ch["poly"]]; ys = [P(x,y)[1] for x,y in ch["poly"]]
            text_center(d, sum(xs)/len(xs), sum(ys)/len(ys), ch["name_la"], f1,
                        (255,255,255,int(210*global_alpha)), stroke=3)
    layer.putalpha(layer.split()[3].point(lambda a: int(a*global_alpha)))
    img.alpha_composite(layer)

# ---------------- background ----------------
def bg_gradient(top=(24,28,58), bottom=(52,26,66)):
    base = Image.new("RGB", (W, H))
    d = ImageDraw.Draw(base)
    for y in range(H):
        f = y/H
        d.line([(0,y),(W,y)], fill=tuple(int(lerp(a,b,f)) for a,b in zip(top,bottom)))
    return base.convert("RGBA")

BG_CACHE = {}
def get_bg(vignette=True):
    key = "bg"
    if key not in BG_CACHE:
        im = bg_gradient()
        if vignette:
            vig = Image.new("L", im.size, 0)
            vd = ImageDraw.Draw(vig)
            vd.ellipse([-W*0.35, -H*0.2, W*1.35, H*1.2], fill=255)
            vig = vig.filter(ImageFilter.GaussianBlur(180))
            dark = Image.new("RGBA", im.size, (10,8,24,255))
            im = Image.composite(im, dark, vig).convert("RGBA")
        # subtle stars/particles
        d = ImageDraw.Draw(im)
        import random
        rnd = random.Random(7)
        for _ in range(90):
            x, y = rnd.randint(0,W), rnd.randint(0,H)
            r = rnd.uniform(1.5,4.5)
            a = rnd.randint(25,70)
            d.ellipse([x-r,y-r,x+r,y+r], fill=(255,255,255,a))
        BG_CACHE[key] = im
    return BG_CACHE[key].copy()

# ---------------- character: Vitaliy ----------------
def draw_vitaliy(img, t, *, cx, cy, s=1.0, emotion="neutral", talking=True,
                 gesture="none", alpha=1.0):
    layer = Image.new("RGBA", img.size, (0,0,0,0))
    d = ImageDraw.Draw(layer)
    S = s
    bob = math.sin(t*2.1)*6*S
    head_c = (cx, cy-int(300*S)+bob)
    body_top = (cx, cy-int(150*S)+bob)

    # coat (white doctor coat) torso
    coat = [(cx-170*S, cy+240*S),(cx-150*S, cy-120*S),(cx-70*S, body_top[1]),
            (cx+70*S, body_top[1]),(cx+150*S, cy-120*S),(cx+170*S, cy+240*S)]
    d.polygon(coat, fill=(245,246,250,int(255*alpha)), outline=(120,130,160,int(255*alpha)))
    # shirt + tie
    d.polygon([(cx-52*S,body_top[1]+int(10*S)),(cx+52*S,body_top[1]+int(10*S)),
               (cx+34*S,cy+120*S),(cx-34*S,cy+120*S)], fill=(70,110,190,int(255*alpha)))
    d.polygon([(cx-14*S,body_top[1]+int(16*S)),(cx+14*S,body_top[1]+int(16*S)),
               (cx+8*S,cy+40*S),(cx,cy+70*S),(cx-8*S,cy+40*S)], fill=(200,60,70,int(255*alpha)))
    # lapels
    d.line([(cx-52*S,body_top[1]+int(8*S)),(cx-10*S,cy+60*S)], fill=(200,205,220,int(255*alpha)), width=int(10*S))
    d.line([(cx+52*S,body_top[1]+int(8*S)),(cx+10*S,cy+60*S)], fill=(200,205,220,int(255*alpha)), width=int(10*S))
    # stethoscope
    st = bezier_points((cx-60*S, body_top[1]+int(6*S)), (cx-95*S, cy+30*S), (cx-30*S, cy+90*S), 24)
    d.line(st, fill=(50,55,75,int(255*alpha)), width=int(9*S), joint="curve")
    st2 = bezier_points((cx+60*S, body_top[1]+int(6*S)), (cx+95*S, cy+30*S), (cx+30*S, cy+90*S), 24)
    d.line(st2, fill=(50,55,75,int(255*alpha)), width=int(9*S), joint="curve")
    er = int(16*S)
    d.ellipse([cx-30*S-er, cy+90*S-er, cx-30*S+er, cy+90*S+er], fill=(150,160,185,int(255*alpha)), outline=(60,65,85,int(255*alpha)), width=int(5*S))

    # arms
    def arm(side, ang_raise):
        sx = cx + side*int(140*S)
        sy = body_top[1] + int(40*S)
        ex = sx + side*int(120*S)*math.cos(ang_raise)
        ey = sy + int(150*S)*math.sin(ang_raise)
        d.line([(sx,sy),(ex,ey)], fill=(245,246,250,int(255*alpha)), width=int(46*S), joint="curve")
        hr = int(26*S)
        d.ellipse([ex-hr,ey-hr,ex+hr,ey+hr], fill=(242,196,160,int(255*alpha)), outline=(160,110,80,int(255*alpha)), width=int(4*S))
        return ex, ey
    g = gesture
    if g == "wave":
        arm(-1, 0.9); ex,ey = arm(1, -0.9 + math.sin(t*6)*0.25)
    elif g == "point":
        arm(-1, 0.75); ex,ey = arm(1, -0.35)
    elif g == "both_up":
        arm(-1, -0.7 + math.sin(t*5)*0.12); arm(1, -0.7 - math.sin(t*5)*0.12)
    else:
        arm(-1, 0.62); arm(1, 0.62)

    # neck
    d.rectangle([cx-30*S, head_c[1]+int(120*S), cx+30*S, body_top[1]+int(30*S)], fill=(242,196,160,int(255*alpha)))
    # head
    hx, hy = head_c
    hr = (110*S, 122*S)
    d.ellipse([hx-hr[0], hy-hr[1], hx+hr[0], hy+hr[1]], fill=(246,203,168,int(255*alpha)), outline=(170,120,90,int(255*alpha)))
    # hair
    d.pieslice([hx-hr[0]-4, hy-hr[1]-6, hx+hr[0]+4, hy+hr[1]*0.4], 180, 360, fill=(88,60,45,int(255*alpha)))
    # ears
    d.ellipse([hx-hr[0]-int(16*S), hy-20*S, hx-hr[0]+int(16*S), hy+30*S], fill=(246,203,168,int(255*alpha)))
    d.ellipse([hx+hr[0]-int(16*S), hy-20*S, hx+hr[0]+int(16*S), hy+30*S], fill=(246,203,168,int(255*alpha)))
    # glasses
    gr = int(38*S)
    for sgn in (-1,1):
        gx = hx + sgn*int(48*S)
        d.ellipse([gx-gr, hy-18*S-gr, gx+gr, hy-18*S+gr], outline=(45,50,70,int(255*alpha)), width=int(6*S))
        d.ellipse([gx-gr, hy-18*S-gr, gx+gr, hy-18*S+gr], fill=(200,225,255,int(70*alpha)))
    d.line([(hx-int(10*S), hy-18*S),(hx+int(10*S), hy-18*S)], fill=(45,50,70,int(255*alpha)), width=int(5*S))
    # eyes with blink
    blink = 1.0
    bt = t % 4.2
    if 4.0 < bt < 4.14: blink = 0.12
    look = math.sin(t*0.9)*4*S
    for sgn in (-1,1):
        ex_ = hx + sgn*int(48*S) + look
        ey_ = hy - int(18*S)
        d.ellipse([ex_-10*S, ey_-12*S*blink, ex_+10*S, ey_+12*S*blink], fill=(35,40,60,int(255*alpha)))
    # eyebrows by emotion
    eb = {"neutral": 0.0, "happy": -8*S, "wow": -16*S, "think": 4*S}[emotion]
    for sgn in (-1,1):
        bx = hx + sgn*int(48*S)
        tilt = -sgn*6*S if emotion=="think" else 0
        d.line([(bx-30*S, hy-58*S+eb+tilt),(bx+30*S, hy-58*S+eb-tilt)], fill=(88,60,45,int(255*alpha)), width=int(7*S))
    # nose
    d.line([(hx, hy-6*S),(hx+8*S, hy+22*S)], fill=(200,140,110,int(255*alpha)), width=int(5*S))
    # mouth (viseme from audio envelope + speech timing)
    open_ = 0.0
    if talking:
        env = speech_envelope(t)
        open_ = 4*S + 26*S*env
        wide = 34*S + 10*S*env
        d.ellipse([hx-wide, hy+40*S-open_*0.6, hx+wide, hy+40*S+open_], fill=(120,45,55,int(255*alpha)))
        d.rectangle([hx-wide, hy+40*S-open_*0.6, hx+wide, hy+40*S-open_*0.6+6*S], fill=(250,250,250,int(230*alpha)))
    else:
        d.arc([hx-30*S, hy+26*S, hx+30*S, hy+64*S], 20, 160, fill=(120,45,55,int(255*alpha)), width=int(6*S))
    layer.putalpha(layer.split()[3].point(lambda a: int(a)))
    img.alpha_composite(layer)

# speech envelope from word timestamps
_env_cache = None
def speech_envelope(t):
    global _env_cache
    import bisect
    starts = [w["start"] for w in WORDS]
    i = bisect.bisect_right(starts, t) - 1
    if i < 0: return 0.0
    w = WORDS[i]
    dur = max(w["end"] - w["start"], 0.05)
    u = (t - w["start"]) / dur
    if u > 1.0: 
        # small gap between words
        return 0.15
    # syllable-like modulation
    syl = 0.55 + 0.45*math.sin(u*math.pi*max(1, round(len(w["word"].strip('.,«»'))/2.2)))
    return clamp(math.sin(u*math.pi)**0.6 * syl, 0.05, 1.0)

# ---------------- captions ----------------
_cap_font = None
def draw_caption(img, t):
    global _cap_font
    seg = None
    for s in TR:
        if s["start"] - 0.1 <= t <= s["end"] + 0.1:
            seg = s; break
    if not seg: return
    txt = seg["text"]
    if len(txt) > 62:
        mid = len(txt)//2
        sp = txt.rfind(" ", 0, mid) if txt[:mid].count(" ")>0 else mid
        txt = txt[:sp] + "\n" + txt[sp:].lstrip()
    f = F(FONT_BOLD, 46)
    tmp = Image.new("RGBA", (10,10)); dd = ImageDraw.Draw(tmp)
    bb = dd.multiline_textbbox((0,0), txt, font=f, align="center")
    tw, th = bb[2]-bb[0], bb[3]-bb[1]
    pad = 34
    bx0 = (W-tw)//2 - pad; by1 = H - 150; by0 = by1 - th - pad*2
    card = Image.new("RGBA", img.size, (0,0,0,0))
    cd = ImageDraw.Draw(card)
    cd.rounded_rectangle([bx0, by0, bx0+tw+pad*2, by1+pad], 36, fill=(12,14,30,175))
    img.alpha_composite(card)
    d = ImageDraw.Draw(img)
    d.multiline_text((W//2, by0+pad), txt, font=f, fill=(255,255,255,255), anchor="ma",
                     align="center", stroke_width=2, stroke_fill=(0,0,0,200))

# ---------------- title cards / annotations ----------------
def annotation(img, t, text_ru, text_la, cx, cy, appear, fade=0.35, size=1.0, arrow_to=None):
    a = seg_alpha(t, appear, appear+99, fade)
    la_a = seg_alpha(t, appear+0.25, appear+99, fade)
    if a <= 0.01: return
    card = Image.new("RGBA", img.size, (0,0,0,0))
    d = ImageDraw.Draw(card)
    f1 = F(FONT_BOLD, int(52*size)); f2 = F(FONT_SANS, int(42*size))
    w1 = d.textlength(text_ru, font=f1); w2 = d.textlength(text_la, font=f2)
    bw = int(max(w1,w2) + 70*size); bh = int(150*size)
    box = [cx-bw//2, cy-bh//2, cx+bw//2, cy+bh//2]
    aa = int(215*a)
    d.rounded_rectangle(box, int(30*size), fill=(16,20,42,aa), outline=(255,215,110,aa), width=int(4*size))
    if arrow_to:
        ax, ay = arrow_to
        tip = (cx, cy + bh//2 if ay > cy else cy - bh//2)
        d.line([tip, (ax,ay)], fill=(255,215,110,aa), width=int(6*size))
        d.ellipse([ax-10*size, ay-10*size, ax+10*size, ay+10*size], fill=(255,215,110,aa))
    card.putalpha(card.split()[3].point(lambda v: int(v*a/max(a,0.01))*0 + v))
    img.alpha_composite(card)
    d = ImageDraw.Draw(img)
    text_center(d, cx, cy-int(28*size), text_ru, f1, (255,255,255,int(255*a)), stroke=2)
    text_center(d, cx, cy+int(34*size), text_la, f2, (255,225,130,int(255*la_a)), stroke=2)

def big_title(img, t, main, sub, appear, disappear, y=430):
    a = min(seg_alpha(t, appear, disappear, 0.5), 1.0)
    if a <= 0.01: return
    layer = Image.new("RGBA", img.size, (0,0,0,0))
    d = ImageDraw.Draw(layer)
    slide = (1-ease((t-appear)/0.6))*120 if t-appear < 0.6 else 0
    f1 = F(FONT_BOLD, 92); f2 = F(FONT_SANS, 50)
    text_center(d, W//2, y-slide, main, f1, (255,255,255,int(255*a)), stroke=4, scolor=(30,20,60))
    text_center(d, W//2, y+95-slide, sub, f2, (255,220,120,int(255*a)), stroke=3)
    img.alpha_composite(layer)

# ---------------- lung & body & circuit diagrams ----------------
def draw_lungs_scene(img, t, focus="both"):
    layer = Image.new("RGBA", img.size, (0,0,0,0))
    d = ImageDraw.Draw(layer)
    cx, cy = W//2, 880
    ph, sysw = beat_phase(t)
    breath = 1.0 + 0.03*math.sin(t*1.4)
    # heart small in middle
    draw_heart_on = (cx, cy)
    # lungs as lobes
    for sgn, name in ((-1,"Правое лёгкое"),(1,"Левое лёгкое")):
        pts = bezier_points((cx+sgn*180, cy-260), (cx+sgn*430*breath, cy-160), (cx+sgn*330, cy+260), 30)
        pts += bezier_points((cx+sgn*330, cy+260), (cx+sgn*160, cy+300), (cx+sgn*170, cy-120), 20)[-1:]
        col = (190,120,150,235) if focus!="oxygenate" else (200,140,170,235)
        d.polygon(pts, fill=col, outline=(120,70,95,255), width=6)
        # bronchi lines
        for k in range(3):
            d.line([(cx+sgn*120, cy-60+k*70),(cx+sgn*(240+40*k), cy-90+k*80)], fill=(255,255,255,90), width=8)
    # O2 sparkles near lungs when oxygenating
    if focus == "oxygenate":
        import random
        rnd = random.Random(int(t*6))
        for _ in range(14):
            x = cx + rnd.choice([-1,1])*rnd.randint(200,400); y = cy + rnd.randint(-240,240)
            a = int(120+120*math.sin(t*5+x))
            d.text((x,y), "O₂", font=F(FONT_BOLD,34), fill=(120,230,255,a), anchor="mm")
    # mini heart in center (static shape)
    hs = 0.5
    draw_mini_heart(d, cx, cy, hs, t)
    img.alpha_composite(layer)

def draw_mini_heart(d, cx, cy, s, t):
    ph, sysw = beat_phase(t)
    r = 120*s*(1+0.06*sysw)
    d.polygon([(cx, cy+r*1.1),(cx-r, cy-r*0.1),(cx-r*0.55, cy-r),(cx, cy-r*0.45),
               (cx+r*0.55, cy-r),(cx+r, cy-r*0.1)], fill=(210,70,75,255), outline=(120,40,50,255))

def draw_body_scene(img, t):
    """systemic circulation: heart -> aorta -> body silhouette returning"""
    layer = Image.new("RGBA", img.size, (0,0,0,0))
    d = ImageDraw.Draw(layer)
    cx = W//2
    # simple standing figure outline
    d.ellipse([cx-90, 380, cx+90, 560], outline=(255,235,210,255), width=10)          # head
    d.line([(cx,560),(cx,1050)], fill=(255,235,210,255), width=16)                     # spine
    d.line([(cx,640),(cx-170,860)], fill=(255,235,210,255), width=14)                  # arms
    d.line([(cx,640),(cx+170,860)], fill=(255,235,210,255), width=14)
    d.line([(cx,1050),(cx-120,1360)], fill=(255,235,210,255), width=16)
    d.line([(cx,1050),(cx+120,1360)], fill=(255,235,210,255), width=16)
    # heart position
    hx, hy = cx-40, 700
    draw_mini_heart(d, hx, hy, 0.7, t)
    # aorta up then down the body
    ap = bezier_points((hx, hy-80), (hx+120, hy-220), (hx+90, hy+40), 30)
    ap += bezier_points((hx+90, hy+40), (hx+80, hy+400), (hx+60, hy+900), 30)[-1:]
    d.line(ap, fill=(220,70,66,255), width=22, joint="curve")
    # traveling dots down the aorta & back up (blue)
    for k in range(6):
        u = ((t*0.14 + k/6) % 1.0)
        idx = u*(len(ap)-1); i0=int(idx); fr=idx-i0
        p0=ap[i0]; p1=ap[min(i0+1,len(ap)-1)]
        x=lerp(p0[0],p1[0],fr); y=lerp(p0[1],p1[1],fr)
        d.ellipse([x-12,y-12,x+12,y+12], fill=(255,120,110,255))
    vp = [(hx+200, 1300),(hx+160, 900),(hx+120, 500),(hx+20, hy+40)]
    for k in range(5):
        u = ((t*0.12 + k/5 + 0.5) % 1.0)
        idx = u*(len(vp)-1); i0=int(idx); fr=idx-i0
        p0=vp[i0]; p1=vp[min(i0+1,len(vp)-1)]
        x=lerp(p0[0],p1[0],fr); y=lerp(p0[1],p1[1],fr)
        d.ellipse([x-11,y-11,x+11,y+11], fill=(150,180,240,255))
    img.alpha_composite(layer)

def draw_conduction(img, t, cam_scale=1.0, cam_center=(W//2,900)):
    """SA node -> AV node -> bundle -> Purkinje sparks over heart."""
    layer = Image.new("RGBA", img.size, (0,0,0,0))
    d = ImageDraw.Draw(layer)
    P = lambda x,y: (cam_center[0]+x*cam_scale, cam_center[1]+y*cam_scale)
    cycle = t % 0.85
    nodes = [("SA", P(-190,-300), 0.00), ("AV", P(10,-140), 0.16),
             ("L", P(120,120), 0.30), ("R", P(-110,140), 0.30), ("Apex", P(10,260), 0.40)]
    path = [nodes[0][1], nodes[1][1]]
    pp = bezier_points(nodes[1][1], P(5,-40), nodes[4][1], 20)
    path += pp
    frac = clamp(cycle/0.5)
    upto = max(2, int(frac*len(path)))
    d.line(path[:upto], fill=(255,220,90,230), width=int(10*cam_scale), joint="curve")
    for name, pos, delay in nodes:
        lit = cycle >= delay and cycle < delay + 0.28
        r = (26 if lit else 14)*cam_scale
        col = (255,235,110,255) if lit else (255,235,110,110)
        d.ellipse([pos[0]-r,pos[1]-r,pos[0]+r,pos[1]+r], fill=col)
        if lit:
            rr = r*2.2
            d.ellipse([pos[0]-rr,pos[1]-rr,pos[0]+rr,pos[1]+rr], outline=(255,240,150,90), width=int(6*cam_scale))
    img.alpha_composite(layer)

def draw_battery_joke(img, t, appear):
    a = seg_alpha(t, appear, appear+3.2, 0.4)
    if a<=0.01: return
    layer = Image.new("RGBA", img.size, (0,0,0,0))
    d = ImageDraw.Draw(layer)
    cx, cy = W-260, 560
    w,h = 120,230
    d.rounded_rectangle([cx-w//2, cy-h//2, cx+w//2, cy+h//2], 18, fill=(60,180,90,int(240*a)), outline=(20,60,30,int(240*a)), width=6)
    d.rectangle([cx-28, cy-h//2-22, cx+28, cy-h//2], fill=(20,60,30,int(240*a)))
    d.text((cx, cy-30), "+", font=F(FONT_BOLD,80), fill=(255,255,255,int(240*a)), anchor="mm")
    d.text((cx, cy+60), "−", font=F(FONT_BOLD,80), fill=(255,255,255,int(240*a)), anchor="mm")
    shake = math.sin(t*22)*6*a
    d.line([(cx-90+shake, cy-160),(cx+90+shake, cy+160)], fill=(255,90,90,int(230*a)), width=14)
    img.alpha_composite(layer)

def draw_blood_drop(img, t, cx, cy, s=1.0, happy=True, alpha=1.0):
    layer = Image.new("RGBA", img.size, (0,0,0,0))
    d = ImageDraw.Draw(layer)
    wob = math.sin(t*3)*8*s
    R = 130*s
    pts = bezier_points((cx+wob, cy-R*1.35), (cx-R*1.05+wob*0.4, cy-R*0.1), (cx, cy+R), 30)
    pts += bezier_points((cx, cy+R), (cx+R*1.05+wob*0.4, cy-R*0.1), (cx+wob, cy-R*1.35), 30)[-1:]
    glow = Image.new("RGBA", img.size, (0,0,0,0))
    gd = ImageDraw.Draw(glow); gd.polygon(pts, fill=(255,80,80,140))
    glow = glow.filter(ImageFilter.GaussianBlur(24)); layer.alpha_composite(glow)
    d = ImageDraw.Draw(layer)
    d.polygon(pts, fill=(228,60,66,int(255*alpha)), outline=(140,30,40,int(255*alpha)))
    d.ellipse([cx-R*0.45+wob, cy-R*0.55, cx-R*0.1+wob, cy-R*0.2], fill=(255,180,180,int(160*alpha)))
    er = int(13*s)
    for sgn in (-1,1):
        ex = cx+sgn*int(42*s)+wob; ey = cy-int(10*s)
        d.ellipse([ex-er,ey-er,ex+er,ey+er], fill=(40,20,25,int(255*alpha)))
        d.ellipse([ex-er*0.4,ey-er*0.5,ex+er*0.2,ey], fill=(255,255,255,int(220*alpha)))
    if happy:
        d.arc([cx-int(34*s)+wob, cy+int(14*s), cx+int(34*s)+wob, cy+int(58*s)], 10, 170, fill=(60,20,25,int(255*alpha)), width=int(7*s))
    img.alpha_composite(layer)

def draw_ecg(img, t, y=1500, appear=86.0):
    a = seg_alpha(t, appear, appear+99, 0.5)
    if a<=0.01: return
    layer = Image.new("RGBA", img.size, (0,0,0,0))
    d = ImageDraw.Draw(layer)
    x0, x1 = 80, W-80
    pts=[]
    period=260
    for x in range(x0, x1, 4):
        u=(x + int(t*220)) % period
        yy=y
        if u<60: yy=y-18*math.sin(u/60*math.pi)
        elif 90<u<105: yy=y+70
        elif 105<u<120: yy=y-110
        elif 120<u<135: yy=y+55
        elif 170<u<215: yy=y-26*math.sin((u-170)/45*math.pi)
        pts.append((x,yy))
    d.line(pts, fill=(120,255,160,int(230*a)), width=7, joint="curve")
    f=F(FONT_BOLD,40)
    text_center(d, W//2, y-210, "Экспрессия ЭКГ • реальный ритм твоего сердца", f, (200,255,215,int(230*a)), stroke=2)
    img.alpha_composite(layer)

def draw_pulse_rings(img, t, cx, cy, appear, period=0.85):
    a = seg_alpha(t, appear, appear+99, 0.5)
    if a<=0.01: return
    layer = Image.new("RGBA", img.size, (0,0,0,0))
    d = ImageDraw.Draw(layer)
    for k in range(3):
        u = ((t/period + k/3) % 1.0)
        r = 60 + u*520
        al = int(160*(1-u)*a)
        d.ellipse([cx-r, cy-r, cx+r, cy+r], outline=(255,110,110,al), width=8)
    img.alpha_composite(layer)

def scene_tag(img, text, t, appear, hide):
    a = min(seg_alpha(t, appear, hide, 0.4), 1.0)
    if a<=0.01: return
    layer = Image.new("RGBA", img.size, (0,0,0,0))
    d = ImageDraw.Draw(layer)
    f = F(FONT_BOLD, 44)
    wpx = d.textlength(text, font=f)
    x = 60; y = 210
    d.rounded_rectangle([x, y, x+wpx+56, y+86], 26, fill=(16,20,42,int(200*a)), outline=(255,215,110,int(200*a)), width=4)
    d.text((x+28, y+43), text, font=f, fill=(255,255,255,int(255*a)), anchor="lm")
    img.alpha_composite(layer)

# ---------------- timeline anchors (real word timings) ----------------
T = {k: word_time(k) for k in ["Привет,", "Виталий,", "«Кор».", "-синиструм.", "-декстер,",
                               "-синистер.", "двери", "клапанами.", "лёгкие,", "аортой.", "аорта.",
                               "батарейка?", "проводящая", "импульсы.", "ритм.", "каплей", "куда"]}
print("anchors:", T, file=sys.stderr)
T_COR = T["«Кор»."] - 0.8
T_AD = word_time("-декструм,") if any("-декструм" in w["word"] for w in WORDS) else T["-синиструм."] - 4.0
T_4CAM = word_time("камеры,") if any("камер" in w["word"] for w in WORDS) else 25.5
T_VENT = T["-декстер,"]
T_DOORS = T["двери"]
T_VALVE = T["клапанами."]
T_INTEREST = word_time("интересное.") - 1.2
T_LUNGS = T["лёгкие,"] - 2.6
T_BODY = word_time("организму.") - 3.0
T_AORTA = T["аортой."] - 1.5
T_WHO = word_time("сокращаться?") - 2.5
T_BATT = T["батарейка?"]
T_SYST = T["проводящая"] - 3.6
T_IMP = T["импульсы."]
T_FIN = word_time("смотрел") - 0.6
T_NEXT = word_time("следующем") - 0.4
T_END = DUR

SCENES = [
    (0.0,   8.9,  "intro"),
    (8.9,   14.3, "host"),
    (14.3,  16.9, "cor"),
    (16.9,  23.8, "beat100k"),
    (23.8,  28.8, "four_chambers"),
    (28.8,  35.5, "atria"),
    (35.5,  41.9, "ventricles"),
    (41.9,  45.6, "doors"),
    (45.6,  51.6, "valves"),
    (51.6,  59.6, "pulmonary"),
    (59.6,  64.0, "systemic"),
    (64.0,  69.8, "aorta"),
    (69.8,  75.1, "battery"),
    (75.1,  86.6, "conduction"),
    (86.6,  92.7, "watching"),
    (92.7,  T_END,"finale"),
]

def scene_of(t):
    for a,b,name in SCENES:
        if a <= t < b: return name
    return "finale"

# ---------------- frame composition ----------------
def compose(t):
    img = get_bg()
    name = scene_of(t)
    ph, sysw = beat_phase(t)

    if name == "intro":
        cx, cy = W//2, 940
        draw_pulse_rings(img, t, cx, cy, 1.2)
        draw_heart_scene(img, t, scale=1.5, center=(cx, cy), show_labels=False, valves_visible=True)
        big_title(img, t, "Двигатель жизни", "Как устроено сердце • выпуск 1", 0.3, 8.9, y=430)
        scene_tag(img, "⏱ Работает всю жизнь", t, 4.5, 8.9)

    elif name == "host":
        draw_heart_scene(img, t, scale=0.75, center=(W//2, 470), show_labels=False)
        draw_vitaliy(img, t, cx=W//2, cy=1210, s=1.25, emotion="happy", talking=True, gesture="wave")
        big_title(img, t, "Кардиолог Виталий", "твой проводник внутрь сердца", 9.1, 14.3, y=1560)

    elif name == "cor":
        draw_heart_scene(img, t, scale=1.7, center=(W//2, 950), show_labels=False)
        big_title(img, t, "Сердце", "Cor  •  на латыни «Кор»", 14.4, 16.9, y=420)

    elif name == "beat100k":
        cx, cy = W//2, 900
        draw_pulse_rings(img, t, cx, cy, 16.9)
        draw_heart_scene(img, t, scale=1.35, center=(cx, cy))
        a = seg_alpha(t, 17.2, 23.8, 0.4)
        if a > 0.01:
            layer = Image.new("RGBA", img.size, (0,0,0,0)); d = ImageDraw.Draw(layer)
            f = F(FONT_BOLD, 120)
            text_center(d, W//2, 380, "100 000", f, (255,220,120,int(255*a)), stroke=5)
            f2 = F(FONT_SANS, 52)
            text_center(d, W//2, 480, "сокращений в сутки", f2, (255,255,255,int(255*a)), stroke=3)
            img.alpha_composite(layer)
        draw_vitaliy(img, t, cx=170, cy=1560, s=0.75, emotion="wow", talking=True, gesture="point")

    elif name == "four_chambers":
        draw_heart_scene(img, t, scale=1.45, center=(W//2, 930), show_labels=True)
        big_title(img, t, "4 камеры", "два предсердия + два желудочка", 24.0, 28.8, y=380)
        a = seg_alpha(t, 25.0, 28.8, 0.4)
        if a>0.01:
            layer = Image.new("RGBA", img.size, (0,0,0,0)); d = ImageDraw.Draw(layer)
            f = F(FONT_BOLD, 60)
            text_center(d, W//2, 1500, "2 + 2 = 4", f, (255,255,255,int(230*a)), stroke=3)
            img.alpha_composite(layer)

    elif name == "atria":
        hi = "AD" if t < T["-синиструм."]-1.6 else "AS"
        draw_heart_scene(img, t, scale=1.55, center=(W//2, 950), highlight=hi, show_labels=True)
        scene_tag(img, "Предсердия", t, 28.9, 35.5)

    elif name == "ventricles":
        hi = "VD" if t < T["-синистер."]-1.8 else "VS"
        draw_heart_scene(img, t, scale=1.55, center=(W//2, 950), highlight=hi, show_labels=True)
        scene_tag(img, "Желудочки", t, 35.6, 41.9)

    elif name == "doors":
        draw_heart_scene(img, t, scale=1.5, center=(W//2, 950), show_labels=False)
        a = seg_alpha(t, 42.2, 45.6, 0.4)
        if a>0.01:
            layer = Image.new("RGBA", img.size,(0,0,0,0)); d = ImageDraw.Draw(layer)
            f = F(FONT_BOLD, 56)
            text_center(d, W//2, 380, "Четыре комнаты — специальные двери", f, (255,255,255,int(255*a)), stroke=3)
            img.alpha_composite(layer)
        draw_vitaliy(img, t, cx=180, cy=1560, s=0.72, emotion="neutral", talking=True, gesture="point")

    elif name == "valves":
        # zoom on valve area
        draw_heart_scene(img, t, scale=2.1, center=(W//2, 1150), valves_visible=True)
        big_title(img, t, "Клапаны", "Stomalia • только вперёд!", 45.8, 51.6, y=360)
        a = seg_alpha(t, 48.2, 51.6, 0.4)
        if a>0.01:
            layer = Image.new("RGBA", img.size,(0,0,0,0)); d = ImageDraw.Draw(layer)
            f = F(FONT_BOLD, 54)
            text_center(d, W//2, 1620, "✖ Обратный ход закрыт", f, (255,150,150,int(255*a)), stroke=3)
            img.alpha_composite(layer)

    elif name == "pulmonary":
        draw_lungs_scene(img, t, focus="oxygenate" if t > T_LUNGS else "both")
        a = seg_alpha(t, 52.0, 59.6, 0.4)
        if a>0.01:
            layer = Image.new("RGBA", img.size,(0,0,0,0)); d = ImageDraw.Draw(layer)
            f = F(FONT_BOLD, 60)
            text_center(d, W//2, 350, "Малый круг: сердце → лёгкие", f, (255,255,255,int(255*a)), stroke=3)
            f2 = F(FONT_SANS, 46)
            text_center(d, W//2, 430, "кровь насыщается кислородом O₂", f2, (150,230,255,int(255*a)), stroke=2)
            img.alpha_composite(layer)
        scene_tag(img, "Corpus pulmonale • цикл 1", t, 53.0, 59.6)

    elif name == "systemic":
        draw_body_scene(img, t)
        a = seg_alpha(t, 59.8, 64.0, 0.4)
        if a>0.01:
            layer = Image.new("RGBA", img.size,(0,0,0,0)); d = ImageDraw.Draw(layer)
            f = F(FONT_BOLD, 60)
            text_center(d, W//2, 300, "Большой круг: сердце → всё тело", f, (255,255,255,int(255*a)), stroke=3)
            img.alpha_composite(layer)

    elif name == "aorta":
        draw_heart_scene(img, t, scale=1.35, center=(W//2-60, 1050))
        annotation(img, t, "Главная артерия тела", "Aorta", W//2, 380, T_AORTA, arrow_to=(W//2+210, 620))
        scene_tag(img, "Aorta • большой круг", t, 64.2, 69.8)

    elif name == "battery":
        draw_heart_scene(img, t, scale=1.4, center=(W//2, 900))
        draw_battery_joke(img, t, T_BATT-0.6)
        draw_vitaliy(img, t, cx=185, cy=1560, s=0.72, emotion="think", talking=True, gesture="point")
        a = seg_alpha(t, 70.0, 75.1, 0.4)
        if a>0.01:
            layer = Image.new("RGBA", img.size,(0,0,0,0)); d = ImageDraw.Draw(layer)
            f = F(FONT_BOLD, 58)
            text_center(d, W//2, 380, "Кто даёт команду сокращаться?", f, (255,255,255,int(255*a)), stroke=3)
            img.alpha_composite(layer)

    elif name == "conduction":
        draw_heart_scene(img, t, scale=1.4, center=(W//2, 950))
        draw_conduction(img, t, cam_scale=1.4, cam_center=(W//2, 950))
        annotation(img, t, "Собственная проводящая система", "Impulsus cordis", W//2, 380, T_SYST)
        a = seg_alpha(t, T_IMP, 86.6, 0.4)
        if a>0.01:
            layer = Image.new("RGBA", img.size,(0,0,0,0)); d = ImageDraw.Draw(layer)
            f = F(FONT_BOLD, 56)
            text_center(d, W//2, 1560, "Электрический импульс → ритм", f, (255,235,120,int(255*a)), stroke=3)
            img.alpha_composite(layer)
        scene_tag(img, "Узел Keith–Flack → пучок Гиса", t, 76.5, 86.6)

    elif name == "watching":
        cx, cy = W//2, 760
        draw_pulse_rings(img, t, cx, cy, 86.6)
        draw_heart_scene(img, t, scale=1.15, center=(cx, cy))
        draw_ecg(img, t, y=1330, appear=87.0)
        draw_vitaliy(img, t, cx=180, cy=1690, s=0.7, emotion="happy", talking=True, gesture="wave")
        a = seg_alpha(t, 86.8, 92.7, 0.4)
        if a>0.01:
            layer = Image.new("RGBA", img.size,(0,0,0,0)); d = ImageDraw.Draw(layer)
            f = F(FONT_BOLD, 54)
            text_center(d, W//2, 330, "Пока ты смотрел — уже десятки ударов!", f, (255,255,255,int(255*a)), stroke=3)
            img.alpha_composite(layer)

    else:  # finale
        cx, cy = W//2, 700
        draw_heart_scene(img, t, scale=0.95, center=(cx, cy-60), global_alpha=0.85)
        bounce_y = cy+560 + abs(math.sin(t*2.6))*-90
        draw_blood_drop(img, t, cx, bounce_y, s=1.15)
        draw_vitaliy(img, t, cx=185, cy=1520, s=0.8, emotion="happy", talking=True, gesture="both_up")
        a = seg_alpha(t, 92.9, T_END, 0.5)
        if a>0.01:
            layer = Image.new("RGBA", img.size,(0,0,0,0)); d = ImageDraw.Draw(layer)
            f = F(FONT_BOLD, 66)
            text_center(d, W//2, 300, "Удивительно, правда?", f, (255,255,255,int(255*a)), stroke=3)
            f2 = F(FONT_BOLD, 50)
            text_center(d, W//2, 380, "СЛЕДУЮЩИЙ ВЫПУСК: путешествие капли крови", f2, (255,220,120,int(255*a)), stroke=3)
            img.alpha_composite(layer)
        scene_tag(img, "Капля крови • продолжение…", t, 95.5, T_END)

    draw_caption(img, t)
    return img.convert("RGB")

# ---------------- main render ----------------
def run_shard(start, end):
    import subprocess
    proc = subprocess.Popen(
        ["ffmpeg","-y","-v","error","-f","rawvideo","-pix_fmt","rgb24","-s",f"{W}x{H}",
         "-r",str(FPS),"-i","pipe:0","-an","-c:v","libx264","-preset","veryfast","-crf","20",
         "-pix_fmt","yuv420p", f"part_{start:05d}.mp4"],
        stdin=subprocess.PIPE)
    for i in range(start, end):
        t = i / FPS
        proc.stdin.write(compose(t).tobytes())
        if (i-start) % 150 == 0:
            print(f"shard {start}: frame {i}/{end}", file=sys.stderr, flush=True)
    proc.stdin.close(); proc.wait()
    print(f"part_{start:05d}.mp4 done", file=sys.stderr, flush=True)

def worker(args):
    run_shard(*args)

if __name__ == "__main__":
    import multiprocessing as mp
    if len(sys.argv) > 1 and sys.argv[1] == "preview":
        # save preview frames at given seconds
        for s in [float(x) for x in sys.argv[2:]]:
            compose(s).save(f"preview_{int(s*1000)}.png")
        sys.exit(0)
    SHARDS = max(2, os.cpu_count() or 2)
    step = math.ceil(NFRAMES / SHARDS / 30) * 30
    ranges = []
    a = 0
    while a < NFRAMES:
        b = min(a + step, NFRAMES)
        ranges.append((a, b)); a = b
    with mp.Pool(min(SHARDS, os.cpu_count())) as pool:
        pool.map(worker, ranges)
