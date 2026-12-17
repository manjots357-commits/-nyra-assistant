"""
Brand OS File System — 8 Worktree Folders & 27 Markdown Templates (`data/brand_os/`).

Auto-initializes and manages the complete 27-file markdown Brand OS across 8 folders
personalized for Manjot Singh (`Cyber Singh` — https://cybersingh.in, @cyber_singh.official,
YouTube @cybersinghai, and his US B2B AI & Web Agency):

1. /brand-brain (4 files):
   - CLAUDE.md
   - voice-guide.md
   - positioning.md
   - owner-inputs.md
2. /signals-seo (4 files):
   - keyword-targets.md
   - competitor-watch.md
   - search-queries.md
   - trend-radar.md
3. /content (4 files):
   - hook-bank.md
   - script-templates.md
   - editorial-calendar.md
   - seo-checklist.md
4. /creative (4 files):
   - visual-spec.md
   - video-prompts.md
   - carousel-layout.md
   - ad-creative-brief.md
5. /social (3 files):
   - channel-playbook.md
   - repurpose-matrix.md
   - posting-schedule.md
6. /reputation (3 files):
   - faq-library.md
   - review-response-guide.md
   - escalation-rules.md
7. /conversation (3 files):
   - dm-flows.md
   - midnight-lead-responder.md
   - qualification-rubric.md
8. /reporting (2 files):
   - weekly-roi-scorecard.md
   - attribution-log.md
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from app.core.config import settings
from app.core.logging_setup import get_logger

logger = get_logger("agents.brand_os")

BRAND_OS_ROOT: Path = settings.data_dir / "brand_os"

WORKTREE_FOLDERS: list[dict[str, Any]] = [
    {
        "folder": "brand-brain",
        "label": "/brand-brain",
        "description": "Master agent rules, creator voice guide, positioning & owner inputs",
        "files": [
            "brand-brain/CLAUDE.md",
            "brand-brain/voice-guide.md",
            "brand-brain/positioning.md",
            "brand-brain/owner-inputs.md",
        ],
    },
    {
        "folder": "signals-seo",
        "label": "/signals-seo",
        "description": "GSC search queries, Semrush keyword targets, competitor watch & trend radar",
        "files": [
            "signals-seo/keyword-targets.md",
            "signals-seo/competitor-watch.md",
            "signals-seo/search-queries.md",
            "signals-seo/trend-radar.md",
        ],
    },
    {
        "folder": "content",
        "label": "/content",
        "description": "Viral hook bank, 30s Reel scripts, editorial calendar & SEO checklist",
        "files": [
            "content/hook-bank.md",
            "content/script-templates.md",
            "content/editorial-calendar.md",
            "content/seo-checklist.md",
        ],
    },
    {
        "folder": "creative",
        "label": "/creative",
        "description": "Visual spec, Midjourney/Runway video prompts, carousel layout & ad briefs",
        "files": [
            "creative/visual-spec.md",
            "creative/video-prompts.md",
            "creative/carousel-layout.md",
            "creative/ad-creative-brief.md",
        ],
    },
    {
        "folder": "social",
        "label": "/social",
        "description": "6-channel playbook, viral repurpose matrix & optimal posting schedule",
        "files": [
            "social/channel-playbook.md",
            "social/repurpose-matrix.md",
            "social/posting-schedule.md",
        ],
    },
    {
        "folder": "reputation",
        "label": "/reputation",
        "description": "FAQ library, 1-star review defense guide & human escalation rules",
        "files": [
            "reputation/faq-library.md",
            "reputation/review-response-guide.md",
            "reputation/escalation-rules.md",
        ],
    },
    {
        "folder": "conversation",
        "label": "/conversation",
        "description": "ManyChat DM flows, 11pm/midnight lead responder & B2B qualification rubric",
        "files": [
            "conversation/dm-flows.md",
            "conversation/midnight-lead-responder.md",
            "conversation/qualification-rubric.md",
        ],
    },
    {
        "folder": "reporting",
        "label": "/reporting",
        "description": "Weekly ROI scorecard & multi-touch conversion attribution log",
        "files": [
            "reporting/weekly-roi-scorecard.md",
            "reporting/attribution-log.md",
        ],
    },
]


DEFAULT_BRAND_OS_TEMPLATES: dict[str, str] = {
    # =========================================================================
    # 1. /brand-brain (4 files)
    # =========================================================================
    "brand-brain/CLAUDE.md": """# CLAUDE.md — Master Agent Rules (AI Native Social Media Agent Team)

