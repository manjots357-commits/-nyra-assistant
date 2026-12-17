# CYBER SINGH — Brand & Portfolio Context

> Scope: brand identity, portfolio, and creative projects. Cyber/CYBER AI
> engineering detail lives in `CYBER_CONTEXT.md` — not repeated here.

## Brand identity

- Operator: **Manjot Singh**, working as **MR.WRITER** under the
  **Cyber Singh** brand.
- Based in Amritsar, Punjab. Contact: manjots357@gmail.com.
- Languages: Punjabi (native), Hindi, English — content writing,
  translation/localisation, proofreading in all three.
- Disciplines: AI content creation, graphic design (Canva Pro, logo
  design), web development, prompt engineering, trading analysis
  (crypto/forex, technical analysis, risk management).
- Handles: Instagram `@cyber_singh.official`, TradingView `manjots357`,
  GitHub `manjots357-commits`. Also sells on PromptBase and Fiverr.

## Cyber Singh character (AI cinematic series)

- AI-generated cinematic superhero series in Punjabi.
- **Locked canonical hero reference** (2026-09-14, supersedes all
  earlier): navy-blue turban with silver Khanda pin, thick black beard
  (mandatory in every prompt from Episode 6 onward), translucent glowing
  blue visor-glasses with eyes visible, dark segmented armour with glowing
  blue circuit seams, round white-blue chest Arc-Core.
  `E:\CYBER SINGH\CYBER SINGH\CYBER SINGH MASTER ASSETS\LOCKED REFERENCE\Cyber_Singh_LOCKED_Reference.png`
- **Locked villain reference (SHADOW)** (2026-09-14): black spiked
  full-body armour, enclosed spiked helmet, glowing crimson crossed-hammer
  chest emblem, glowing red energy sword, torn cloak, rain-soaked ruined
  gothic city.
  `E:\CYBER SINGH\CYBER SINGH\CYBER SINGH MASTER ASSETS\LOCKED REFERENCE\Villain_SHADOW_LOCKED_Reference.png`
- **Locked rules:** both references must be used as image-to-image
  references in every generation — never regenerated from text alone
  (text-to-video is always avoided due to character drift). No Sikh or
  religious symbol is ever damaged in any scene; Cyber Singh's Khanda pin
  and turban are always shown respectfully. Villain identity is never
  revealed in Episode 4; the villain helmet is always enclosed.
- Production pipeline: ChatGPT project "Cyber Singh Engine" for Character
  Identity Prompts → Google Flow (Nano Banana Pro for 9:16 keyframes,
  Veo 3.1 Fast for image-to-video) → ElevenLabs for Punjabi dialogue →
  Lexis Audio Editor → CapCut / Filmora / DaVinci Resolve for the edit.

## Portfolio website

- Standalone, self-contained HTML build (single file, embedded assets),
  tested locally by opening it in Chrome.
- A parallel build exists on Replit: Next.js 14 / React / TypeScript /
  Tailwind / Framer Motion, deployed at
  `untrue-needy-outsourcing--manjot8503.replit.app`.
- Another deployment referenced: `cyber-singh-2.vercel.app` (Microsoft
  Clarity project `y0sum97e2x` attempted, blocked by no linked Git repo).

### Design direction

- Cinematic colour system: graphite / midnight-navy / champagne-gold /
  subtle cyan.
- Hero: large circular walking-video loop (full 10-second clip, crop
  padded with solid background above the head so the head is never cut),
  no rectangular frame.
- Intro: full-screen flash title reveal — "CYBER SINGH" in large type
  with a gold/cyan glow wipe, ~1.7 s, skipped under
  `prefers-reduced-motion`.
- Site-wide animated canvas particle network (gold/cyan dots with
  connecting lines) plus a decorative flowing wave-line SVG near the
  bottom; canvas disabled under `prefers-reduced-motion`.
- Scroll-reveal walk section uses 5 high-quality still frames that
  crossfade blur-to-sharp — **not** a scrubbed video (the compressed
  video looked low quality).
- Hero copy: heading "CYBER SINGH — I BUILD DIGITAL PRODUCTS.", top label
  "AI • WEB • AUTOMATION • TRADING", badge "AI Tool Expert • Website
  Developer • Automation", proof line "Available for Selected Projects",
  buttons "Explore My Work →" / "Start a Project →".
- Nav: About / Work / Services / Skills / Resources / Contact
  ("Resources" points at the Writing & Publications section, `#writing`).
- Skills section: heading "Skills & tools / I use to build.", stats row
  (6 categories / 40+ tools & skills / 100% practical experience), 6
  bordered cards with icons, tool badges and proficiency bars — bars show
  real skill **counts**, never fabricated percentages.
