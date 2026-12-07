# /// script
# dependencies = ["pillow>=10"]
# ///
"""Render C++ face layouts using their compiled numeral masks and onboard label glyphs.

Compile firmware/tests/clock_faces_test.cpp with a host C++17 compiler first.
"""
import argparse
import math
from pathlib import Path
import re
import shlex
import struct
import subprocess
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[2]
S = 4


def fonts():
    header = (ROOT/"firmware/tfx1/font/clock_numerals.h").read_text()
    masks = {}
    for name, w, h in re.findall(r"FaceFont (\w+) = \{(\d+), (\d+)", header):
        w, h = int(w), int(h)
        codes = re.search(rf"{name}Runs\[\] = \{{(.*?)\}};", header, re.S).group(1)
        runs = bytes.fromhex("".join(re.findall(r"0x([0-9a-f]{2})", codes)))
        pos = 0
        for n in range(10):
            alpha = bytearray()
            while len(alpha) < w*h:
                token = runs[pos]
                alpha.extend([17*(token & 15)] * ((token >> 4)+1))
                pos += 1
            assert len(alpha) == w*h
            masks[w,h,n] = Image.frombytes("L", (w,h), bytes(alpha))
        assert pos == len(runs)
    raw = (ROOT/"firmware/tfx1/font/font_main.h").read_text()
    vlw = bytes.fromhex("".join(re.findall("0x([0-9a-fA-F]{2})", raw)))
    count = struct.unpack_from(">I", vlw)[0]
    data = 24 + 28*count
    glyphs = {}
    for i in range(count):
        code, h, w, advance, dy, dx, _ = struct.unpack_from(">7i", vlw, 24+28*i)
        mask = Image.frombytes("L", (w,h), vlw[data:data+w*h]) if h*w else None
        glyphs[chr(code)] = advance, dx, dy, mask
        data += w*h
    return masks, glyphs


def rgb(number):
    return tuple((number >> s) & 255 for s in (16,8,0))


def render(lines, out):
    masks, glyphs = fonts()
    images = {}
    for line in lines.splitlines():
        op, *args = shlex.split(line)
        if op == "face":
            image = Image.new("RGB", (240*S,240*S))
            images[args[0]] = image
            draw = ImageDraw.Draw(image)
            continue
        if op == "text":
            x,y,mw,align,col,_ = map(int,args[:6])
            s = args[6]
            def width(t):
                return sum(6 if ch==" " else glyphs.get(ch,(8,))[0] for ch in t)
            if width(s)>mw:
                while s and width(s+"..")>mw: s=s[:-1]
                s+=".."
            x -= (0 if align==0 else (width(s)//2 if align==1 else width(s)))
            for ch in s:
                if ch==" ": x+=6; continue
                advance, dx, dy, mask = glyphs.get(ch,(8,0,0,None))
                if mask:
                    big = mask.resize((mask.width*S, mask.height*S),Image.Resampling.NEAREST)
                    px,py = (x+dx)*S,(y+6-dy)*S
                    image.paste(rgb(col),(px,py,px+big.width,py+big.height),big)
                x+=advance
            continue
        if op == "digit":
            x,y,w,h,n,col = map(int,args)
            mask = masks[w,h,n].resize((w*S,h*S),Image.Resampling.NEAREST)
            image.paste(rgb(col),(x*S,y*S,(x+w)*S,(y+h)*S),mask)
            continue
        if op=="fill":
            draw.rectangle((0,0,240*S,240*S),fill=rgb(int(args[0])))
            continue
        col = rgb(int(args[-2] if op=="arc" else args[-1]))
        nums = list(map(float,args[:-2] if op=="arc" else args[:-1]))
        def dot(x,y,r):
            draw.ellipse(((x-r)*S,(y-r)*S,(x+r)*S,(y+r)*S),fill=col)
        if op in ("rect","round"):
            x,y,w,h = nums[:4]
            box = (x*S,y*S,(x+w)*S-1,(y+h)*S-1)
            if op=="rect": draw.rectangle(box,fill=col)
            else: draw.rounded_rectangle(box,nums[4]*S,fill=col)
        elif op=="dot":
            dot(*nums)
        elif op=="line":
            x,y,ex,ey,w=nums
            draw.line((x*S,y*S,ex*S,ey*S),fill=col,width=max(1,round(w*S)))
            dot(x,y,w/2); dot(ex,ey,w/2)
        elif op=="arc":
            x,y,r,w,sweep=nums
            outer = r+w/2
            draw.arc(((x-outer)*S,(y-outer)*S,(x+outer)*S,(y+outer)*S),
                     -90,sweep-90,fill=col,width=max(1,round(w*S)))
            if sweep<360:
                a=math.radians(sweep)
                dot(x,y-r,w/2); dot(x+r*math.sin(a),y-r*math.cos(a),w/2)
    out.mkdir(parents=True,exist_ok=True)
    sheet = Image.new("RGB",(736,488),"#606361")
    for i,(key,frame) in enumerate(images.items()):
        draw = ImageDraw.Draw(frame)
        for k in range(7):
            x=87+k*11; r=3 if k==1 else 2
            draw.ellipse(((x-r)*S,(230-r)*S,(x+r)*S,(230+r)*S),
                         fill=rgb(0x39d0a8 if k==1 else 0x192029))
        frame=frame.resize((240,240),Image.Resampling.LANCZOS)
        frame.save(out/(key+".png"))
        sheet.paste(frame,((i%3)*248,(i//3)*248))
    sheet.save(out/"watch-faces.png")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("executable",type=Path)
    parser.add_argument("directory",type=Path)
    args=parser.parse_args()
    ops=subprocess.check_output([str(args.executable.resolve()),"--preview"]).decode("utf-8")
    render(ops,args.directory)