## System Architecture
- **9 Agents**: 1 Central Orchestrator (`Agent 0`) + 8 Department Agents (`Search Visibility`, `Market Radar`, `Content Engine`, `Creative Studio`, `Publishing & Social`, `Reviews & Reputation`, `Leads & Conversations`, `Results & ROI`).
- **Owner**: Manjot Singh (`Cyber Singh` — `https://cybersingh.in`, Instagram `@cyber_singh.official`, YouTube `@cybersinghai`).
- **Operating Principle**: Every agent reads from `/brand_os` before drafting. Zero generic AI fluff. Zero unapproved external spend.
- **Safety Gate**: Respect `kill_switch`, `budget_cap`, `voice_check >= 90%`, and `approval_bar` on every run.
""",

    "brand-brain/voice-guide.md": """# Brand Voice Guide — Cyber Singh & Manjot Singh B2B Agency

## Core Voice Directive
> "Warm, confident, no hard sell, sci-fi cinematic creator voice. Routine posts can ship without me. Flagship episodes, paid boosts, and 1-star review replies wait for my 1-click OK."

## Tone Rules
- **Warm & Direct**: Speak like a builder showing real architecture, never a pushy salesperson.
- **No Hard Sell**: Never use fake urgency ("BUY NOW!", "LIMITED SLOTS!!"). Let live demos and ROI speak.
- **Bilingual Authenticity**: Crisp English for US B2B founders & LinkedIn; natural Punjabi/Hinglish warmth (`ਹਾਂਜੀ ਮਨਜੋਤ ਜੀ`) for creator community touchpoints.
- **Banned Phrases**: "In today's fast-paced digital world", "Unlock your potential", "Game-changer", "Delve into".
""",

    "brand-brain/positioning.md": """# Brand Positioning — Cyber Singh Universe & US B2B AI Agency

## Dual-Engine Positioning
1. **Cyber Singh Sci-Fi Creator Brand (`@cyber_singh.official` / `@cybersinghai`)**:
   - India's premier futuristic Sikh sci-fi AI storytelling universe & neural desktop HUD ecosystem (`Cyber`).
2. **Manjot Singh US B2B Web & AI Automation Agency (`https://cybersingh.in`)**:
   - High-converting websites, autonomous AI social media agent teams, and 24/7 lead capture systems for US service businesses and high-growth creators.
""",

    "brand-brain/owner-inputs.md": """# Owner Inputs & Guardrails — Manjot Singh

## Active Configuration
- **Voice Profile**: Warm, confident, no hard sell, sci-fi cinematic creator voice
- **Daily API & Boost Budget Cap**: `$50.00 / day` (Auto-pause if exceeded)
- **Approval Bar**:
  - Routine educational & repurposed posts: Auto-scheduled when `voice_check == PASSED` and `seo_score >= 88`
  - Flagship Cyber Singh episodes, 1-star review responses, and ad spend: Require **1-Click Human Approval**
- **Emergency Kill Switch**: Instant halt of all outbound publishing & auto-responders
""",

    # =========================================================================
    # 2. /signals-seo (4 files)
    # =========================================================================
    "signals-seo/keyword-targets.md": """# SEO Keyword Targets — Cyber Singh & AI Automation

## Primary High-Intent Clusters
1. `AI social media agent team` (Vol: 14.2K, KD: 28, Intent: Commercial)
2. `custom AI voice assistant Windows` (Vol: 8.9K, KD: 22, Intent: Informational/Product)
3. `high converting website design US service business` (Vol: 6.4K, KD: 34, Intent: Transactional)
4. `Cyber Singh AI series` (Vol: 19.5K, KD: 11, Intent: Branded Navigational)
""",

    "signals-seo/competitor-watch.md": """# Competitor Watch & Counter-Positioning

## Monitored Signals
- **Generic Web Agencies**: Pushing slow 6-week WordPress builds with zero AI automation.
- **Counter-Angle**: Show how `cybersingh.in` ships an AI-native site + 24/7 DM lead responder in 7 days with live telemetry.
- **Promo Alert Rule**: When a rival drops a discount promo, never compete on price—publish an authority breakdown showing superior conversion architecture.
""",

    "signals-seo/search-queries.md": """# Live GSC Search Queries & Rising Questions

