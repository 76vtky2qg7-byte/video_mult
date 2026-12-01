from faster_whisper import WhisperModel
import json, wave, numpy as np

with wave.open("audio16k.wav","rb") as w:
    raw = w.readframes(w.getnframes())
audio = np.frombuffer(raw, dtype=np.int16).astype(np.float32)/32768.0

model = WhisperModel("small", device="cpu", compute_type="int8")
segments, info = model.transcribe(audio, language="ru", word_timestamps=True, vad_filter=False)

def ts(t):
    h=int(t//3600); m=int(t%3600//60); s=t%60
    return f"{h:02d}:{m:02d}:{s:06.3f}".replace('.',',')

data=[]; srt=[]; idx=1
for seg in segments:
    words=[{"word":w.word,"start":round(w.start,3),"end":round(w.end,3)} for w in (seg.words or [])]
    data.append({"start":round(seg.start,3),"end":round(seg.end,3),"text":seg.text.strip(),"words":words})
    srt.append(f"{idx}\n{ts(seg.start)} --> {ts(seg.end)}\n{seg.text.strip()}\n"); idx+=1

json.dump(data,open("transcript.json","w",encoding="utf-8"),ensure_ascii=False,indent=1)
open("transcript.srt","w",encoding="utf-8").write("\n".join(srt))
for d in data: print(f"[{d['start']:6.2f}-{d['end']:6.2f}] {d['text']}")
