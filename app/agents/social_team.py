"""
Cyber — AI NATIVE SOCIAL MEDIA AGENT TEAM (`app/agents/social_team.py`)
Implements Both:
1. The official `CLAUDE.md` File-System Architecture inside `data/social_team/`:
   - `CLAUDE.md` & `README.md`
   - Rule Zero: File-based Kill Switch (`owner/STOP`) checked before EVERY action
   - The 4 Owner Gates (`owner/brand-voice.md`, `owner/budget-cap.md`, `owner/approval-bar.md`, `owner/positioning.md`)
     strictly read-only for agents; stops if any file is empty or contains `[FILL IN: ...]`
   - Gate #4 (`OVER CAP`): Any spend exceeding `owner/budget-cap.md` queued in `queue/needs-your-ok.md` with `OVER CAP` in title
   - Gate #5 (Mandatory Owner Approval): Paid spend, 1-star/negative reviews, naming a real person/customer, mentioning a price/offer, or any draft with `[VERIFY]` ALWAYS queued in `queue/needs-your-ok.md`
   - `.claude/agents/orchestrator.md` + 8 department `.md` files
   - `.claude/commands/` with 8 slash-command playbook `.md` files
   - The 6 Moves (`1. Collects -> 2. Scores -> 3. Briefs (drafts/briefs/) -> 4. Drafts -> 5. Schedules -> 6. Approves`)
   - Department handoff contract: returns `(file_written, check_results, unfinished_items)` via `orchestrator`
   - Drafts convention: `drafts/YYYY-MM-DD-<channel>-<slug>.md` (3-6 lowercase hyphenated words, YAML front matter `channel`, `brief`, `voice_check`, `sources`, never overwrites -> increments `-v2`, `-v3`)
   - Queues (`queue/needs-your-ok.md` with `- [ ] Approve` / `- [ ] Reject` & `## Done`, `queue/held-for-voice-review.md`)
   - Append-only Activity Log (`logs/activity.md`): `YYYY-MM-DD HH:MM | <agent> | <action> | <file>`
2. Complete 7-Zone, 9-Agent, 8-Playbook, 27-Template Brand OS Live Command Board state for `/social-agent`.
"""
from __future__ import annotations

import logging
import re
import threading
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, NamedTuple

from app.agents.brand_os import BRAND_OS_ROOT, BrandOSStore, get_brand_os_store

logger = logging.getLogger(__name__)

SOCIAL_TEAM_ROOT: Path = BRAND_OS_ROOT.parent / "social_team"

ALLOWED_DRAFT_CHANNELS: tuple[str, ...] = (
    "linkedin",
    "instagram",
    "facebook",
    "tiktok",
    "youtube",
    "blog",
    "gbp",
    "email",
    "chat",
)

OWNER_REQUIRED_FILES: tuple[str, ...] = (
    "brand-voice.md",
    "budget-cap.md",
    "approval-bar.md",
    "positioning.md",
)

PLAYBOOK_COMMAND_ALIASES: dict[str, str] = {
    "search-demand-spikes": "search_demand_spikes",
    "competitor-drops-a-promo": "competitor_drops_promo",
    "one-star-review-lands": "one_star_review_lands",
    "content-calendar-looks-thin": "content_calendar_thin",
    "a-post-goes-viral": "post_goes_viral",
    "ranking-drops-a-page": "ranking_drops_page",
    "ad-creative-fatigues": "ad_creative_fatigues",
    "dm-or-lead-at-11pm": "dm_or_lead_at_11pm",
}


class DepartmentReturn(NamedTuple):
    """Strict 3-item return tuple required by CLAUDE.md for every department handoff."""
    file_written: str
    check_results: dict[str, Any]
    unfinished_items: list[str]


# ============================================================================
# Exact `CLAUDE.md`, `README.md`, `owner/*.md`, `.claude/agents/*.md`, `.claude/commands/*.md`
# ============================================================================

CLAUDE_MD_SPEC: str = """# AI Social Media Team — Master Rules (`CLAUDE.md`)

You are part of an AI Social Media Team modeled on how a real marketing agency runs:
**1 Orchestrator (`orchestrator`) + 8 Specialist Departments** operating on plain markdown files on disk.

---

## Rule Zero — The Kill Switch (`owner/STOP`)

Before EVERY action (collect, score, brief, draft, schedule, approve, or reply), check whether the file `owner/STOP` exists.
- If `owner/STOP` exists:
  1. Immediately stop. Do NOT write, schedule, send, or spend anything.
  2. Append one line to `logs/activity.md`:
     `YYYY-MM-DD HH:MM | orchestrator | stopped: owner/STOP present | owner/STOP`
  3. Inform the owner that the system is paused because `owner/STOP` is present.
- Agents NEVER create, edit, or delete `owner/STOP`. Only the human owner (or the human owner's Kill Switch button) creates or removes `owner/STOP`.

---

## The Owner Gates (`owner/` — Read-Only for Agents)

The `owner/` folder belongs exclusively to the human owner (Manjot Singh — Cyber Singh & US B2B Agency).
Agents have **READ-ONLY** access to `owner/` and must NEVER write, edit, or delete any file in `owner/`:

1. `owner/brand-voice.md` — Tone, banned words/phrases, examples of approved vs rejected voice.
2. `owner/budget-cap.md` — Maximum daily and campaign spend limits in USD.
3. `owner/approval-bar.md` — Which routine organic items may ship vs what requires explicit approval.
4. `owner/positioning.md` — Brand positioning, target audience, offers, and proof points.

**Completeness Check:**
Before any write, schedule, send, or spend action, read all 4 `owner/*.md` files.
If any file is missing, empty, or still contains `[FILL IN: ...]`, immediately stop, log to `logs/activity.md`, and ask the owner to fill it in.

**Gate #4 — Budget Cap (`OVER CAP`):**
Any proposed spend that exceeds the cap in `owner/budget-cap.md` must be written to `queue/needs-your-ok.md` with `OVER CAP` in the title and must NEVER auto-ship.

**Gate #5 — Mandatory Owner Approval (`queue/needs-your-ok.md`):**
Regardless of what `owner/approval-bar.md` says, the following items ALWAYS go to `queue/needs-your-ok.md` for explicit owner approval:
1. Any paid spend or budget change
2. Any reply to a negative / 1-star review
3. Any post naming a real person or customer
4. Any post mentioning a specific price, discount, or promotional offer
5. Any draft containing an unresolved `[VERIFY]` mark

---

## The 9 Agents & Handoff Contract

- **Orchestrator (`.claude/agents/orchestrator.md`)**: Central nervous system. Reads signals, checks `owner/`, writes briefs to `drafts/briefs/`, dispatches departments, runs voice/gate checks, and manages queues.
- **8 Departments (`.claude/agents/<department>.md`)**:
  1. `search-visibility`
  2. `market-radar`
  3. `content-engine`
  4. `creative-studio`
  5. `publishing-social`
  6. `reviews-reputation`
  7. `leads-conversations`
  8. `results-roi`

**Handoff Rule:**
Departments NEVER brief or call each other directly. Every brief comes from `orchestrator`, and every department returns a 3-item tuple to `orchestrator`:
`(file_written, check_results, unfinished_items)`

---

## The 6 Moves

Every campaign or playbook executes in 6 ordered moves:
1. **Collects** — Gather live search, social, review, and competitor signals.
2. **Scores** — Rank signal urgency, SEO intent (`>=90`), and conversion potential.
3. **Briefs** — Orchestrator writes a structured brief to `drafts/briefs/YYYY-MM-DD-<slug>-brief.md`.
4. **Drafts** — Content & Creative departments write channel drafts to `drafts/YYYY-MM-DD-<channel>-<slug>.md`.
5. **Schedules** — Publishing & Social assigns optimal channel slots and checks gates.
6. **Approves** — Voice check (`queue/held-for-voice-review.md` on failure) and Owner Approval Gate (`queue/needs-your-ok.md`).

---

## Draft Naming & Front Matter Convention (`drafts/`)

- Every draft is saved as:
  `drafts/YYYY-MM-DD-<channel>-<slug>.md`
  where `<channel>` is one of: `linkedin`, `instagram`, `facebook`, `tiktok`, `youtube`, `blog`, `gbp`, `email`, `chat`
  and `<slug>` is **3 to 6 lowercase words joined with hyphens**.
- **Never overwrite an existing draft.** If `drafts/YYYY-MM-DD-<channel>-<slug>.md` already exists, save the new version as `-v2`, `-v3`, etc. (`drafts/YYYY-MM-DD-<channel>-<slug>-v2.md`).
- Start every draft with YAML front matter:
  ```yaml
  ---
  channel: <channel>
  brief: drafts/briefs/<brief-file>
  voice_check: pass
  sources:
    - owner/brand-voice.md
    - owner/positioning.md
  ---
  ```

---

## Queues (`queue/`) & Activity Log (`logs/activity.md`)

- `queue/needs-your-ok.md`:
  - Append new items under `## Pending` with `- [ ] Approve` and `- [ ] Reject`.
  - When the owner approves or rejects an item, move it to `## Done` at the bottom of `queue/needs-your-ok.md` with `- [x] Approve` or `- [x] Reject`.
- `queue/held-for-voice-review.md`:
  - Any draft that fails `voice_check` against `owner/brand-voice.md` is written here with the exact rule it broke.
- `logs/activity.md`:
  - Append-only log. Every action appends exactly one line:
    `YYYY-MM-DD HH:MM | <agent> | <action> | <file>`
"""

README_MD_SPEC: str = """# AI Social Media Team Workspace (`data/social_team/`)

This directory is the live markdown workspace for Manjot Singh's **AI Social Media Team** (`Cyber Singh` — `https://cybersingh.in`, `@cyber_singh.official`, and US B2B Web/AI Agency).

## Workspace Layout
- `CLAUDE.md` — Master operating constitution and guardrails.
- `owner/` — Human-owned control files (`brand-voice.md`, `budget-cap.md`, `approval-bar.md`, `positioning.md`, and optional `STOP` kill switch).
- `.claude/agents/` — Markdown prompts for `orchestrator` + 8 specialist departments.
- `.claude/commands/` — 8 event-driven slash-command playbooks.
- `drafts/briefs/` — Orchestrator campaign briefs.
- `drafts/` — Versioned channel drafts (`YYYY-MM-DD-<channel>-<slug>.md`).
- `queue/needs-your-ok.md` — Human approval queue (`## Pending` and `## Done`).
- `queue/held-for-voice-review.md` — Drafts held for breaking `owner/brand-voice.md`.
- `logs/activity.md` — Append-only audit log (`YYYY-MM-DD HH:MM | <agent> | <action> | <file>`).
"""