## Top Rising Queries (Last 7 Days)
- `"how to build an AI agent team for social media"` (+142% WoW)
- `"best AI automation for Instagram DMs and leads"` (+88% WoW)
- `"is retinol worth it"` / `"ingredient & product science breakdowns"` (High-velocity consumer search template)
- `"Cyber Singh Cyber HUD setup"` (+64% WoW)
""",

    "signals-seo/trend-radar.md": """# Trend Radar — Cross-Platform Velocity

## Active Spikes
- **Instagram Reels & YouTube Shorts**: 30-second split-screen architecture walkthroughs (`Hook -> Live Terminal -> Result`) averaging 4.2x saves.
- **LinkedIn**: Multi-agent workflow diagrams (`CLAUDE.md` + markdown worktree breakdowns) driving 38% higher founder DM inquiries.
""",

    # =========================================================================
    # 3. /content (4 files)
    # =========================================================================
    "content/hook-bank.md": """# Proven Viral Hook Bank — Reels, Shorts, LinkedIn & X

## Scroll-Stopper Hooks
1. **"Most creators spend 4 hours a day on social media. I built a 9-agent AI team that runs mine from 27 markdown files."**
2. **"Search demand for `{topic}` just spiked 40% this week—here is the 30-second breakdown nobody is telling you."**
3. **"At 11:14 PM last night, a qualified US client DM'd while I was asleep. Here is how Cyber's Conversation Agent booked the call in 18 seconds."**
4. **"Stop hiring 5 disconnected freelancers when one unified Brand OS can brief, draft, design, and schedule in your exact voice."**
""",

    "content/script-templates.md": """# 30s Reel & YouTube Short Script Templates

## The 3-Beat Authority Script (0:00 - 0:30)
- **[0:00 - 0:04] HOOK**: Direct visual + contrarian truth from `hook-bank.md`.
- **[0:04 - 0:22] PROOF / ARCHITECTURE**: Show the real system in motion (`01 Signals -> 03 Orchestrator -> 05 Departments`) solving `{topic}` with zero fluff.
- **[0:22 - 0:30] SOFT CTA**: "Comment `AGENT` or visit `cybersingh.in` and I'll send you the exact blueprint."
""",

    "content/editorial-calendar.md": """# 7-Day Multi-Channel Editorial Calendar

## Weekly Cadence
- **Monday**: Market Radar + Trend Spike Reel (`@cyber_singh.official` & YouTube Shorts)
- **Tuesday**: Deep-Dive Architecture Carousel (`LinkedIn` & `Instagram`)
- **Wednesday**: Flagship Cyber Singh Episode / Cyber Live Demo (`YouTube` & `X`)
- **Thursday**: US B2B Case Study & Conversion Breakdown (`LinkedIn` & `Facebook`)
- **Friday**: Community Q&A + Behind-the-Scenes Visual Spec (`Stories` & `Reels`)
- **Saturday**: Viral Post Repurpose Pack across all 6 channels
- **Sunday**: Weekly ROI Scorecard & Next Week Brief (`Orchestrator` auto-fill)
""",

    "content/seo-checklist.md": """# Pre-Publish SEO & Brand Voice Checklist

## Automated Gate (`seo_score` & `voice_check`)
- [x] Primary keyword in first 90 characters of hook/caption
- [x] Zero hard-sell phrases (`voice-guide.md` compliance >= 95%)
- [x] Canonical link or DM trigger (`cybersingh.in` / `@cyber_singh.official`) included
- [x] Alt-text and platform-native aspect ratio (`9:16` Reels, `4:5` LinkedIn/IG Carousel) verified
""",

    # =========================================================================
    # 4. /creative (4 files)
    # =========================================================================
    "creative/visual-spec.md": """# Visual Spec — Cyber Singh Holographic & Enterprise Aesthetic

## Color & Lighting Palette
- **Obsidian Space Base**: `#050811` to `#0a101d`
- **Holographic Cyan**: `#00f0ff` (Cyber Core & Telemetry)
- **Orchestrator Amber**: `#f59e0b` (Active Agent Handoffs & Playbook Triggers)
- **Signal Emerald**: `#10b981` (Approved & Live Status)

## Typography & Layout
- Clean technical monospace (`JetBrains Mono`) paired with bold geometric sans (`Inter` / `Orbitron`).
""",

    "creative/video-prompts.md": """# AI Video & Voiceover Prompts (Runway Gen-3 / Midjourney / ElevenLabs)

## Standard Visual Prompt Template
> "Cinematic 4K studio shot, Cyber Singh futuristic Sikh AI architect in dark obsidian workspace, glowing cyan and amber holographic multi-agent command board floating in air, shallow depth of field, Unreal Engine 5 fidelity, --ar 9:16 --v 6.1"

