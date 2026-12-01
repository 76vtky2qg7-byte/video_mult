#!/bin/bash
set -e
ffmpeg -y -v error -i output/cardiologist_vitaliy_01.mp4 -vf "select='eq(n,0)+eq(n,270)+eq(n,870)+eq(n,1560)+eq(n,2900)',scale=360:640" -fps_mode vfr -frames:v 5 qc_%d.png
python3 - << 'PY'
from PIL import Image
import glob
ims=[Image.open(f).convert('RGB') for f in sorted(glob.glob('qc_*.png'))]
sheet=Image.new('RGB',(360*len(ims),640))
for i,im in enumerate(ims): sheet.paste(im,(i*360,0))
sheet.save('qc_sheet.jpg',quality=88)
print("sheets:", len(ims))
PY
ffmpeg -v info -i output/cardiologist_vitaliy_01.mp4 -vf "blackdetect=d=0.15:pix_th=0.08" -an -f null - 2>&1 | grep -ci black || true
ffmpeg -y -v error -i output/cardiologist_vitaliy_01.mp4 -ss 73.5 -t 1.5 -ar 16000 -ac 1 chk.wav
ffprobe -v error -show_entries format=duration -of csv=p=0 chk.wav