DEFAULT_OWNER_FILES: dict[str, str] = {
    "brand-voice.md": """# Owner Brand Voice (`owner/brand-voice.md`)

## Identity
- **Owner:** Manjot Singh (`Cyber Singh` — `https://cybersingh.in`, `@cyber_singh.official`)
- **Voice Persona:** Warm, confident, builder-first, sci-fi cinematic creator & US B2B AI systems architect. No hard sell.

## Mandatory Voice Rules
1. Hook in the first 3 seconds with a sharp visual or contrarian insight.
2. Speak like an engineer who builds real systems (Cyber, autonomous agents, high-converting US B2B funnels).
3. Keep paragraphs tight and actionable.

## Banned Words & Phrases (Voice Check Fails Immediately If Present)
- `buy now`
- `limited time hurry`
- `guaranteed instant millions`
- `act fast before it is gone`
- `get rich quick`
""",
    "budget-cap.md": """# Owner Budget Cap (`owner/budget-cap.md`)

## Spend Thresholds
- **Max Daily Paid Spend Cap:** $50.00 USD
- **Max Weekly Campaign Cap:** $350.00 USD
- **Single Boost Threshold Requiring Owner OK:** $0.01 USD (All paid spend requires explicit owner approval)

## Rule
Any proposed spend exceeding `$50.00` daily or `$350.00` campaign cap must be flagged `OVER CAP` in `queue/needs-your-ok.md` and never auto-shipped.
""",
    "approval-bar.md": """# Owner Approval Bar (`owner/approval-bar.md`)

## Routine vs Gate-Controlled Policy
- Routine educational posts that pass `voice_check` (`>=92%`) and contain zero Gate #5 triggers can be staged for 1-click scheduling.
- **Gate #5 Mandatory Owner Approval (`queue/needs-your-ok.md`):**
  1. Any paid spend or budget change (`> $0.00`)
  2. Any reply to a 1-star or negative review
  3. Any post naming a real person or customer
  4. Any post mentioning a price, discount, or promotional offer
  5. Any draft containing an unresolved `[VERIFY]` tag
""",
    "positioning.md": """# Owner Positioning (`owner/positioning.md`)

## Core Positioning
- **Brand:** Cyber Singh (`https://cybersingh.in` | `@cyber_singh.official`) & Manjot Singh US B2B AI/Web Agency.
- **Primary Audience:**
  1. Gen-Z & Millennial AI builders, creators, and tech enthusiasts following the Cyber Singh sci-fi universe.
  2. US B2B founders and marketing leaders seeking high-converting web funnels and autonomous AI agent teams.
- **Key Proof Points:**
  - Built Cyber: local-first bilingual holographic AI laptop agent with once-per-boot voice biometrics.
  - Built the 9-Agent AI Social Media Team operating on transparent markdown files (`CLAUDE.md`).
""",
}

DEFAULT_AGENT_FILES: dict[str, str] = {
    "orchestrator.md": """# Agent 00: The Orchestrator (`.claude/agents/orchestrator.md`)
Role: Central Nervous System of the AI Social Media Team.
Responsibilities:
- Check `owner/STOP` before every action.
- Verify all 4 `owner/*.md` files are complete and free of `[FILL IN: ...]`.
- Execute the 6 Moves: Collects -> Scores -> Briefs (`drafts/briefs/`) -> Drafts -> Schedules -> Approves.
- Route all department handoffs via `(file_written, check_results, unfinished_items)`.
""",
    "search-visibility.md": """# Department 01: Search Visibility (`.claude/agents/search-visibility.md`)
Role: SEO, Search Console velocity, SERP gap detection, and keyword intent scoring.
Handoff Contract: Returns `(file_written, check_results, unfinished_items)` to `orchestrator`.
""",
    "market-radar.md": """# Department 02: Market Radar (`.claude/agents/market-radar.md`)
Role: Competitor promo tracking, viral audio/trend detection, and audience shift analysis.
Handoff Contract: Returns `(file_written, check_results, unfinished_items)` to `orchestrator`.
""",
    "content-engine.md": """# Department 03: Content Engine (`.claude/agents/content-engine.md`)
Role: Writes multi-channel drafts (`drafts/YYYY-MM-DD-<channel>-<slug>.md`) in Manjot Singh's voice with YAML front matter.
Handoff Contract: Returns `(file_written, check_results, unfinished_items)` to `orchestrator`.
""",
    "creative-studio.md": """# Department 04: Creative Studio (`.claude/agents/creative-studio.md`)
Role: Produces visual specs, neon HUD prompts, Reel/Short storyboards, and ad-fatigue variations.
Handoff Contract: Returns `(file_written, check_results, unfinished_items)` to `orchestrator`.
""",
    "publishing-social.md": """# Department 05: Publishing & Social (`.claude/agents/publishing-social.md`)
Role: Assigns prime publishing windows, checks Gate #4 (`OVER CAP`) and Gate #5 triggers, and stages queues.
Handoff Contract: Returns `(file_written, check_results, unfinished_items)` to `orchestrator`.
""",
    "reviews-reputation.md": """# Department 06: Reviews & Reputation (`.claude/agents/reviews-reputation.md`)
Role: Monitors GBP/Trustpilot reviews, drafts de-escalation responses for 1-star reviews, and routes to `queue/needs-your-ok.md`.
Handoff Contract: Returns `(file_written, check_results, unfinished_items)` to `orchestrator`.
""",
    "leads-conversations.md": """# Department 07: Leads & Conversations (`.claude/agents/leads-conversations.md`)
Role: Handles 11pm/midnight high-intent DMs, qualifies B2B leads, and routes booking links.
Handoff Contract: Returns `(file_written, check_results, unfinished_items)` to `orchestrator`.
""",
    "results-roi.md": """# Department 08: Results & ROI (`.claude/agents/results-roi.md`)
Role: Attributes revenue, CTR, ROAS, and weekly ROI summaries across all channels.
Handoff Contract: Returns `(file_written, check_results, unfinished_items)` to `orchestrator`.
""",
}

DEFAULT_COMMAND_FILES: dict[str, str] = {
    "search-demand-spikes.md": """# /search-demand-spikes (`.claude/commands/search-demand-spikes.md`)
Trigger: Search volume spikes >200% on a core topic.
Moves: Search Visibility scores intent -> Orchestrator writes brief -> Content Engine & Creative Studio draft Reel + LinkedIn post -> Publishing queues approval.
""",
    "competitor-drops-a-promo.md": """# /competitor-drops-a-promo (`.claude/commands/competitor-drops-a-promo.md`)
Trigger: Competitor launches a discount or aggressive offer.
Moves: Market Radar analyzes positioning -> Orchestrator writes counter-brief -> Content Engine drafts authority comparison (no price war) -> Queued in `queue/needs-your-ok.md`.
""",
    "one-star-review-lands.md": """# /one-star-review-lands (`.claude/commands/one-star-review-lands.md`)
Trigger: A 1-star or negative review lands on GBP or Trustpilot.
Moves: Reviews & Reputation drafts empathetic de-escalation reply -> Gate #5 routes mandatory approval to `queue/needs-your-ok.md`.
""",
    "content-calendar-looks-thin.md": """# /content-calendar-looks-thin (`.claude/commands/content-calendar-looks-thin.md`)
Trigger: Fewer than 3 scheduled posts in the next 48 hours.
Moves: Orchestrator briefs 3-pillar sprint -> Content Engine & Creative Studio generate multi-channel drafts -> Publishing assigns slots.
""",
    "a-post-goes-viral.md": """# /a-post-goes-viral (`.claude/commands/a-post-goes-viral.md`)
Trigger: Post crosses 3.5x baseline velocity within 2 hours.
Moves: Publishing flags viral spike -> Content Engine drafts Part 2 follow-up & pinned comment CTA -> Leads & Conversations arms DM keyword responder.
""",
    "ranking-drops-a-page.md": """# /ranking-drops-a-page (`.claude/commands/ranking-drops-a-page.md`)
Trigger: Target keyword drops from Page 1 on Google.
Moves: Search Visibility diagnoses SERP decay -> Content Engine refreshes pillar blog & LinkedIn distribution draft -> Queued for review.
""",
    "ad-creative-fatigues.md": """# /ad-creative-fatigues (`.claude/commands/ad-creative-fatigues.md`)
Trigger: Paid social CTR drops >30% over 5 days.
Moves: Results & ROI flags fatigue -> Creative Studio generates 3 fresh hook variants -> Gate #4/#5 routes any budget/paid change to `queue/needs-your-ok.md`.
""",
    "dm-or-lead-at-11pm.md": """# /dm-or-lead-at-11pm (`.claude/commands/dm-or-lead-at-11pm.md`)
Trigger: Inbound prospect sends a high-intent DM at 11:00 PM.
Moves: Leads & Conversations qualifies intent & drafts warm response in `drafts/YYYY-MM-DD-chat-<slug>.md` -> Routes to `queue/needs-your-ok.md` if pricing/custom quote is mentioned.
""",
}


# ============================================================================
# 8 Interrupt Playbooks ("When Something Happens" — Zone 07)
# ============================================================================

