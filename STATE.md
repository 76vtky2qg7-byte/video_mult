# STATE — Кардиолог Виталий, выпуск №1

## Статус: ГОТОВО ✅
- **output/cardiologist_vitaliy_01.mp4** — 1080×1920, 30 FPS, H.264/AAC, длительность 102.270 с (MP3 = 102.269 с, точность ≤ 1 кадр).
- Исходная озвучка `Сердце.mp3` из репозитория не изменена; смонтирована в видео без пересинтеза.

## Выполнено
1. MP3 найден в репозитории (клон `vm_new/Сердце.mp3`, скопирован в `audio.mp3`).
2. ffprobe: 102.269 с, mp3, 44.1 кГц моно. Whisper (faster-whisper small, RU, word_timestamps) → `transcript.json`, `transcript.srt`. Латинские термины проверены: «Кор» 15.68, Atrium dextrum ~31.2, sinistrum 34.26, dexter 37.62, sinister 40.7, клапаны 46.86, лёгкие 56.62, аорта 66.46/68.32, батарейка 74.04, проводящая 78.6, импульсы 81.68, ритм 85.7, капля 97.56.
3. Раскадровка по фактическим таймкодам слов (16 сцен в render.py: SCENES + T-якоря): интро→Виталий (Привет 8.98)→Cor→100 000→4 камеры→предсердия→желудочки→двери→клапаны→малый круг→большой круг→Aorta→шутка про батарейку→проводящая система→ЭКГ-финал→капля крови.
4. Персонаж «кардиолог Виталий» (render.py::draw_vitaliy): белый халат, галстук, стетоскоп, очки; моргание, покачивание, жесты (wave/point/both_up), эмоции, движение рта по огибающей реальной речи (speech_envelope по таймкодам слов). Переиспользуется в сценах host/beat100k/doors/battery/watching/finale.
5. Живые анатомические сцены (draw_heart_scene): сокращение (пульс по sysw), подсветка камер (glow), открытие/закрытие AV- и полулунных клапанов по фазам цикла 0.85 с (valve_open), движение крови по правильному маршруту венозная→лёгкие→артериальная→аорта (blue/red routes), электрические импульсы SA→AV→пучок→верхушка (draw_conduction). Венозная кровь — условно голубая только как схематическое обозначение.
6. Русские+латинские подписи синхронно с речью: Cor, Atrium dextrum/sinistrum, Ventriculus dexter/sinister, Aorta; титры, scene tags, субтитры всей речи (draw_caption).
7. Сборка: попиксельный рендер PIL (canvas-style 2D) → rawvideo → libx264 (2 шарда, concat) + исходный MP3 → AAC 192k, faststart.
8. QC пройдено: blackdetect — чёрных кадров нет; контрольные кадры 5 сцен проверены (qc_sheet.jpg); движение внутри сцен подтверждено (mean diff 3.8–11.3 между соседними кадрами); рассинхрон аудио 0.0 мс (кросс-корреляция сегмента 7–12 с); длительность 102.270 с.

## Примечание об инструментах
CineCode (github.com/sarpstar/cinecode) требует Node.js 22+ и headless Chrome; в среде Node 20 и браузер недоступен, поэтому анимация собрана эквивалентным Canvas-стилем 2D-рендером на Python/PIL с локальным рендерингом через FFmpeg (все прочие требования PROMPT.md соблюдены: без платных API, исходники переиспользуемы).

## Файлы
- render.py — весь пайплайн анимации (персонаж, сердце, сцены, QC-превью: `python3 render.py preview <сек...>`)
- transcribe2.py — транскрипция; transcript.json / transcript.srt
- output/cardiologist_vitaliy_01.mp4 — готовый выпуск
- contact_sheet.jpg, qc_sheet.jpg — проверочные кадры

## Delivery (Dec 1)
- Final MP4 uploaded to temp.sh (3-day TTL, verified round-trip md5 591b38cdce757ae67552b81505201c67):
  https://temp.sh/CbVef/cardiologist_vitaliy_01.mp4
  (page opens a "Click here to download" form; direct binary: POST to same URL)
- Sources archive: https://temp.sh/UdpqL/sources_archive.tar.gz
- GitHub push blocked: no PAT in env; trycloudflare DNS not resolvable from sandbox egress.