## Voiceover Spec
- Warm, composed, authoritative pacing (145 WPM) with subtle deep-tech room ambience.
""",

    "creative/carousel-layout.md": """# High-Retention Carousel Layout (Instagram & LinkedIn)

## 7-Slide Blueprint
- **Slide 1**: Bold Hook + Visual Architecture Teaser
- **Slide 2**: The Broken Old Way (Manual chaos, missed 11pm leads)
- **Slide 3**: Zone 1-3 (Signals + System of Record + Orchestrator)
- **Slide 4**: Zone 4 (The 27-File Brand OS Knowledge Layer)
- **Slide 5**: Zone 5 (The 8 Specialized Department Agents)
- **Slide 6**: Real Telemetry & ROI Proof (`seo_score: 94`, `voice_check: passed`)
- **Slide 7**: Soft CTA -> `cybersingh.in` / `@cyber_singh.official`
""",

    "creative/ad-creative-brief.md": """# Paid Boost & Ad Creative Fatigue Brief

## Creative Refresh Protocol (`ad_creative_fatigues`)
When CTR drops below `1.4%` or frequency exceeds `2.8`:
1. **Angle A (Founder Time-Save)**: "How I reclaimed 22 hours/week with a markdown-driven AI content team."
2. **Angle B (Revenue Capture)**: "Why 68% of B2B leads go cold after 9 PM—and the agent that replies in 15 seconds."
3. **Angle C (Visual Spectacle)**: Cyber Singh cinematic sci-fi hook transitioning into live Cyber dashboard proof.
""",

    # =========================================================================
    # 5. /social (3 files)
    # =========================================================================
    "social/channel-playbook.md": """# 6-Channel Playbook — Cyber Singh & Manjot Singh

## Connected Destinations
1. **Instagram (`https://www.instagram.com/cyber_singh.official/`)**: 9:16 Reels, 7-slide Carousels, ManyChat `AGENT` keyword automation.
2. **YouTube (`https://www.youtube.com/@cybersinghai`)**: Shorts + Full 4K Cyber Singh Episodes & AI tutorials.
3. **LinkedIn (`https://www.linkedin.com/in/cyber-singh-ai`)**: B2B founder authority posts & enterprise multi-agent case studies.
4. **Facebook (`https://www.facebook.com/`)**: Cross-posted Reels + community shareable stories.
5. **X / Twitter (`https://x.com/cybersingh_`)**: Punchy thread breakdowns & live build logs.
6. **Official Website (`https://cybersingh.in`)**: Canonical blog embeds, portfolio showcase & lead capture funnel.
""",

    "social/repurpose-matrix.md": """# Viral Post 1-to-6 Repurpose Matrix

## When a Post Crosses 2.5x Baseline Velocity (`post_goes_viral`)
- **Source Reel/Short** -> Automatically sliced into:
  1. **LinkedIn Authority Text + Architecture Diagram**
  2. **X 5-Tweet Technical Thread**
  3. **Instagram 7-Slide Saveable Carousel**
  4. **YouTube Community Poll + Short Follow-up**
  5. **Facebook Native Reel**
  6. **`cybersingh.in` SEO Article Embed**
""",

    "social/posting-schedule.md": """# Optimal Global Posting Schedule (IST & US EST)

## High-Engagement Windows
- **Morning Slot (09:00 IST / 23:30 EST)**: India Creator Peak + US West Coast Evening
- **Evening Slot (19:30 IST / 10:00 EST)**: Dual Peak — India Prime Time + US East Coast B2B Morning
- **Late Slot (23:00 IST / 13:30 EST)**: US B2B Mid-Day Decision Window
""",

    # =========================================================================
    # 6. /reputation (3 files)
    # =========================================================================
    "reputation/faq-library.md": """# Verified FAQ Library — Cyber Singh & B2B Services

## Frequently Asked Questions
- **Q: What is Cyber Singh?**
  A: Cyber Singh (`https://cybersingh.in`) is Manjot Singh's flagship sci-fi AI creator universe and custom AI automation studio.
- **Q: Do you build custom high-converting websites and AI agents for US businesses?**
  A: Yes—we design fast, conversion-engineered web platforms with integrated 24/7 AI lead & content agents.
- **Q: Does the AI post without human oversight?**
  A: Routine posts follow strict Brand OS markdown guardrails, while flagship launches and sensitive replies require 1-click owner approval.