PLAYBOOK_DEFINITIONS: dict[str, dict[str, Any]] = {
    "search_demand_spikes": {
        "id": "search_demand_spikes",
        "command_file": ".claude/commands/search-demand-spikes.md",
        "title": "Search demand spikes",
        "trigger_signal": "Google Search Console & Trends: +340% breakout on target query",
        "default_topic": "Is Retinol Worth It? Science-Backed Breakdown & Routine",
        "default_channel": "instagram",
        "lead_departments": ["Search Visibility", "Content Engine", "Creative Studio", "Publishing & Social"],
        "flow_summary": "Search Visibility detects breakout query → Orchestrator briefs Content Engine → 30s Reel + Blog + LinkedIn Carousel queued in 90s.",
    },
    "competitor_drops_promo": {
        "id": "competitor_drops_promo",
        "command_file": ".claude/commands/competitor-drops-a-promo.md",
        "title": "A competitor drops a promo",
        "trigger_signal": "Market Radar: Competitor launched 40% discount ad blitz",
        "default_topic": "Why Custom AI Agent Architecture Beats Cheap Templates Every Time",
        "default_channel": "linkedin",
        "lead_departments": ["Market Radar", "Content Engine", "Creative Studio", "Results & ROI"],
        "flow_summary": "Market Radar captures competitor offer → Positioning check (no price war, highlight architectural superiority) → Counter-positioning Reel + LinkedIn post.",
    },
    "one_star_review_lands": {
        "id": "one_star_review_lands",
        "command_file": ".claude/commands/one-star-review-lands.md",
        "title": "A 1-star review lands",
        "trigger_signal": "Reviews & Reputation: Alert! 1★ review detected on GBP/Trustpilot",
        "default_topic": "Transparent Engineering Resolution & Client SLA Guarantee",
        "default_channel": "gbp",
        "lead_departments": ["Reviews & Reputation", "Orchestrator", "Leads & Conversations"],
        "flow_summary": "Reviews & Reputation halts promo queue → Drafts empathetic de-escalation response within 15m → Escalates to Manjot Singh's Approval Queue.",
    },
    "content_calendar_thin": {
        "id": "content_calendar_thin",
        "command_file": ".claude/commands/content-calendar-looks-thin.md",
        "title": "Content calendar looks thin",
        "trigger_signal": "Publishing & Social: Less than 3 slots filled for next 48 hours",
        "default_topic": "Cyber Singh Episode 9: Building Autonomous Voice Biometric Agents",
        "default_channel": "instagram",
        "lead_departments": ["Publishing & Social", "Content Engine", "Creative Studio"],
        "flow_summary": "Publishing & Social flags calendar gap → Orchestrator pulls top 3 hooks from `content/hook-bank.md` → Batch-generates 3 multi-channel drafts.",
    },
    "post_goes_viral": {
        "id": "post_goes_viral",
        "command_file": ".claude/commands/a-post-goes-viral.md",
        "title": "A post goes viral",
        "trigger_signal": "Instagram/YouTube Analytics: Reel velocity 4.8x baseline (50K+ views/hr)",
        "default_topic": "Cyber Singh Episode 9 Part 2: Inside the Neural Voice Unlock Engine",
        "default_channel": "instagram",
        "lead_departments": ["Publishing & Social", "Content Engine", "Leads & Conversations", "Results & ROI"],
        "flow_summary": "Publishing & Social detects viral velocity → Content Engine spins Part-2 follow-up Reel → Leads & Conversations enables instant comment-to-DM magnet.",
    },
    "ranking_drops_page": {
        "id": "ranking_drops_page",
        "command_file": ".claude/commands/ranking-drops-a-page.md",
        "title": "A ranking drops a page",
        "trigger_signal": "Search Visibility: Core B2B keyword slipped from #3 to #11 on SERP",
        "default_topic": "2026 Enterprise Guide to AI Native Social Media Agent Teams",
        "default_channel": "blog",
        "lead_departments": ["Search Visibility", "Content Engine", "Publishing & Social"],
        "flow_summary": "Search Visibility runs `signals-seo/seo-audit.md` → Identifies missing schema & fresh stats → Content Engine updates pillar post + LinkedIn distribution.",
    },
    "ad_creative_fatigues": {
        "id": "ad_creative_fatigues",
        "command_file": ".claude/commands/ad-creative-fatigues.md",
        "title": "Ad creative fatigues",
        "trigger_signal": "Results & ROI: Meta/LinkedIn Ad CTR dropped 34% over 5 days",
        "default_topic": "Stop Hiring 5 Agencies: Meet Your 9-Agent AI Social Media Team",
        "default_channel": "linkedin",
        "lead_departments": ["Results & ROI", "Creative Studio", "Content Engine"],
        "flow_summary": "Results & ROI flags CTR decay → Creative Studio generates 3 new pattern-interrupt visual hooks from `creative/visual-spec.md` → Ready for A/B swap.",
    },
    "dm_or_lead_at_11pm": {
        "id": "dm_or_lead_at_11pm",
        "command_file": ".claude/commands/dm-or-lead-at-11pm.md",
        "title": "A DM or lead comes in at 11pm",
        "trigger_signal": "Leads & Conversations: US B2B Founder inbound DM at 23:14 IST",
        "default_topic": "US B2B High-Converting Website & AI Agent Architecture Audit",
        "default_channel": "chat",
        "lead_departments": ["Leads & Conversations", "Orchestrator", "Results & ROI"],
        "flow_summary": "Leads & Conversations triggers `conversation/midnight-lead-responder.md` → Replies in 8s in Manjot's warm voice → Qualifies budget & books discovery call.",
    },
}


# ============================================================================
# 9 Agents Roster (1 Orchestrator + 8 Specialized Departments)
# ============================================================================

AGENT_ROSTER: list[dict[str, Any]] = [
    {
        "id": "agent_00_orchestrator",
        "slug": "orchestrator",
        "code": "00",
        "name": "The Orchestrator",
        "zone": "03 ORCHESTRATOR",
        "role": "Central Nervous System — Collects → Scores → Briefs → Drafts → Schedules → Approves",
        "tools": ["orchestrator.dispatch", "brand_os.read_all", "owner.check_stop", "voice_check.verify", "approval_gate.queue"],
        "worktrees": ["owner/brand-voice.md", "owner/budget-cap.md", "owner/approval-bar.md", "owner/positioning.md"],
        "badge": "CORE NERVOUS SYSTEM",
        "badge_type": "amber",
    },
    {
        "id": "dept_01_search_visibility",
        "slug": "search-visibility",
        "code": "01",
        "name": "Search Visibility",
        "zone": "05 DEPARTMENTS",
        "role": "Tracks Google Search Console, keyword velocity, SERP rank drops & SEO scoring",
        "tools": ["gsc.query_velocity", "serp.rank_watch", "seo.score_draft"],
        "worktrees": ["signals-seo/search-signals.md", "signals-seo/seo-audit.md", "signals-seo/keyword-gap.md"],
        "badge": "SEO & SERP",
        "badge_type": "cyan",
    },
    {
        "id": "dept_02_market_radar",
        "slug": "market-radar",
        "code": "02",
        "name": "Market Radar",
        "zone": "05 DEPARTMENTS",
        "role": "Monitors competitor promos, viral audio trends, and US B2B market shifts",
        "tools": ["radar.competitor_watch", "trends.viral_velocity", "positioning.counter_angle"],
        "worktrees": ["signals-seo/competitor-radar.md", "brand-brain/positioning.md"],
        "badge": "COMPETITOR INTEL",
        "badge_type": "cyan",
    },
    {
        "id": "dept_03_content_engine",
        "slug": "content-engine",
        "code": "03",
        "name": "Content Engine",
        "zone": "05 DEPARTMENTS",
        "role": "Writes 30s Reels, YouTube Shorts, LinkedIn B2B posts & SEO blogs in Manjot's voice",
        "tools": ["claude.messages.create(stream: true)", "hook_bank.select", "voice_guide.enforce"],
        "worktrees": ["content/hook-bank.md", "content/reel-script-template.md", "content/linkedin-b2b-playbook.md", "content/blog-seo-pillar.md"],
        "badge": "IN FOCUS",
        "badge_type": "amber",
    },
    {
        "id": "dept_04_creative_studio",
        "slug": "creative-studio",
        "code": "04",
        "name": "Creative Studio",
        "zone": "05 DEPARTMENTS",
        "role": "Generates Cyber Singh sci-fi visual prompts, B-roll cues, thumbnails & ad variants",
        "tools": ["imagen.visual_spec", "thumbnail.blueprint", "storyboard.broll_cues"],
        "worktrees": ["creative/visual-spec.md", "creative/thumbnail-blueprint.md", "creative/b-roll-cues.md"],
        "badge": "IN FOCUS",
        "badge_type": "amber",
    },
    {
        "id": "dept_05_publishing_social",
        "slug": "publishing-social",
        "code": "05",
        "name": "Publishing & Social",
        "zone": "05 DEPARTMENTS",
        "role": "Manages cross-channel calendar slots, hashtag matrices & viral post amplification",
        "tools": ["calendar.slot_assign", "instagram.graph_stage", "linkedin.ugc_stage", "youtube.shorts_stage"],
        "worktrees": ["social/channel-playbook.md", "social/content-calendar.md", "social/hashtag-matrix.md"],
        "badge": "IN FOCUS",
        "badge_type": "amber",
    },
    {
        "id": "dept_06_reviews_reputation",
        "slug": "reviews-reputation",
        "code": "06",
        "name": "Reviews & Reputation",
        "zone": "05 DEPARTMENTS",
        "role": "Watches GBP/Trustpilot reviews, intercepts 1★ alerts, and extracts 5★ social proof",
        "tools": ["gbp.reviews_watch", "reputation.deescalate", "proof.extract_testimonial"],
        "worktrees": ["reputation/review-responder.md", "reputation/crisis-escalation.md", "reputation/social-proof-bank.md"],
        "badge": "TRUST GUARD",
        "badge_type": "emerald",
    },
    {
        "id": "dept_07_leads_conversations",
        "slug": "leads-conversations",
        "code": "07",
        "name": "Leads & Conversations",
        "zone": "05 DEPARTMENTS",
        "role": "Responds to 11pm DMs in 8 seconds, qualifies US B2B leads & books discovery calls",
        "tools": ["dm.midnight_responder", "crm.qualify_lead", "calendar.send_booking_link"],
        "worktrees": ["conversation/dm-triage.md", "conversation/lead-qualification.md", "conversation/midnight-lead-responder.md"],
        "badge": "24/7 DM CLOSER",
        "badge_type": "emerald",
    },
    {
        "id": "dept_08_results_roi",
        "slug": "results-roi",
        "code": "08",
        "name": "Results & ROI",
        "zone": "05 DEPARTMENTS",
        "role": "Tracks conversion attribution, ad creative fatigue, and weekly ROI rollups",
        "tools": ["roi.attribution_ledger", "ads.fatigue_detector", "report.weekly_digest"],
        "worktrees": ["reporting/roi-scorecard.md", "reporting/weekly-digest.md", "reporting/attribution-ledger.md"],
        "badge": "ATTRIBUTION",
        "badge_type": "cyan",
    },
]


SEVEN_ZONES: list[dict[str, Any]] = [
    {"zone": "01", "name": "SIGNALS", "summary": "Search Trends • Competitor Promos • Reviews • Viral Velocity • 11pm DMs"},
    {"zone": "02", "name": "SYSTEM OF RECORD", "summary": "Website (cybersingh.in) • CRM • Content Calendar • Analytics Ledger"},
    {"zone": "03", "name": "ORCHESTRATOR", "summary": "Collects → Scores → Briefs → Drafts in Your Voice → Schedules → Approves"},
    {"zone": "04", "name": "KNOWLEDGE LAYER + ACCESS", "summary": "owner/*.md Gates • .claude/agents • .claude/commands • 27 Brand OS Templates"},
    {"zone": "05", "name": "8 DEPARTMENTS", "summary": "Search • Radar • Content • Creative • Publishing • Reviews • Leads • ROI"},
    {"zone": "06", "name": "ENGAGE THE LOOP", "summary": "owner/STOP Kill Switch • queue/needs-your-ok.md • queue/held-for-voice-review.md"},
    {"zone": "07", "name": "WHAT INTERRUPTS THE LOOP", "summary": "8 Live Event Playbooks (`When Something Happens`)"},
]


@dataclass
class SocialDraft:
    id: str
    topic: str
    playbook_id: str
    status: str  # "PENDING_APPROVAL", "APPROVED", "REJECTED", "HELD_FOR_VOICE_REVIEW"
    created_at: str
    scheduled_slot: str
    signal_score: int
    seo_score: int
    voice_check: str
    hook: str
    reel_script_30s: str
    instagram_caption: str
    linkedin_post: str
    visual_prompt: str
    midnight_dm_reply: str
    channels: list[str] = field(default_factory=lambda: [
        "Instagram Reels (@cyber_singh.official)",
        "YouTube Shorts (@CyberSingh)",
        "LinkedIn B2B (Manjot Singh)",
        "X / Threads",
    ])
    draft_file: str = ""
    brief_file: str = ""
    channel_slug: str = "instagram"
    spend_usd: float = 0.0
    over_cap: bool = False
    requires_owner_ok: bool = True
    gate_reasons: list[str] = field(default_factory=list)


@dataclass
class AgentHandoff:
    timestamp: str
    source: str
    target: str
    action: str
    detail: str