- Work section: eyebrow "Featured Projects", heading "I've shipped
  recently.", six project cards with visual panels, tag pills, "View
  Project →" buttons and side keyword lists, plus an "And More
  Projects…" CTA card.

### Locked content decisions

- Only real, previously-stated tools appear in badges: Canva, ChatGPT,
  Claude, TradingView, Pine Script, React, Next.js, Vercel.
- No "Forex" wording in the Hero or Skills sections (it remains in the
  pre-existing About section, untouched).
- The "Cyber Singh AI Brand" project card uses the original "A Legend
  Reimagined With AI" turban banner image — reverted after later artwork
  swaps were rejected.
- The real personal hero footage is `Animate_the_uploaded_image_int.mp4`;
  `WhatsApp_Video_2026-08-23_at_00_09_22.mp4` is a third-party reference
  reel and must not be used as his own footage.

## Verified inside this repository

The `cyber-laptop-agent` codebase itself contains the Cyber Singh
production side:

- `app/command_center/` — 16-stage episode pipeline (story, AI analysis,
  script/scenes, image prompts, image generation + QC, video generation +
  QC, DaVinci, approval, thumbnail, metadata; Sound/Color and Final MP4
  Export still stubs).
- `app/image/references.py` — reads the canonical identity prompt and
  reference images from `E:\CYBER SINGH\CYBER SINGH`, overridable via
  `CYBER_SINGH_REFERENCE_ROOT`. Selection is **filename-based**: a name
  must contain "cyber singh"/"cybersingh" and must not match a
  promotional-asset keyword, so an oddly named reference is skipped.
  Falls back to an embedded transcription rather than blocking.
- `app/core/episodes.py` — 19-state episode workflow persisted in SQLite,
  with per-episode workspaces under `data/episodes/`.
- `app/metadata/tools.py` — the one generation stage that genuinely works
  today: deterministic title/description/caption/hashtag composition from
  real story data, no AI provider needed.
- Voice commands exist for the pipeline (e.g. "prepare Cyber Singh
  episode `<N>`", "episode `<N>` di image banao", "episode `<N>` nu
  publish karo" — the last one CONFIRM_REQUIRED).

## Related projects

- **Cyber AI / Cyber** — voice-controlled Windows assistant; also appears
  on the portfolio as "Cyber AI Command Center". See `CYBER_CONTEXT.md`.
  Its Command Center reads the Cyber Singh reference library at
  `E:\CYBER SINGH\CYBER SINGH` (overridable via
  `CYBER_SINGH_REFERENCE_ROOT`).
- **Freelance web dev** — cold outreach to local businesses found on
  Google Maps, demo sites deployed via Replit and Vercel. Builds to date:
  Heaven Beauty Salon, SRAN Medical Store (Tarn Taran), SKS GYM
  (Ludhiana, Next.js/TS/Tailwind with member dashboard + admin panel,
  deployed from `manjots357-commits/SKS`), Shehnaz Hair & Beauty Salon
  (Jandiala Guru, React Three Fiber + GSAP ScrollTrigger).
- **Param World** — YouTube channel, Punjabi-language content on AI tool
  benefits.
- **BTCUSDT trading** — Binance futures analysis, TradingView / Pine
  Script work (also sold as Fiverr gigs).

## Tech stack (creative + web)

- Web: Next.js 14, React, TypeScript, Tailwind CSS, Framer Motion,
  React Three Fiber, GSAP; also single-file self-contained HTML/CSS/JS.
- Hosting: Vercel, Replit.
- Design: Canva Pro.
- AI/media: Google Flow (Nano Banana Pro, Veo 3.1 Fast), ElevenLabs,
  ChatGPT, Claude, CapCut, Filmora, DaVinci Resolve, Lexis Audio Editor.
- Trading: TradingView, Pine Script.

## URLs actually on record

- `https://untrue-needy-outsourcing--manjot8503.replit.app`
- `https://cyber-singh-2.vercel.app`
- Instagram: `@cyber_singh.official`
- TradingView: `manjots357`
- GitHub: `manjots357-commits`

## NEEDS CONFIRMATION

1. **Canonical portfolio URL.** Two deployments are on record
   (`untrue-needy-outsourcing--manjot8503.replit.app` and
   `cyber-singh-2.vercel.app`) plus a standalone local HTML build.
   Confirm which one is live.
2. **Portfolio source location.** A `cyber-singh-portfolio` folder exists
   in the user's home directory but has not been inspected and is not
   connected to this session.
3. **Episode count.** Episodes 3–6 are on record; Episode 6 was generated
   and then deleted for being off-model. Current latest published episode
   is unconfirmed.
4. None of the brand/portfolio information above comes from files inside
   this repository — it comes from prior project context, not from the
   `cyber-laptop-agent` source tree.