""",

    "reputation/review-response-guide.md": """# Review Response & 1-Star Defense Guide

## Protocol for Critical or 1-Star Reviews (`one_star_review_lands`)
1. **Never Argue Publicly**: Respond within 15 minutes with calm, warm accountability.
2. **Acknowledge & Move to Direct Resolution**: Validate their frustration, reference the exact support ticket/timeline, and offer an immediate direct call or fix.
3. **Mandatory Human Gate**: Every 1-star or 2-star response is drafted by `Reviews & Reputation` and held in the **Approval Queue** for Manjot Singh's 1-click sign-off.
""",

    "reputation/escalation-rules.md": """# Human Escalation Rules ("What Interrupts The Loop")

## Immediate Escalation Triggers
- Any 1-star or 2-star public review on Google, Trustpilot, or Facebook.
- Enterprise B2B lead requesting custom scope `> $5,000`.
- Paid ad boost or API spend approaching daily `$50.00` budget cap.
- Competitor launching a direct comparative campaign.
""",

    # =========================================================================
    # 7. /conversation (3 files)
    # =========================================================================
    "conversation/dm-flows.md": """# ManyChat & Multi-Channel DM Flows

## Keyword Triggers (`@cyber_singh.official` & LinkedIn)
- **Trigger `AGENT` or `Cyber`**:
  - Instant Reply: *"Hey! Appreciate you watching. Here's the full 9-Agent Brand OS breakdown on `https://cybersingh.in`. Are you building for a creator brand or a B2B business?"*
- **Trigger `WEBSITE` or `SCALE`**:
  - Instant Reply: *"Glad you reached out! I'd love to see what you're building. Share your current site URL and main goal, and I'll record a custom 2-minute teardown for you."*
""",

    "conversation/midnight-lead-responder.md": """# 11pm / Midnight Lead Responder Protocol (`dm_or_lead_at_11pm`)

## After-Hours B2B & Creator Lead Capture
When a lead messages between `22:00` and `07:00`:
1. **Respond in < 20 Seconds**: Warm, natural voice (never robotic "Our office is closed").
2. **Deliver Immediate Value**: Answer their question using `reputation/faq-library.md` and share the `https://cybersingh.in` portfolio link.
3. **Qualify & Log to CRM**: Capture their website/niche, log a `HOT LEAD` card in the System of Record, and queue a morning summary for Manjot Singh.
""",

    "conversation/qualification-rubric.md": """# B2B Lead Qualification Rubric (0 - 100 Score)

## Scoring Criteria
- **Clear Business / Creator Domain (`+30 pts`)**: Active business or growing creator channel.
- **Urgency / Pain Point (`+30 pts`)**: Needs website conversion lift, content velocity, or DM automation within 30 days.
- **Budget Fit (`+25 pts`)**: Aligned with custom B2B build or retainer.
- **Engagement Signal (`+15 pts`)**: Replied to Reel/Post or visited `cybersingh.in`.
- **Score >= 75**: Flag as `HOT LEAD` and notify owner.
""",

    # =========================================================================
    # 8. /reporting (2 files)
    # =========================================================================
    "reporting/weekly-roi-scorecard.md": """# Weekly ROI & Loop Performance Scorecard

## Current 7-Day Telemetry (`Results & ROI`)
- **Total Organic Reach**: `148,400` (+38% WoW across IG, YouTube, LinkedIn)
- **Average SEO Score**: `93 / 100`
- **Brand Voice Compliance**: `97.4%` (`voice_check: PASSED`)
- **Inbound Qualified Leads Logged**: `19` (`7` captured after 10 PM via Midnight Responder)
- **Daily Budget Utilization**: `$4.20 / $50.00` cap
""",

    "reporting/attribution-log.md": """# Multi-Touch Conversion Attribution Log