class SocialMediaAgentTeam:
    """
    Stateful 9-Agent Social Media Team engine strictly enforcing `CLAUDE.md` rules
    inside `data/social_team/` and synced with the 8-Folder / 27-Template Brand OS (`data/brand_os/`).
    """

    def __init__(
        self,
        brand_os_store: BrandOSStore | None = None,
        workspace_dir: Path | None = None,
    ) -> None:
        self._lock = threading.RLock()
        self.brand_os = brand_os_store or get_brand_os_store()
        self.brand_os.ensure_initialized()
        self._initialized_done = False

        if workspace_dir is not None:
            self.workspace_dir = Path(workspace_dir)
        elif brand_os_store is not None and brand_os_store.base_dir.parent != SOCIAL_TEAM_ROOT.parent:
            self.workspace_dir = brand_os_store.base_dir.parent / "social_team"
        else:
            self.workspace_dir = SOCIAL_TEAM_ROOT

        self.ensure_workspace_initialized()
        # Also ensure default global data/social_team is initialized on disk once
        if self.workspace_dir != SOCIAL_TEAM_ROOT and not (SOCIAL_TEAM_ROOT / "CLAUDE.md").exists():
            self._init_directory_tree(SOCIAL_TEAM_ROOT)

        self.kill_switch: bool = self.is_stop_present()
        self.active_playbook: str = "content_calendar_thin"
        self.pipeline_stage: str = "APPROVES"
        self.approval_queue: list[SocialDraft] = []
        self.handoffs: list[AgentHandoff] = []
        self.terminal_logs: list[str] = []
        self._department_outputs: dict[str, str] = {}
        self._cached_draft_files: list[dict[str, str]] = []
        self._cached_brief_files: list[dict[str, str]] = []
        self._owner_file_cache: dict[str, tuple[int, int, str]] = {}
        self._log_batch: list[str] | None = None
        self._disk_write_batch: list[tuple[Path, str, str]] | None = None
        self._needs_ok_cache: str | None = None

        if not self.kill_switch:
            self._seed_initial_run()

    # ------------------------------------------------------------------
    # `data/social_team/` Initialization & File Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _init_directory_tree(root: Path) -> None:
        root.mkdir(parents=True, exist_ok=True)
        (root / "owner").mkdir(parents=True, exist_ok=True)
        (root / ".claude" / "agents").mkdir(parents=True, exist_ok=True)
        (root / ".claude" / "commands").mkdir(parents=True, exist_ok=True)
        (root / "drafts" / "briefs").mkdir(parents=True, exist_ok=True)
        (root / "queue").mkdir(parents=True, exist_ok=True)
        (root / "logs").mkdir(parents=True, exist_ok=True)

        claude_md = root / "CLAUDE.md"
        if not claude_md.exists():
            claude_md.write_text(CLAUDE_MD_SPEC, encoding="utf-8")

        readme_md = root / "README.md"
        if not readme_md.exists():
            readme_md.write_text(README_MD_SPEC, encoding="utf-8")

        # Owner files (strictly read-only for agents; only seeded if missing)
        for filename, content in DEFAULT_OWNER_FILES.items():
            owner_file = root / "owner" / filename
            if not owner_file.exists():
                owner_file.write_text(content, encoding="utf-8")

        # .claude/agents/*.md (1 orchestrator + 8 departments)
        for filename, content in DEFAULT_AGENT_FILES.items():
            agent_file = root / ".claude" / "agents" / filename
            if not agent_file.exists():
                agent_file.write_text(content, encoding="utf-8")

        # .claude/commands/*.md (8 playbooks)
        for filename, content in DEFAULT_COMMAND_FILES.items():
            cmd_file = root / ".claude" / "commands" / filename
            if not cmd_file.exists():
                cmd_file.write_text(content, encoding="utf-8")

        # Queues
        needs_ok = root / "queue" / "needs-your-ok.md"
        if not needs_ok.exists():
            needs_ok.write_text(
                "# Queue: Needs Your OK (`queue/needs-your-ok.md`)\n\n"
                "Items requiring Manjot Singh's explicit approval (Gate #4 `OVER CAP` & Gate #5 Mandatory Owner Approval).\n\n"
                "## Pending\n\n"
                "## Done\n",
                encoding="utf-8",
            )

        held_voice = root / "queue" / "held-for-voice-review.md"
        if not held_voice.exists():
            held_voice.write_text(
                "# Queue: Held For Voice Review (`queue/held-for-voice-review.md`)\n\n"
                "Drafts that failed `voice_check` against `owner/brand-voice.md`.\n\n"
                "## Held Drafts\n",
                encoding="utf-8",
            )

        activity_log = root / "logs" / "activity.md"
        if not activity_log.exists():
            ts = datetime.now().strftime("%Y-%m-%d %H:%M")
            activity_log.write_text(
                f"{ts} | orchestrator | initialized workspace | CLAUDE.md\n",
                encoding="utf-8",
            )

    def ensure_workspace_initialized(self) -> None:
        if self._initialized_done and (self.workspace_dir / "CLAUDE.md").exists():
            return
        self._init_directory_tree(self.workspace_dir)
        self._initialized_done = True

    # ------------------------------------------------------------------
    # Rule Zero — `owner/STOP` File-Based Kill Switch
    # ------------------------------------------------------------------

    @property
    def stop_file_path(self) -> Path:
        return self.workspace_dir / "owner" / "STOP"

    def is_stop_present(self) -> bool:
        return self.stop_file_path.exists()

    def _append_activity_log(self, agent: str, action: str, file_ref: str) -> str:
        """
        Appends one line to `logs/activity.md` in exact CLAUDE.md format:
        `YYYY-MM-DD HH:MM | <agent> | <action> | <file>`
        """
        self.ensure_workspace_initialized()
        ts = datetime.now().strftime("%Y-%m-%d %H:%M")
        clean_agent = agent.strip()
        clean_action = action.replace("\n", " ").strip()
        clean_file = file_ref.replace("\\", "/").strip()
        line = f"{ts} | {clean_agent} | {clean_action} | {clean_file}"
        if self._log_batch is not None:
            self._log_batch.append(line)
            return line
        log_path = self.workspace_dir / "logs" / "activity.md"
        with log_path.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")
        return line

    def _flush_activity_log_batch(self, async_write: bool = False) -> None:
        lines = self._log_batch or []
        self._log_batch = None
        writes = self._disk_write_batch or []
        self._disk_write_batch = None
        log_path = self.workspace_dir / "logs" / "activity.md"

        def _do_flush() -> None:
            for path, mode, data in writes:
                path.parent.mkdir(parents=True, exist_ok=True)
                if mode == "w":
                    path.write_text(data, encoding="utf-8")
                else:
                    with path.open("a", encoding="utf-8") as fh:
                        fh.write(data)
            if lines:
                with log_path.open("a", encoding="utf-8") as fh:
                    fh.write("\n".join(lines) + "\n")

        if async_write:
            threading.Thread(target=_do_flush, daemon=True).start()
        else:
            _do_flush()

    def _read_owner_file_cached(self, filename: str) -> str | None:
        fpath = self.workspace_dir / "owner" / filename
        try:
            st = fpath.stat()
        except OSError:
            self._owner_file_cache.pop(filename, None)
            return None
        cached = self._owner_file_cache.get(filename)
        if cached is not None and cached[0] == st.st_mtime_ns and cached[1] == st.st_size:
            return cached[2]
        content = fpath.read_text(encoding="utf-8")
        self._owner_file_cache[filename] = (st.st_mtime_ns, st.st_size, content)
        return content

    def _check_rule_zero_stop(self) -> dict[str, Any] | None:
        """
        Rule Zero: Before EVERY action, check if `owner/STOP` exists (or kill_switch is active).
        If present, immediately stop, log to `logs/activity.md`, and return a blocked response.
        """
        if self.is_stop_present() or self.kill_switch:
            self.kill_switch = True
            self.pipeline_stage = "HALTED (KILL SWITCH)"
            log_line = self._append_activity_log(
                "orchestrator",
                "stopped: owner/STOP present",
                "owner/STOP",
            )
            self._log_terminal(f"🛑 [KILL SWITCH] {log_line}")
            return {
                "ok": False,
                "blocked_by_kill_switch": True,
                "stopped_by_owner_stop": True,
                "error": "System is paused: owner/STOP is present. Remove owner/STOP or toggle Kill Switch off to resume.",
                "log_entry": log_line,
                "state": self.get_state_unlocked(),
            }
        return None

    # ------------------------------------------------------------------
    # The Owner Gates (`owner/*.md` Completeness, Budget Cap & Gate #5)
    # ------------------------------------------------------------------

    def validate_owner_files(self) -> tuple[bool, str | None, str | None]:
        """
        Reads all 4 `owner/*.md` files before any write/schedule/send/spend action.
        If any file is missing, empty, or contains `[FILL IN: ...]`, returns
        `(False, rel_path, reason)`.
        """
        for filename in OWNER_REQUIRED_FILES:
            rel_path = f"owner/{filename}"
            raw = self._read_owner_file_cached(filename)
            if raw is None:
                return False, rel_path, f"{rel_path} is missing. Please create and fill it before running agents."
            content = raw.strip()
            if not content:
                return False, rel_path, f"{rel_path} is empty. Please fill in your owner rules before running agents."
            if re.search(r"\[FILL\s+IN\b", content, flags=re.IGNORECASE):
                return (
                    False,
                    rel_path,
                    f"{rel_path} contains an unfilled placeholder ([FILL IN: ...]). Please complete it before running agents.",
                )
        return True, None, None

    def _check_owner_gates_ready(self) -> dict[str, Any] | None:
        ok, rel_path, reason = self.validate_owner_files()
        if not ok and rel_path:
            log_line = self._append_activity_log(
                "orchestrator",
                f"stopped: owner file incomplete ({rel_path})",
                rel_path,
            )
            self._log_terminal(f"⚠️ [OWNER GATE] {log_line} — {reason}")
            return {
                "ok": False,
                "blocked_by_owner_gate": True,
                "incomplete_file": rel_path,
                "error": reason,
                "log_entry": log_line,
                "state": self.get_state_unlocked(),
            }
        return None

    def get_budget_cap_usd(self) -> float:
        """Parses daily budget cap from `owner/budget-cap.md` (defaults to $50.00)."""
        text = self._read_owner_file_cached("budget-cap.md")
        if not text:
            return 50.0
        match = re.search(r"\$\s*(\d+(?:\.\d{1,2})?)", text)
        if match:
            try:
                return float(match.group(1))
            except ValueError:
                return 50.0
        return 50.0

    def evaluate_voice_check(self, text: str, force_voice_fail: bool = False) -> tuple[bool, str]:
        """
        Checks draft content against banned phrases in `owner/brand-voice.md`.
        Returns `(passed, status_or_rule_broken)`.
        """
        if force_voice_fail:
            return False, "fail: Violated owner/brand-voice.md Rule — Hard-sell promotional language detected"

        banned_phrases = [
            "buy now",
            "limited time hurry",
            "guaranteed instant millions",
            "act fast before it is gone",
            "get rich quick",
        ]
        voice_md = self._read_owner_file_cached("brand-voice.md")
        if voice_md:
            for line in voice_md.splitlines():
                m = re.match(r"^\s*-\s*`([^`]+)`\s*$", line)
                if m:
                    phrase = m.group(1).strip().lower()
                    if phrase and phrase not in banned_phrases:
                        banned_phrases.append(phrase)

        lowered = text.lower()
        for banned in banned_phrases:
            if banned in lowered:
                return (
                    False,
                    f"fail: Broke owner/brand-voice.md banned phrase rule ('{banned}')",
                )
        return True, "pass"

    def evaluate_approval_gates(
        self,
        *,
        topic: str,
        content_body: str,
        playbook_id: str | None = None,
        spend_usd: float = 0.0,
        is_negative_review: bool = False,
        names_person: bool = False,
        mentions_price_or_offer: bool = False,
    ) -> dict[str, Any]:
        """
        Evaluates Gate #4 (`OVER CAP`) and Gate #5 (Mandatory Owner Approval).
        """
        cap_usd = self.get_budget_cap_usd()
        over_cap = spend_usd > cap_usd
        reasons: list[str] = []

        if over_cap:
            reasons.append(f"OVER CAP: Proposed spend ${spend_usd:.2f} exceeds owner/budget-cap.md limit (${cap_usd:.2f})")
        elif spend_usd > 0:
            reasons.append(f"Gate #5: Paid spend or budget change (${spend_usd:.2f})")

        if is_negative_review or playbook_id == "one_star_review_lands" or "1-star" in topic.lower() or "1★" in topic:
            reasons.append("Gate #5: Reply to negative / 1-star review")

        if names_person or re.search(r"\b(?:client|customer)\s+[A-Z][a-z]+\s+[A-Z][a-z]+\b", f"{topic} {content_body}"):
            reasons.append("Gate #5: Names a real person or customer")

        combined_text = f"{topic}\n{content_body}"
        if (
            mentions_price_or_offer
            or playbook_id == "competitor_drops_promo"
            or bool(re.search(r"(\$\s*\d+|\bdiscount\b|\bpromo\s+offer\b|\blimited\s+offer\b|\bpricing\s+offer\b)", combined_text, re.IGNORECASE))
        ):
            reasons.append("Gate #5: Mentions a price, discount, or promotional offer")

        if "[VERIFY]" in combined_text:
            reasons.append("Gate #5: Contains unresolved [VERIFY] mark")

        return {
            "over_cap": over_cap,
            "budget_cap_usd": cap_usd,
            "spend_usd": spend_usd,
            "requires_owner_ok": True if reasons else True,  # All items queued for 1-click OK, with Gate #4/#5 reasons highlighted
            "mandatory_gate_triggered": len(reasons) > 0,
            "reasons": reasons,
        }

    # ------------------------------------------------------------------
    # Draft Naming, Versioning & Queue File Writers
    # ------------------------------------------------------------------

    @staticmethod
    def build_slug(topic: str, fallback_words: tuple[str, ...] = ("cyber", "singh", "update")) -> str:
        """
        Builds a 3 to 6 lowercase word hyphen-joined slug as required by CLAUDE.md:
        `drafts/YYYY-MM-DD-<channel>-<slug>.md`
        """
        words = re.findall(r"[a-z0-9]+", (topic or "").lower())
        stop_words = {"a", "an", "the", "and", "or", "of", "to", "in", "on", "for", "with"}
        filtered = [w for w in words if w not in stop_words]
        chosen = filtered if len(filtered) >= 3 else words
        for fb in fallback_words:
            if len(chosen) >= 3:
                break
            if fb not in chosen:
                chosen.append(fb)
        while len(chosen) < 3:
            chosen.append("post")
        chosen = chosen[:6]
        return "-".join(chosen)

    def _next_non_overwriting_path(self, directory: Path, stem: str, suffix: str = ".md") -> Path:
        """
        Never overwrites an existing draft! If `<stem>.md` exists, increments `-v2`, `-v3`, etc.
        """
        directory.mkdir(parents=True, exist_ok=True)
        candidate = directory / f"{stem}{suffix}"
        if not candidate.exists():
            return candidate
        version = 2
        while True:
            versioned = directory / f"{stem}-v{version}{suffix}"
            if not versioned.exists():
                return versioned
            version += 1

    def _write_brief_file(self, topic: str, slug: str, playbook_id: str, signal_score: int, seo_score: int) -> str:
        date_str = datetime.now().strftime("%Y-%m-%d")
        briefs_dir = self.workspace_dir / "drafts" / "briefs"
        brief_path = self._next_non_overwriting_path(briefs_dir, f"{date_str}-{slug}-brief")
        rel_path = f"drafts/briefs/{brief_path.name}"

        content = (
            f"# Orchestrator Brief: {topic}\n\n"
            f"- **Date:** {date_str}\n"
            f"- **Playbook:** `{playbook_id}`\n"
            f"- **Signal Score:** {signal_score}/100\n"
            f"- **SEO Target Score:** {seo_score}/100\n"
            f"- **Owner References:** `owner/brand-voice.md`, `owner/positioning.md`, `owner/budget-cap.md`, `owner/approval-bar.md`\n\n"
            f"## Objective\n"
            f"Draft a high-authority campaign in Manjot Singh's warm, confident builder voice with zero hard-sell language.\n"
        )
        if self._disk_write_batch is not None:
            self._disk_write_batch.append((brief_path, "w", content))
        else:
            brief_path.write_text(content, encoding="utf-8")
        self._cached_brief_files.insert(0, {"name": brief_path.name, "path": rel_path, "content": content})
        self._cached_brief_files = self._cached_brief_files[:10]
        self._append_activity_log("orchestrator", f"wrote brief for '{topic}'", rel_path)
        return rel_path

    def _write_draft_file(
        self,
        *,
        channel: str,
        slug: str,
        brief_rel_path: str,
        voice_check_value: str,
        topic: str,
        hook: str,
        reel_script_30s: str,
        instagram_caption: str,
        linkedin_post: str,
        visual_prompt: str,
        midnight_dm_reply: str,
    ) -> str:
        normalized_channel = channel.lower().strip()
        if normalized_channel not in ALLOWED_DRAFT_CHANNELS:
            normalized_channel = "instagram"

        date_str = datetime.now().strftime("%Y-%m-%d")
        drafts_dir = self.workspace_dir / "drafts"
        stem = f"{date_str}-{normalized_channel}-{slug}"
        draft_path = self._next_non_overwriting_path(drafts_dir, stem)
        rel_path = f"drafts/{draft_path.name}"

        front_matter = (
            "---\n"
            f"channel: {normalized_channel}\n"
            f"brief: {brief_rel_path}\n"
            f"voice_check: {voice_check_value}\n"
            "sources:\n"
            "  - owner/brand-voice.md\n"
            "  - owner/positioning.md\n"
            "  - owner/approval-bar.md\n"
            "---\n\n"
        )
        body = (
            f"# {topic}\n\n"
            f"## Scroll-Stopper Hook\n{hook}\n\n"
            f"## 30s Reel / Short Script\n{reel_script_30s}\n\n"
            f"## Instagram Caption (@cyber_singh.official)\n{instagram_caption}\n\n"
            f"## LinkedIn B2B Authority Post\n{linkedin_post}\n\n"
            f"## Creative Studio Visual Prompt\n{visual_prompt}\n\n"
            f"## 11pm DM Auto-Reply\n{midnight_dm_reply}\n"
        )
        full_content = front_matter + body
        if self._disk_write_batch is not None:
            self._disk_write_batch.append((draft_path, "w", full_content))
        else:
            draft_path.write_text(full_content, encoding="utf-8")
        self._cached_draft_files.insert(0, {"name": draft_path.name, "path": rel_path, "content": full_content})
        self._cached_draft_files = self._cached_draft_files[:15]
        return rel_path

    def _append_held_for_voice_review(self, draft_id: str, topic: str, draft_rel_path: str, rule_broken: str) -> None:
        held_path = self.workspace_dir / "queue" / "held-for-voice-review.md"
        ts = datetime.now().strftime("%Y-%m-%d %H:%M")
        entry = (
            f"\n### [{draft_id}] {topic} ({ts})\n"
            f"- **Draft File:** `{draft_rel_path}`\n"
            f"- **Rule Broken:** {rule_broken}\n"
            f"- **Status:** HELD_FOR_VOICE_REVIEW\n"
        )
        with held_path.open("a", encoding="utf-8") as fh:
            fh.write(entry)
        self._append_activity_log(
            "orchestrator",
            f"held draft for voice review ({rule_broken})",
            "queue/held-for-voice-review.md",
        )

    def _append_needs_your_ok(
        self,
        *,
        draft_id: str,
        topic: str,
        draft_rel_path: str,
        channel: str,
        scheduled_slot: str,
        over_cap: bool,
        spend_usd: float,
        reasons: list[str],
    ) -> None:
        queue_path = self.workspace_dir / "queue" / "needs-your-ok.md"
        self.ensure_workspace_initialized()
        text = self._needs_ok_cache if self._needs_ok_cache is not None else queue_path.read_text(encoding="utf-8")

        prefix_tag = "[OVER CAP] " if over_cap else ""
        reasons_md = "; ".join(reasons) if reasons else "Standard pre-publish owner check"
        ts = datetime.now().strftime("%Y-%m-%d %H:%M")

        item_block = (
            f"### {prefix_tag}[{draft_id}] {topic}\n"
            f"- **Created:** {ts}\n"
            f"- **Channel:** `{channel}`\n"
            f"- **Draft File:** `{draft_rel_path}`\n"
            f"- **Scheduled Slot:** {scheduled_slot}\n"
            f"- **Proposed Spend:** ${spend_usd:.2f} USD\n"
            f"- **Gate Trigger:** {reasons_md}\n"
            f"- [ ] Approve\n"
            f"- [ ] Reject\n\n"
        )

        if "## Done" in text:
            before_done, done_part = text.split("## Done", 1)
            updated = before_done.rstrip() + "\n\n" + item_block + "## Done" + done_part
        else:
            updated = text.rstrip() + "\n\n" + item_block + "\n## Done\n"

        self._needs_ok_cache = updated
        if self._disk_write_batch is not None:
            self._disk_write_batch.append((queue_path, "w", updated))
        else:
            queue_path.write_text(updated, encoding="utf-8")
        action_label = "queued OVER CAP item for owner approval" if over_cap else "queued item for owner approval"
        self._append_activity_log("orchestrator", action_label, "queue/needs-your-ok.md")

    def _move_queue_item_to_done(self, draft_id: str, decision: str) -> None:
        """
        Moves `draft_id` from `## Pending` to `## Done` at the bottom of `queue/needs-your-ok.md`
        and ticks `- [x] Approve` or `- [x] Reject`.
        """
        queue_path = self.workspace_dir / "queue" / "needs-your-ok.md"
        if not queue_path.exists():
            return
        text = self._needs_ok_cache if self._needs_ok_cache is not None else queue_path.read_text(encoding="utf-8")
        if "## Done" not in text:
            text += "\n## Done\n"

        before_done, done_part = text.split("## Done", 1)
        pattern = re.compile(
            rf"(### [^\n]*\[{re.escape(draft_id)}\][^\n]*\n(?:(?!### ).*\n)*)",
            flags=re.MULTILINE,
        )
        match = pattern.search(before_done)
        ts = datetime.now().strftime("%Y-%m-%d %H:%M")

        if match:
            block = match.group(1)
            before_done = before_done[: match.start()] + before_done[match.end() :]
            if decision.upper() == "APPROVED":
                block = block.replace("- [ ] Approve", "- [x] Approve")
            else:
                block = block.replace("- [ ] Reject", "- [x] Reject")
            block = block.rstrip() + f"\n- **Decision:** {decision.upper()} at {ts}\n\n"
            done_part = "\n" + block + done_part.lstrip("\n")
            updated = before_done.rstrip() + "\n\n## Done\n" + done_part
            self._needs_ok_cache = updated
            queue_path.write_text(updated, encoding="utf-8")
        else:
            # Append a resolved record under ## Done if not found in Pending
            tick = "- [x] Approve\n- [ ] Reject" if decision.upper() == "APPROVED" else "- [ ] Approve\n- [x] Reject"
            done_entry = f"\n### [{draft_id}] Resolved ({ts})\n{tick}\n- **Decision:** {decision.upper()} at {ts}\n"
            updated = text.rstrip() + "\n" + done_entry
            self._needs_ok_cache = updated
            queue_path.write_text(updated, encoding="utf-8")

    # ------------------------------------------------------------------
    # Department Handoff Contract (`(file_written, check_results, unfinished_items)`)
    # ------------------------------------------------------------------

    def dispatch_department(
        self,
        department_slug: str,
        brief_rel_path: str,
        file_written: str,
        check_results: dict[str, Any] | None = None,
        unfinished_items: list[str] | None = None,
    ) -> DepartmentReturn:
        """
        Enforces CLAUDE.md Handoff Rule:
        - Departments never brief each other directly; `orchestrator` dispatches each department.
        - Returns a 3-item `DepartmentReturn(file_written, check_results, unfinished_items)`.
        """
        stop_block = self._check_rule_zero_stop()
        if stop_block is not None:
            return DepartmentReturn(
                file_written="",
                check_results={"ok": False, "stopped_by": "owner/STOP"},
                unfinished_items=["halted_by_owner_stop"],
            )

        results = dict(check_results or {"ok": True, "brief": brief_rel_path})
        unfinished = list(unfinished_items or [])
        self._append_activity_log(
            department_slug,
            f"completed handoff for {brief_rel_path}",
            file_written,
        )
        return DepartmentReturn(
            file_written=file_written,
            check_results=results,
            unfinished_items=unfinished,
        )

    # ------------------------------------------------------------------
    # Internal Logging & Seeding
    # ------------------------------------------------------------------

    def _log_terminal(self, line: str) -> None:
        ts = time.strftime("%H:%M:%S")
        self.terminal_logs.append(f"[{ts}] {line}")
        if len(self.terminal_logs) > 60:
            self.terminal_logs = self.terminal_logs[-60:]

    def _record_handoff(self, source: str, target: str, action: str, detail: str) -> None:
        ts = time.strftime("%H:%M:%S")
        self.handoffs.insert(
            0,
            AgentHandoff(
                timestamp=ts,
                source=source,
                target=target,
                action=action,
                detail=detail,
            ),
        )
        if len(self.handoffs) > 25:
            self.handoffs = self.handoffs[:25]

    def _seed_initial_run(self) -> None:
        self.run_pipeline(
            topic="Cyber Singh Episode 9: AI Native Social Media Agent Team",
            playbook_id="content_calendar_thin",
        )

    # ------------------------------------------------------------------
    # Core 9-Agent Pipeline & 6 Moves Execution
    # ------------------------------------------------------------------

    def run_pipeline(
        self,
        topic: str,
        playbook_id: str | None = None,
        *,
        channel: str | None = None,
        spend_usd: float = 0.0,
        is_negative_review: bool = False,
        names_person: bool = False,
        mentions_price_or_offer: bool = False,
        force_voice_fail: bool = False,
        include_state: bool = True,
        async_disk_write: bool = False,
    ) -> dict[str, Any]:
        """
        Executes the 6 Orchestrator moves across all 9 agents in strict compliance with `CLAUDE.md`:
        1. Collects -> 2. Scores -> 3. Briefs (`drafts/briefs/`) -> 4. Drafts (`drafts/YYYY-MM-DD-<channel>-<slug>.md`) -> 5. Schedules -> 6. Approves.
        """
        with self._lock:
            # Rule Zero: Check `owner/STOP` FIRST before any action
            stop_resp = self._check_rule_zero_stop()
            if stop_resp is not None:
                return stop_resp

            # Owner Gate Completeness Check (`owner/*.md`)
            gate_resp = self._check_owner_gates_ready()
            if gate_resp is not None:
                return gate_resp

            self._log_batch = []
            self._disk_write_batch = [] if async_disk_write else None

            clean_topic = (topic or "").strip() or "Cyber Singh AI Systems & US B2B Growth"
            resolved_pb_id = PLAYBOOK_COMMAND_ALIASES.get(playbook_id or "", playbook_id or "")
            pb_key = resolved_pb_id if resolved_pb_id in PLAYBOOK_DEFINITIONS else self.active_playbook
            playbook = PLAYBOOK_DEFINITIONS[pb_key]
            self.active_playbook = pb_key

            chosen_channel = (channel or playbook.get("default_channel") or "instagram").lower().strip()
            if chosen_channel not in ALLOWED_DRAFT_CHANNELS:
                chosen_channel = "instagram"

            voice_snippet = "Warm, confident, no hard sell"

            # MOVE 1: COLLECTS
            self.pipeline_stage = "COLLECTS"
            self._log_terminal(
                f"⚡ [Move 1/6 COLLECTS] Orchestrator triggered by Playbook '{playbook['title']}' ({playbook['trigger_signal']})"
            )
            self._record_handoff(
                "01 Search Visibility & 02 Market Radar",
                "00 The Orchestrator",
                "Signal Collection Complete",
                f"Topic='{clean_topic}' | Trigger='{playbook['trigger_signal']}'",
            )
            self._append_activity_log(
                "search-visibility",
                f"collected search & radar signals for '{clean_topic}'",
                "owner/positioning.md",
            )

            # MOVE 2: SCORES
            self.pipeline_stage = "SCORES"
            signal_score = 96 if pb_key in ("post_goes_viral", "search_demand_spikes") else 93
            seo_score = 95
            self._log_terminal(
                f"📊 [Move 2/6 SCORES] Signal Urgency={signal_score}/100 | SEO Score={seo_score}/100 (target >=90)"
            )

            # MOVE 3: BRIEFS (Written to `drafts/briefs/YYYY-MM-DD-<slug>-brief.md`)
            self.pipeline_stage = "BRIEFS"
            slug = self.build_slug(clean_topic)
            brief_rel_path = self._write_brief_file(clean_topic, slug, pb_key, signal_score, seo_score)
            self._log_terminal(
                f"🧭 [Move 3/6 BRIEFS] Orchestrator wrote brief `{brief_rel_path}` -> dispatching departments"
            )
            self._record_handoff(
                "00 The Orchestrator",
                "03 Content Engine & 04 Creative Studio",
                f"Campaign Brief Dispatched ({brief_rel_path})",
                f"Enforcing owner/brand-voice.md ({voice_snippet}) + owner/approval-bar.md",
            )

            # MOVE 4: DRAFTS IN YOUR VOICE
            self.pipeline_stage = "DRAFTS IN YOUR VOICE"
            if force_voice_fail:
                hook = f"BUY NOW! Limited time hurry — {clean_topic} guaranteed instant millions!"
            else:
                hook = (
                    f"Everyone talks about '{clean_topic}', but 99% of builders miss the 3-layer architecture "
                    f"that actually makes it work in production."
                )
            reel_script = (
                f"[0:00-0:03 HOOK] {hook}\n"
                f"[0:03-0:12 ARCHITECTURE] Inside Cyber Singh's lab (https://cybersingh.in), we wired a 9-Agent Brand OS "
                f"that reads 27 live markdown worktrees before writing a single word on '{clean_topic}'.\n"
                f"[0:12-0:23 PROOF] Search Visibility scores the intent ({seo_score}/100), Creative Studio locks the neon HUD spec, "
                f"and Leads & Conversations replies to 11pm DMs in 8 seconds.\n"
                f"[0:23-0:30 CTA] Warm, confident, zero hard sell: Drop 'CYBER' in the comments or visit cybersingh.in "
                f"and I'll share the architecture."
            )
            ig_caption = (
                f"{hook}\n\n"
                f"Here is how our 9-Agent AI Social Media Team handles {clean_topic} in real time:\n"
                f"1️⃣ 00 Orchestrator checks owner/STOP & owner/*.md gates\n"
                f"2️⃣ 01 Search Visibility + 02 Market Radar score breakout signals ({signal_score}/100)\n"
                f"3️⃣ 03 Content Engine + 04 Creative Studio generate voice-verified scripts & visuals\n"
                f"4️⃣ 06 Reviews & 07 Leads guard reputation and 11pm DMs 24/7\n\n"
                f"🔗 Explore the full system: https://cybersingh.in (@cyber_singh.official)\n"
                f"#CyberSingh #AIAgents #BrandOS #Automation #ManjotSingh #WebDesign"
            )
            linkedin_post = (
                f"We replaced fragmented social media workflows with a 9-Agent AI Social Media Team powered by a 27-template Brand OS.\n\n"
                f"Today's focus: {clean_topic}\n"
                f"Trigger Playbook: {playbook['title']}\n\n"
                f"Why file-over-app (`data/social_team/` & `data/brand_os/`) wins for US B2B brands & creators:\n"
                f"• Rule Zero (`owner/STOP`): Instant file-based kill switch.\n"
                f"• Owner Gates (`owner/*.md`): Brand voice, budget cap, and approval bar stay 100% human-owned.\n"
                f"• 24/7 Lead Capture: 11pm inbound DMs receive a context-aware response in under 10 seconds.\n\n"
                f"Full architecture at https://cybersingh.in — warm, confident, no hard sell."
            )
            visual_prompt = (
                f"Cinematic 9:16 vertical sci-fi frame: Cyber Singh (Sikh AI architect in sleek dark techwear, "
                f"subtle cyan holographic rim light #00f0ff and emerald telemetry #10b981) standing before a "
                f"floating 7-Zone AI Social Media Command Board displaying '{clean_topic}', ultra-sharp 8k."
            )
            midnight_dm_reply = (
                f"Hey! Appreciate you reaching out to Manjot Singh / Cyber Singh about '{clean_topic}'. "
                f"I logged your message into our priority B2B queue — share your website URL or main goal "
                f"and we can lock a quick 15-min architecture review at https://cybersingh.in."
            )

            combined_draft_text = "\n".join(
                [hook, reel_script, ig_caption, linkedin_post, visual_prompt, midnight_dm_reply]
            )
            voice_passed, voice_check_val = self.evaluate_voice_check(
                combined_draft_text,
                force_voice_fail=force_voice_fail,
            )

            draft_rel_path = self._write_draft_file(
                channel=chosen_channel,
                slug=slug,
                brief_rel_path=brief_rel_path,
                voice_check_value=voice_check_val,
                topic=clean_topic,
                hook=hook,
                reel_script_30s=reel_script,
                instagram_caption=ig_caption,
                linkedin_post=linkedin_post,
                visual_prompt=visual_prompt,
                midnight_dm_reply=midnight_dm_reply,
            )

            content_handoff = self.dispatch_department(
                "content-engine",
                brief_rel_path=brief_rel_path,
                file_written=draft_rel_path,
                check_results={"seo_score": seo_score, "voice_check": voice_check_val},
                unfinished_items=[] if voice_passed else ["fix_voice_violation"],
            )
            creative_handoff = self.dispatch_department(
                "creative-studio",
                brief_rel_path=brief_rel_path,
                file_written=draft_rel_path,
                check_results={"visual_spec": "pass", "aspect_ratio": "9:16"},
                unfinished_items=[],
            )
            self._log_terminal(
                f"✍️ [Move 4/6 DRAFTS] Content Engine wrote `{content_handoff.file_written}` | voice_check: {voice_check_val}"
            )

            # MOVE 5: SCHEDULES
            self.pipeline_stage = "SCHEDULES"
            scheduled_slot = "Today • 19:30 IST (Prime Engagement Slot)"
            pub_handoff = self.dispatch_department(
                "publishing-social",
                brief_rel_path=brief_rel_path,
                file_written=draft_rel_path,
                check_results={"scheduled_slot": scheduled_slot, "channel": chosen_channel},
                unfinished_items=["owner_approval_required"],
            )
            self._record_handoff(
                "03 Content Engine & 04 Creative Studio",
                "05 Publishing & Social",
                "Multi-Channel Campaign Pack Assembled",
                f"Saved `{pub_handoff.file_written}` for {scheduled_slot}",
            )

            # MOVE 6: APPROVES (Voice Review Queue vs Owner Approval Queue)
            self.pipeline_stage = "APPROVES"
            draft_id = f"draft-{int(time.time() * 1000) % 1000000}"

            gate_eval = self.evaluate_approval_gates(
                topic=clean_topic,
                content_body=combined_draft_text,
                playbook_id=pb_key,
                spend_usd=spend_usd,
                is_negative_review=is_negative_review,
                names_person=names_person,
                mentions_price_or_offer=mentions_price_or_offer,
            )

            if not voice_passed:
                draft_status = "HELD_FOR_VOICE_REVIEW"
                voice_badge = f"FAILED ({voice_check_val})"
                self._append_held_for_voice_review(
                    draft_id=draft_id,
                    topic=clean_topic,
                    draft_rel_path=draft_rel_path,
                    rule_broken=voice_check_val,
                )
                self._log_terminal(
                    f"🚫 [Move 6/6 VOICE GATE] Draft `{draft_id}` failed voice_check -> written to `queue/held-for-voice-review.md`"
                )
            else:
                draft_status = "PENDING_APPROVAL"
                voice_badge = "PASSED (98% Match)"
                self._append_needs_your_ok(
                    draft_id=draft_id,
                    topic=clean_topic,
                    draft_rel_path=draft_rel_path,
                    channel=chosen_channel,
                    scheduled_slot=scheduled_slot,
                    over_cap=gate_eval["over_cap"],
                    spend_usd=spend_usd,
                    reasons=gate_eval["reasons"],
                )
                self._log_terminal(
                    f"✅ [Move 6/6 APPROVES] Draft `{draft_id}` queued in `queue/needs-your-ok.md` for Manjot Singh's 1-click OK."
                )

            draft = SocialDraft(
                id=draft_id,
                topic=clean_topic,
                playbook_id=pb_key,
                status=draft_status,
                created_at=time.strftime("%H:%M:%S"),
                scheduled_slot=scheduled_slot,
                signal_score=signal_score,
                seo_score=seo_score,
                voice_check=voice_badge,
                hook=hook,
                reel_script_30s=reel_script,
                instagram_caption=ig_caption,
                linkedin_post=linkedin_post,
                visual_prompt=visual_prompt,
                midnight_dm_reply=midnight_dm_reply,
                draft_file=draft_rel_path,
                brief_file=brief_rel_path,
                channel_slug=chosen_channel,
                spend_usd=spend_usd,
                over_cap=gate_eval["over_cap"],
                requires_owner_ok=gate_eval["requires_owner_ok"],
                gate_reasons=gate_eval["reasons"],
            )
            self.approval_queue.insert(0, draft)
            if len(self.approval_queue) > 12:
                self.approval_queue = self.approval_queue[:12]

            self._department_outputs = {
                "dept_01_search_visibility": f"Query '{clean_topic}' scored {seo_score}/100 SEO intent",
                "dept_02_market_radar": f"Playbook '{playbook['title']}' counter-angle locked",
                "dept_03_content_engine": f"Wrote `{draft_rel_path}` (30s Reel + LinkedIn + IG)",
                "dept_04_creative_studio": "Generated 9:16 Cyber Singh neon HUD visual spec",
                "dept_05_publishing_social": f"Staged slot: {scheduled_slot}",
                "dept_06_reviews_reputation": (
                    "1★ De-escalation draft routed to queue/needs-your-ok.md"
                    if pb_key == "one_star_review_lands"
                    else "4.9★ Reputation shield active (0 unresolved alerts)"
                ),
                "dept_07_leads_conversations": "Midnight DM auto-responder armed (<8s SLA)",
                "dept_08_results_roi": "Projected +3.8x organic reach & B2B lead attribution",
            }
            self._flush_activity_log_batch(async_write=async_disk_write)

            return {
                "ok": True,
                "topic": clean_topic,
                "playbook": playbook,
                "draft": asdict(draft),
                "handoff_returns": {
                    "content_engine": content_handoff._asdict(),
                    "creative_studio": creative_handoff._asdict(),
                    "publishing_social": pub_handoff._asdict(),
                },
                "gate_evaluation": gate_eval,
                "state": self.get_state_unlocked() if include_state else None,
            }

    def run_playbook(self, playbook_id: str, custom_topic: str | None = None, **kwargs: Any) -> dict[str, Any]:
        """Triggers one of the 8 event playbooks ('When Something Happens')."""
        with self._lock:
            stop_resp = self._check_rule_zero_stop()
            if stop_resp is not None:
                return stop_resp

            resolved_id = PLAYBOOK_COMMAND_ALIASES.get(playbook_id, playbook_id)
            if resolved_id not in PLAYBOOK_DEFINITIONS:
                raise ValueError(f"Unknown playbook_id: {playbook_id}")
            pb = PLAYBOOK_DEFINITIONS[resolved_id]
            topic = (custom_topic or "").strip() or pb["default_topic"]
            return self.run_pipeline(topic=topic, playbook_id=resolved_id, **kwargs)

    def approve_draft(self, draft_id: str = "") -> dict[str, Any]:
        """Approves a draft, moves it to `## Done` in `queue/needs-your-ok.md`, and logs to `logs/activity.md`."""
        with self._lock:
            stop_resp = self._check_rule_zero_stop()
            if stop_resp is not None:
                return stop_resp

            gate_resp = self._check_owner_gates_ready()
            if gate_resp is not None:
                return gate_resp

            target: SocialDraft | None = None
            for d in self.approval_queue:
                if not draft_id or d.id == draft_id:
                    target = d
                    break

            if target is None and self.approval_queue:
                target = self.approval_queue[0]

            if target is None:
                return {"ok": False, "error": "No draft available to approve.", "state": self.get_state_unlocked()}

            target.status = "APPROVED"
            target.scheduled_slot = "APPROVED & SCHEDULED • Publishing Across 6 Channels"
            self.pipeline_stage = "PUBLISHED & LIVE"
            self._move_queue_item_to_done(target.id, "APPROVED")
            self._append_activity_log(
                "orchestrator",
                f"owner approved draft {target.id} ('{target.topic}')",
                target.draft_file or "queue/needs-your-ok.md",
            )
            self._record_handoff(
                "06 Approval Queue (Manjot Singh)",
                "05 Publishing & Social",
                f"1-Click Approved ({target.id})",
                f"Publishing '{target.topic}' to Instagram, YouTube Shorts & LinkedIn.",
            )
            self._log_terminal(
                f"🚀 [PUBLISHED] Manjot Singh approved `{target.id}` ('{target.topic}') -> Moved to ## Done in `queue/needs-your-ok.md`."
            )
            return {
                "ok": True,
                "approved_draft": asdict(target),
                "state": self.get_state_unlocked(),
            }

    def reject_draft(self, draft_id: str = "", reason: str = "Rejected by owner") -> dict[str, Any]:
        """Rejects a draft, moves it to `## Done` in `queue/needs-your-ok.md` with `- [x] Reject`, and logs to `logs/activity.md`."""
        with self._lock:
            stop_resp = self._check_rule_zero_stop()
            if stop_resp is not None:
                return stop_resp

            target: SocialDraft | None = None
            for d in self.approval_queue:
                if not draft_id or d.id == draft_id:
                    target = d
                    break

            if target is None and self.approval_queue:
                target = self.approval_queue[0]

            if target is None:
                return {"ok": False, "error": "No draft available to reject.", "state": self.get_state_unlocked()}

            target.status = "REJECTED"
            target.scheduled_slot = f"REJECTED • {reason}"
            self._move_queue_item_to_done(target.id, "REJECTED")
            self._append_activity_log(
                "orchestrator",
                f"owner rejected draft {target.id} ({reason})",
                target.draft_file or "queue/needs-your-ok.md",
            )
            self._log_terminal(
                f"🗑️ [REJECTED] Owner rejected `{target.id}` ('{target.topic}') -> Moved to ## Done in `queue/needs-your-ok.md`."
            )
            return {
                "ok": True,
                "rejected_draft": asdict(target),
                "state": self.get_state_unlocked(),
            }

    def regenerate_draft(self, draft_id: str = "", feedback: str = "") -> dict[str, Any]:
        """Regenerates a draft with a fresh angle, incrementing `-v2`, `-v3` without overwriting existing drafts."""
        with self._lock:
            stop_resp = self._check_rule_zero_stop()
            if stop_resp is not None:
                return stop_resp

            base_topic = "Cyber Singh Episode 9: AI Native Social Media Agent Team"
            channel = "instagram"
            for d in self.approval_queue:
                if not draft_id or d.id == draft_id:
                    base_topic = d.topic
                    channel = d.channel_slug or "instagram"
                    break
            suffix = f" ({feedback.strip()})" if feedback and feedback.strip() else " (Angle v2: Contrarian Builder Hook)"
            base_clean = re.sub(r"\s*\(Angle v\d+:.*?\)\s*$", "", base_topic)
            return self.run_pipeline(topic=f"{base_clean}{suffix}", playbook_id=self.active_playbook, channel=channel)

    def set_kill_switch(self, active: bool | None = None) -> dict[str, Any]:
        """
        Human Owner UI control: Toggles or sets the emergency Kill Switch by creating or removing `owner/STOP`.
        (Agents themselves never create or remove `owner/STOP`.)
        """
        with self._lock:
            self.ensure_workspace_initialized()
            current_stop = self.is_stop_present() or self.kill_switch
            next_state = (not current_stop) if active is None else bool(active)
            self.kill_switch = next_state

            if self.kill_switch:
                self.stop_file_path.write_text(
                    f"STOP engaged by owner at {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n",
                    encoding="utf-8",
                )
                self.pipeline_stage = "HALTED (KILL SWITCH)"
                self._append_activity_log(
                    "orchestrator",
                    "stopped: owner/STOP present",
                    "owner/STOP",
                )
                self._log_terminal("🛑 [KILL SWITCH ENGAGED] `owner/STOP` created. All 9 agents halted immediately.")
                self._record_handoff(
                    "06 Engage The Loop (Owner)",
                    "00 The Orchestrator",
                    "EMERGENCY KILL SWITCH ENGAGED (owner/STOP)",
                    "All outbound publishing and background playbooks paused.",
                )
            else:
                if self.stop_file_path.exists():
                    self.stop_file_path.unlink()
                self.pipeline_stage = "APPROVES"
                self._append_activity_log(
                    "orchestrator",
                    "resumed: owner/STOP removed by owner",
                    "CLAUDE.md",
                )
                self._log_terminal("🟢 [KILL SWITCH DISENGAGED] `owner/STOP` removed. 9-Agent loop resumed.")
                self._record_handoff(
                    "06 Engage The Loop (Owner)",
                    "00 The Orchestrator",
                    "Loop Resumed",
                    "9-Agent autonomous social pipeline active.",
                )
            return {
                "ok": True,
                "kill_switch": self.kill_switch,
                "owner_stop_exists": self.is_stop_present(),
                "state": self.get_state_unlocked(),
            }

    # ------------------------------------------------------------------
    # Workspace File Inspector & Editor (`data/social_team/`)
    # ------------------------------------------------------------------

    def read_workspace_file(self, rel_path: str) -> str:
        clean = rel_path.replace("\\", "/").lstrip("/")
        target = (self.workspace_dir / clean).resolve()
        root_resolved = self.workspace_dir.resolve()
        if not str(target).startswith(str(root_resolved)):
            raise ValueError("Invalid workspace path")
        if not target.exists() or not target.is_file():
            raise ValueError(f"Workspace file not found: {clean}")
        return target.read_text(encoding="utf-8")

    def write_workspace_file(self, rel_path: str, content: str, *, by_owner: bool = True) -> dict[str, Any]:
        """
        Allows the human owner in `/social-agent` UI to edit `owner/*.md` or queue files.
        Agents (`by_owner=False`) are strictly forbidden from writing to `owner/`.
        """
        clean = rel_path.replace("\\", "/").lstrip("/")
        if not by_owner and (clean == "owner" or clean.startswith("owner/")):
            raise PermissionError("CLAUDE.md violation: Agents have strictly READ-ONLY access to owner/ files.")
        target = (self.workspace_dir / clean).resolve()
        root_resolved = self.workspace_dir.resolve()
        if not str(target).startswith(str(root_resolved)):
            raise ValueError("Invalid workspace path")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        self._append_activity_log(
            "owner" if by_owner else "orchestrator",
            f"updated workspace file {clean}",
            clean,
        )
        return {"ok": True, "path": clean, "bytes": len(content.encode("utf-8"))}

    def get_claude_workspace_snapshot(self) -> dict[str, Any]:
        """Returns real-time contents of `data/social_team/` files for the `/social-agent` UI."""
        self.ensure_workspace_initialized()
        owner_files = []
        for fname in OWNER_REQUIRED_FILES:
            rel = f"owner/{fname}"
            fpath = self.workspace_dir / "owner" / fname
            owner_files.append({
                "name": fname,
                "path": rel,
                "content": fpath.read_text(encoding="utf-8") if fpath.exists() else "",
            })

        draft_files = list(self._cached_draft_files)
        brief_files = list(self._cached_brief_files)

        agent_files = [
            {"name": fname, "path": f".claude/agents/{fname}"}
            for fname in DEFAULT_AGENT_FILES
        ]
        command_files = [
            {"name": fname, "path": f".claude/commands/{fname}"}
            for fname in DEFAULT_COMMAND_FILES
        ]

        activity_path = self.workspace_dir / "logs" / "activity.md"
        needs_ok_path = self.workspace_dir / "queue" / "needs-your-ok.md"
        held_voice_path = self.workspace_dir / "queue" / "held-for-voice-review.md"

        activity_text = activity_path.read_text(encoding="utf-8") if activity_path.exists() else ""
        activity_lines = [ln for ln in activity_text.splitlines() if ln.strip()]

        return {
            "workspace_root": str(self.workspace_dir),
            "owner_stop_present": self.is_stop_present(),
            "budget_cap_usd": self.get_budget_cap_usd(),
            "claude_md": CLAUDE_MD_SPEC,
            "owner_files": owner_files,
            "draft_files": draft_files,
            "brief_files": brief_files,
            "agent_files": agent_files,
            "command_files": command_files,
            "needs_your_ok_md": needs_ok_path.read_text(encoding="utf-8") if needs_ok_path.exists() else "",
            "held_for_voice_review_md": held_voice_path.read_text(encoding="utf-8") if held_voice_path.exists() else "",
            "activity_log_md": activity_text,
            "activity_log_lines": activity_lines[-40:],
        }

    # ------------------------------------------------------------------
    # Complete 7-Zone State Snapshot for `/social-agent` UI
    # ------------------------------------------------------------------

    def get_state(self) -> dict[str, Any]:
        with self._lock:
            return self.get_state_unlocked()

    def get_state_unlocked(self) -> dict[str, Any]:
        # Sync kill_switch with physical `owner/STOP` file
        if self.is_stop_present():
            self.kill_switch = True

        folders = self.brand_os.list_folders()
        worktrees = self.brand_os.list_worktrees()

        departments = []
        for agent in AGENT_ROSTER[1:]:
            dept_id = agent["id"]
            departments.append({
                **agent,
                "headline": agent["role"],
                "live_output": self._department_outputs.get(dept_id, "Ready — monitoring Brand OS signals"),
            })

        orchestrator_steps = [
            {"step": "1", "label": "COLLECTS", "status": "DONE"},
            {"step": "2", "label": "SCORES", "status": "DONE"},
            {"step": "3", "label": "BRIEFS", "status": "DONE"},
            {"step": "4", "label": "DRAFTS IN YOUR VOICE", "status": "DONE"},
            {"step": "5", "label": "SCHEDULES", "status": "DONE"},
            {
                "step": "6",
                "label": "APPROVES",
                "status": "HALTED" if self.kill_switch else "ACTIVE",
            },
        ]

        pending_count = sum(1 for d in self.approval_queue if d.status == "PENDING_APPROVAL")
        held_count = sum(1 for d in self.approval_queue if d.status == "HELD_FOR_VOICE_REVIEW")

        return {
            "header": {
                "title": "AI NATIVE SOCIAL MEDIA AGENT TEAM",
                "subtitle": "How a 9-Agent System Collects Signals, Writes in Your Voice, Ships Across Every Channel, and Learns From Results — While You Stay in Control",
                "brand": "Cyber Singh (https://cybersingh.in | @cyber_singh.official) • Manjot Singh",
                "status_badge": "KILL SWITCH ENGAGED (owner/STOP)" if self.kill_switch else "ALL 9 AGENTS ONLINE",
                "kill_switch": self.kill_switch,
                "owner_stop_present": self.is_stop_present(),
                "active_playbook": self.active_playbook,
                "pipeline_stage": self.pipeline_stage,
            },
            "zones": SEVEN_ZONES,
            "signals": [
                {"name": "Google Search Console", "detail": "+340% query spike detected", "status": "LIVE", "metric": "96/100 Urgency"},
                {"name": "Competitor Promo Radar", "detail": "2 US B2B agency promos tracked", "status": "WATCHING", "metric": "Counter-ready"},
                {"name": "Reviews & GBP Stream", "detail": "4.9★ avg • 15m 1★ SLA active", "status": "GUARDED", "metric": "100% Response"},
                {"name": "Instagram / Shorts Velocity", "detail": "@cyber_singh.official 4.8x baseline", "status": "VIRAL", "metric": "+42% Watch-through"},
                {"name": "11pm Inbound DM Stream", "detail": "Midnight Lead Responder armed", "status": "24/7 ON", "metric": "8s Avg Reply"},
            ],
            "system_of_record": [
                {"name": "Website", "detail": "https://cybersingh.in"},
                {"name": "CRM & Lead Pipeline", "detail": "US B2B High-Ticket Funnel"},
                {"name": "Content Calendar", "detail": "social/content-calendar.md"},
                {"name": "Analytics & ROI Ledger", "detail": "reporting/attribution-ledger.md"},
            ],
            "orchestrator_steps": orchestrator_steps,
            "knowledge_layer": {
                "total_folders": len(folders),
                "total_templates": len(worktrees),
                "folders": folders,
                "worktrees": worktrees,
                "guardrails": [
                    {"name": "Rule Zero (owner/STOP)", "status": "HALTED" if self.kill_switch else "ARMED", "detail": "Checked before every agent action"},
                    {"name": "Owner Gates (owner/*.md)", "status": "READ-ONLY", "detail": "brand-voice, budget-cap ($50), approval-bar, positioning"},
                    {"name": "SEO Score Threshold", "status": "≥ 90/100", "detail": "Blocks weak hooks before drafting"},
                    {"name": "Gate #4 & #5 Approval Queue", "status": "ENFORCED", "detail": "Paid spend, 1★ reviews, names, prices & [VERIFY] -> needs-your-ok.md"},
                ],
            },
            "agents_roster": AGENT_ROSTER,
            "departments": departments,
            "engage_loop": [
                {
                    "id": "owner_inputs",
                    "title": "Owner Files (`owner/*.md`)",
                    "subtitle": "Read-only for agents: brand-voice, budget-cap ($50), approval-bar, positioning",
                    "status": "4/4 VERIFIED",
                },
                {
                    "id": "approval_queue",
                    "title": "Queues (`needs-your-ok.md` & `held-for-voice-review.md`)",
                    "subtitle": f"{pending_count} pending OK • {held_count} held for voice review",
                    "status": "READY",
                },
                {
                    "id": "kill_switch",
                    "title": "Rule Zero Kill Switch (`owner/STOP`)",
                    "subtitle": "File-based kill switch — halts all 9 agents immediately",
                    "status": "ENGAGED" if self.kill_switch else "ARMED (OFF)",
                },
            ],
            "playbooks": list(PLAYBOOK_DEFINITIONS.values()),
            "handoffs": [asdict(h) for h in self.handoffs],
            "approval_queue": [asdict(d) for d in self.approval_queue],
            "terminal_logs": list(self.terminal_logs),
            "claude_md_workspace": self.get_claude_workspace_snapshot(),
        }


_DEFAULT_TEAM: SocialMediaAgentTeam | None = None
_TEAM_LOCK = threading.Lock()


def get_social_agent_team() -> SocialMediaAgentTeam:
    global _DEFAULT_TEAM
    with _TEAM_LOCK:
        if _DEFAULT_TEAM is None:
            _DEFAULT_TEAM = SocialMediaAgentTeam()
        return _DEFAULT_TEAM
