# Daily News English — runbook (GitHub Pages site)

Every day (weekends and holidays included) builds TWO listening lessons from two fresh news stories and publishes them to
https://mobileil32-arch.github.io/daily-news-english/ (repo `mobileil32-arch/daily-news-english`, Pages serves `main` /root).
History accumulates month by month; videos are kept on the site up to ~900 MB (newest first), scripts forever.

## Repo layout
- `index.html` — the page (copy of `pipeline/index_template.html`; loads `archive/*.json`)
- `og.png`, `.nojekyll`, `README.md`
- `archive/index.json` — months + latest date; `archive/YYYY-MM.json` — every day of that month, both stories
- `videos/YYYY-MM-DD-a.mp4`, `videos/YYYY-MM-DD-b.mp4` — 720p lesson videos (~6–8 MB each)
- `videos/YYYY-MM-DD-a.m4a`, `videos/YYYY-MM-DD-b.m4a` — the same lessons as audio only (~3–4 MB each), made automatically by make_episode.py; the page's "소리만 듣기" mode plays them so phones keep playing with the screen off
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
5. Pick TWO U.S.-focused stories (A standard, B advanced — see "Two levels" below) from the last ~24–48 hours, from different areas (e.g. one economy/business, one tech/science/world/culture/sports). Avoid gore, crime detail and partisan fights; never repeat a story already in `/home/claude/site/archive/<month>.json`. Confirm key facts in at least two sources.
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

## Two levels (the user asked for this on 2026-12-13)
- **Story A = standard.** Voice `af_heart` or `af_bella`, speed 1.0. 9–11 sentences, 140–170 words, each sentence 8–24 words.
- **Story B = advanced (고급).** `topic_ko` ends with ` · 고급` (e.g. "경제 · 고급"). Voice `bm_george` (British male; the pipeline switches to British pronunciation for any `bm_`/`bf_` voice), speed 1.15. 9–11 sentences, 170–200 words, each sentence 12–30 words. Write it the way a top-tier broadcast (Reuters, AP, BBC, NPR) actually sounds: dense, idiomatic, real newsroom language — e.g. throw cold water on, bear the brunt of, stave off, rein in, weigh on, on the back of, come under fire, a far cry from, double down on, err on the side of caution, take a toll on. Choose a story that naturally carries this kind of language (markets, business strategy, science policy, culture analysis), still avoiding gore and partisan fights.
- **News is U.S.-focused (user's request, 2026-12-13).** Story B is always a U.S. story (U.S. companies, economy, science, culture, sports); story A is U.S. news too unless nothing fresh fits. Only the voice is British.
- **Spelling and British usage.** Use American spelling in both stories (U.S. news). If a British-only word or expression is used (e.g. fortnight, row = dispute, queue, in the offing, whinge, a damp squib), and it is one of the story's `expressions`, start its `note` with `[영국식]` and give the usual American equivalent (e.g. "[영국식] 미국에서는 two weeks"). Do not use British-only wording in a sentence unless it is taught that way.

## Writing rules
- Broadcast style: lead, key facts and numbers, context, both sides if there is disagreement. Length and sentence limits per level above.
- Every sentence with a number or symbol ($, %, decimals, years, dates) gets `say` with the numbers in words.
- `hl`: 0–2 useful phrases per sentence, exactly as in `en`.
- `expressions`: 5–6 per story, each found in a sentence (use `match` for inflected forms). 3 everyday examples each, with natural Korean. **Never pick textbook basics** a Korean high-school graduate already knows (depend on, lead to, look for, be able to, a lot of, according to, because of, such as, increase/decrease). Pick living news collocations, idioms and phrasal verbs. In story B every expression must be C1-level or above, and `note` explains the nuance or register (e.g. "기사체·다소 격식", "구어적·비유적").
- `visual`: one per sentence; icons that show the sentence's subject; the sentence's key number in `big`.