## Recent Attributed Wins
1. **US B2B SaaS Founder (`$4,500` Web + AI Agent Package)** -> First touch: LinkedIn Architecture Post -> Second touch: `cybersingh.in` portfolio -> Closed via 11:20 PM DM flow.
2. **Creator Studio Retainer** -> First touch: `@cyber_singh.official` 30s Reel (`hook-bank.md #1`) -> Triggered `AGENT` DM keyword -> Booked discovery call.
""",
}


class BrandOSStore:
    """Manages the 8 worktree folders and 27 markdown files inside `data/brand_os/`."""

    def __init__(self, base_dir: Path | None = None, root_dir: Path | None = None) -> None:
        chosen = base_dir if base_dir is not None else root_dir
        self.base_dir = Path(chosen) if chosen is not None else BRAND_OS_ROOT
        self._initialized = False
        self._cached_worktrees: list[dict[str, Any]] | None = None
        self.ensure_initialized()

    def ensure_initialized(self) -> None:
        """Creates all 8 worktree folders and 27 default markdown files if missing."""
        if self._initialized and self.base_dir.exists():
            return
        self.base_dir.mkdir(parents=True, exist_ok=True)
        for rel_path, default_content in DEFAULT_BRAND_OS_TEMPLATES.items():
            full_path = self.base_dir / rel_path
            full_path.parent.mkdir(parents=True, exist_ok=True)
            if not full_path.exists():
                full_path.write_text(default_content.strip() + "\n", encoding="utf-8")
                logger.info("Initialized Brand OS template: %s", rel_path)
        self._initialized = True
        self._cached_worktrees = None

    def list_folders(self) -> list[dict[str, Any]]:
        """Returns the 8 structured worktree folders with their file counts and file metadata."""
        self.ensure_initialized()
        all_files = {item["path"]: item for item in self.list_worktrees()}
        folders: list[dict[str, Any]] = []
        for f_spec in WORKTREE_FOLDERS:
            folder_files = [all_files[p] for p in f_spec["files"] if p in all_files]
            folders.append({
                "folder": f_spec["folder"],
                "label": f_spec["label"],
                "description": f_spec["description"],
                "file_count": len(folder_files),
                "files": folder_files,
            })
        return folders

    def list_worktrees(self) -> list[dict[str, Any]]:
        """Returns metadata and content for all 27 Brand OS markdown templates."""
        self.ensure_initialized()
        if self._cached_worktrees is not None:
            return self._cached_worktrees
        items: list[dict[str, Any]] = []
        for rel_path in DEFAULT_BRAND_OS_TEMPLATES:
            full_path = self.base_dir / rel_path
            content = full_path.read_text(encoding="utf-8") if full_path.exists() else ""
            lines = content.splitlines()
            title = lines[0].lstrip("# ").strip() if lines else Path(rel_path).name
            items.append({
                "path": rel_path,
                "name": Path(rel_path).name,
                "folder": Path(rel_path).parent.name,
                "title": title,
                "size_bytes": len(content.encode("utf-8")),
                "lines": len(lines),
                "preview": content[:260].strip(),
                "content": content,
            })
        self._cached_worktrees = items
        return items

    def read_worktree(self, rel_path: str) -> str:
        """Read a specific markdown template from `data/brand_os/`."""
        self.ensure_initialized()
        clean = rel_path.replace("\\", "/").lstrip("/")
        if clean not in DEFAULT_BRAND_OS_TEMPLATES:
            raise ValueError(f"Unknown Brand OS template: {rel_path}")
        full_path = self.base_dir / clean
        return full_path.read_text(encoding="utf-8")

    def write_worktree(self, rel_path: str, content: str) -> dict[str, Any]:
        """Update a specific markdown template in `data/brand_os/`."""
        self.ensure_initialized()
        clean = rel_path.replace("\\", "/").lstrip("/")
        if clean not in DEFAULT_BRAND_OS_TEMPLATES:
            raise ValueError(f"Unknown Brand OS template: {rel_path}")
        full_path = self.base_dir / clean
        full_path.write_text((content or "").strip() + "\n", encoding="utf-8")
        self._cached_worktrees = None
        return {
            "path": clean,
            "size_bytes": len(content.encode("utf-8")),
            "ok": True,
        }

    def combined_context(self, folders: list[str] | None = None) -> str:
        """Returns a combined markdown prompt context across selected or all 27 Brand OS files."""
        self.ensure_initialized()
        sections = []
        for rel_path in DEFAULT_BRAND_OS_TEMPLATES:
            folder_name = Path(rel_path).parent.name
            if folders and folder_name not in folders:
                continue
            text = self.read_worktree(rel_path)
            sections.append(f"--- BRAND OS: {rel_path} ---\n{text}")
        return "\n\n".join(sections)


_DEFAULT_OS_STORE: BrandOSStore | None = None


def get_brand_os_store() -> BrandOSStore:
    global _DEFAULT_OS_STORE
    if _DEFAULT_OS_STORE is None:
        _DEFAULT_OS_STORE = BrandOSStore()
    return _DEFAULT_OS_STORE
