# Daily News English — runbook (GitHub Pages site)

Every day (weekends and holidays included) builds TWO listening lessons from two fresh news stories and publishes them to
https://mobileil32-arch.github.io/daily-news-english/ (repo `mobileil32-arch/daily-news-english`, Pages serves `main` /root).
History accumulates month by month; videos are kept on the site up to ~900 MB (newest first), scripts forever.

## Repo layout
- `index.html` — the page (copy of `pipeline/index_template.html`; loads `archive/*.json`)
- `og.png`, `.nojekyll`, `README.md`
- `archive/index.json` — months + latest date; `archive/YYYY-MM.json` — every day of that month, both stories
- `videos/YYYY-MM-DD-a.mp4`, `videos/YYYY-MM-DD-b.mp4` — 720p lesson videos (~6–7 MB each)
- `pipeline/make_episode.py`, `pipeline/publish_site.py`, `pipeline/index_template.html`, `pipeline/RUNBOOK.md`

## Daily steps
1. Attach the repo with push access: claude-code-remote `add_repo` {owner: mobileil32-arch, repo: daily-news-english, access: push}.
2. Light clone (never download the videos):
   `git clone --depth 1 --filter=blob:none --sparse https://github.com/mobileil32-arch/daily-news-english /home/claude/site`
   `git -C /home/claude/site sparse-checkout set archive pipeline`
   `git -C /home/claude/site config user.name "Daily News English bot"; git -C /home/claude/site config user.email "mobileil32-arch@users.noreply.github.com"`
   Work folder: `/home/claude/dne` (copy `pipeline/` there).
3. `pip install --break-system-packages -q kokoro-onnx soundfile`
4. Assets:
   - voice model into `/home/claude/dne/models/` (curl -L):
     https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/kokoro-v1.0.fp16.onnx
     https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/voices-v1.0.bin
   - illustrations (Microsoft Fluent Emoji, MIT): `cd /home/claude/dne && npm pack @iconify-json/fluent-emoji-flat@1.2.6 && tar xzf iconify-json-fluent-emoji-flat-1.2.6.tgz` → `package/icons.json`.
     Icon names are kebab-case emoji names, e.g. money-bag, dollar-banknote, chart-increasing, chart-decreasing, classical-building, office-building, house, factory, shopping-cart, receipt, spiral-calendar, hourglass-done, rocket, satellite, collision, handshake, raising-hands, thumbs-up, warning, package, man-technologist, woman-office-worker, man-construction-worker, globe-showing-americas, airplane, automobile, fuel-pump, oil-drum, high-voltage, light-bulb, robot, laptop, mobile-phone, hospital, school, trophy, tornado, snowflake, fire, sun-behind-small-cloud, cloud-with-rain, vs-button.
     Check a name: `python3 -c "import json;d=json.load(open('package/icons.json'))['icons'];print([k for k in d if 'WORD' in k])"`.
5. Pick TWO stories from the last ~24–48 hours, from different areas (e.g. one economy/business, one tech/science/world/culture/sports). Avoid gore, crime detail and partisan fights; never repeat a story already in `/home/claude/site/archive/<month>.json`. Confirm key facts in at least two sources.
6. Write `/home/claude/dne/day.json` (schema below); the script in your own anchor-style words, never copied sentences. Date and weekday in Korea time (TZ=Asia/Seoul).
7. Build:
   `cd /home/claude/dne && python3 pipeline/make_episode.py day.json --out out --models models --icons package/icons.json --archive-dir /home/claude/site/archive`
   Optional: add `--preview` first to render sample frames into out/preview and look at them.
   Check both videos exist and each lasts 6–14 minutes (ffprobe).
8. Publish: `python3 pipeline/publish_site.py --out out --repo /home/claude/site`
   It copies the page, archive and new videos into the clone, removes the oldest videos past 900 MB, commits and pushes to main.
   If the push is rejected because main moved, run `git -C /home/claude/site pull --rebase --depth=5 origin main` and push again with `git -C /home/claude/site -c push.negotiate=true push origin HEAD:main`.
9. The site updates within a few minutes of the push (GitHub Pages).

## day.json schema
```json
{
  "date": "YYYY-MM-DD (Korea date)", "weekday_ko": "월|화|수|목|금|토|일",
  "stories": [
    {
      "id": "a", "topic_ko": "경제", "voice": "af_heart", "speed": 1.0,
      "headline_en": "Short headline, max ~60 chars", "headline_ko": "한국어 헤드라인",
      "sentences": [
        {"en": "Subtitle text (numbers as digits).",
         "say": "Optional: the same sentence with numbers/symbols written out for the voice.",
         "ko": "자연스러운 한국어 해석",
         "hl": ["phrase as it appears in en"],
         "visual": {"icons": ["icon-name", "icon-name"], "big": "$140B", "label": "Short caption"}}
      ],
      "expressions": [
        {"phrase": "pour money into", "match": "poured money into (only if the sentence uses another form)",
         "meaning": "한국어 뜻", "note": "짧은 용법 메모",
         "examples": [{"en": "Everyday example.", "ko": "해석", "hl": ["only if the phrase appears inflected"]}, {...}, {...}]}
      ],
      "sources": [{"title": "Outlet headline (Outlet, date)", "url": "https://..."}]
    },
    { "id": "b", ... }
  ]
}
```
`visual` options: `icons` (1–3 names), and optionally `big` (a short figure such as "16 states", "$7.25", "2009") or `from` + `to` (e.g. "$13.73" → "$15.00"), and `label` (≤ 30 chars, English).

## Writing rules
- Each story: 9–11 sentences, 140–170 words (about one minute). Each sentence 8–24 words. Broadcast style: lead, key facts and numbers, context, both sides if there is disagreement.
- Every sentence with a number or symbol ($, %, decimals, years, dates) gets `say` with the numbers in words.
- `hl`: 0–2 useful phrases per sentence, exactly as in `en`.
- `expressions`: 5–6 per story, each found in a sentence (use `match` for inflected forms). 3 everyday examples each, with natural Korean.
- `visual`: one per sentence; icons that show the sentence's subject; the sentence's key number in `big`.
- Voices that sound good: af_heart, af_bella (use a different one for each story).
