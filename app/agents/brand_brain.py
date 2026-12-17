"""
Brand Brain File System (Markdown-Backed Brand OS).

Manages the 5 canonical markdown worktrees inside `data/brand_brain/` for
Cyber Singh (https://cybersingh.in, @cyber_singh.official) and Manjot Singh's
US B2B Digital & AI Agency:
1. brand-brain/voice-guide.md
2. content/hook-bank.md
3. social/channel-playbook.md
4. creative/visual-spec.md
5. reputation/faq-library.md
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from app.core.config import settings
from app.core.logging_setup import get_logger

logger = get_logger("agents.brand_brain")

BRAND_BRAIN_ROOT: Path = settings.data_dir / "brand_brain"

DEFAULT_BRAND_BRAIN_FILES: dict[str, str] = {
    "brand-brain/voice-guide.md": """# Brand Voice & Tone Guide — Cyber Singh & Manjot Singh B2B Agency

## Core Identity
- **Creator & Founder**: Manjot Singh
- **Flagship Universe**: Cyber Singh (`https://cybersingh.in` | Instagram `@cyber_singh.official` | YouTube `@cybersinghai`)
- **B2B Agency Focus**: High-converting AI automation, web platforms, and social growth engines for US service businesses & creators.

## Voice Principles
> "Warm, confident, no hard sell, sci-fi cinematic creator voice. Routine posts can ship without me."

1. **Warm & Direct**: Speak like a trusted founder and creative director talking 1-on-1. Zero corporate jargon.
2. **Confident Authority**: Show the work, telemetry, and real results rather than hyping or begging for clicks.
3. **No Hard Sell**: Educate, entertain, and demonstrate value first. Let the system architecture and storytelling pull leads naturally.
4. **Cinematic Sci-Fi Edge**: For Cyber Singh content, blend Punjabi roots with futuristic cyberpunk aesthetics, neon cyan HUDs, and deep philosophical AI themes.
5. **Autonomy Rule**: Routine educational reels, carousels, and SEO threads with voice_check >= 92% can auto-schedule; flagship launches and competitor counter-moves route to the 1-click Approval Gate.
""",
    "content/hook-bank.md": """# Proven Viral Hook Bank — Reels, Shorts, LinkedIn & X

## 1. Instagram Reels & YouTube Shorts (30s High-Retention Hooks)
- "Most businesses lose 60% of leads after 9 PM—here is the 3-agent loop that replies in 4 seconds."
- "I replaced 6 manual marketing tabs with one local AI command board. Watch it run live."
- "Episode [N] of Cyber Singh took 40 hours to render—here is the 15-second shot that changed the entire storyline."
- "Stop writing generic prompts. Give your agent a 5-file Brand Brain and watch what happens."
- "If your website doesn't book appointments while you sleep, it's a digital brochure, not a funnel."

## 2. LinkedIn B2B Authority Hooks
- "We audited 42 US service websites last month. 38 of them had the exact same lead-leak in their mobile checkout."
- "An AI agent without a system of record is just an expensive random text generator. Here is the 6-layer architecture we deploy:"
- "Why we moved our entire content pipeline to markdown worktrees + human-in-the-loop approval gates."

## 3. X / Twitter Punchy Threads
- "62 micro-agents. 5 markdown files. 1 approval button. Here's the exact social media engine running on my laptop:"
- "Cyber Singh Universe update: New holographic HUD + autonomous voice pipeline is live."
""",
    "social/channel-playbook.md": """# Multi-Channel Formatting & Publishing Playbook

## 1. Instagram (`@cyber_singh.official`)
- **Format**: 9:16 Vertical Reels (25–35 seconds) + 5-slide Dark Cyber Carousels.
- **Caption Structure**:
  - Line 1: High-contrast scroll-stopper hook (< 65 chars).
  - Body: 3 bulleted takeaways with clean spacing.
  - CTA: "Comment 'CYBER' or 'SYSTEM' and our DM agent will send the architecture blueprint."
  - Hashtags: `#CyberSingh #AINative #CreatorEconomy #MarketingAutomation #SciFiUniverse`

## 2. YouTube (`@cybersinghai`)
- **Format**: Shorts (60s max, fast 1.5s visual cuts) & Main Episodes (4K 24fps cinematic storytelling).
- **SEO Rules**: Title under 58 characters, front-loaded primary keyword, pinned comment linking to `https://cybersingh.in`.

## 3. LinkedIn (`cyber-singh-ai`)
- **Format**: Architecture diagrams + founder breakdown posts.
- **Rules**: Hook in first 2 lines, short 1-sentence paragraphs, zero external links in main body (put link in first comment).

## 4. X / Twitter (`@cybersinghai`) & Facebook (`cybersinghai`)
- **Format**: Visual system snapshots, crisp 4-tweet breakdowns, native video clips.
""",
    "creative/visual-spec.md": """# Creative Studio Visual Specification — Cyberpunk & Enterprise Dark UI

## Color Palette & Atmosphere
- **Primary Void**: `#06080d` to `#0c111d` (Deep obsidian carbon)
- **Accent Signals**:
  - Amber Gold (`#f59e0b`) — Orchestrator & Active Loop highlights
  - Emerald Neon (`#10b981`) — Running / Verified / Passed badges
  - Electric Cyan (`#00f0ff`) — Cyber Core & Holographic telemetry
- **Typography**: JetBrains Mono for terminal/telemetry badges; Inter / Plus Jakarta Sans for clean enterprise headers.

## Generative AI Prompts (Midjourney v6 / Runway Gen-3 / Canva)
- **Reel Thumbnail Prompt**: `"Cinematic futuristic Sikh AI warrior standing in a dark holographic command center, glowing cyan and amber data streams, ultra-detailed 8k, Unreal Engine 5 render, volumetric lighting --ar 9:16 --v 6.0"`
- **B2B Architecture Card**: `"Isometric dark glassmorphic node diagram showing 8 autonomous AI departments connected to a central orchestrator spine, amber and emerald status LEDs, clean vector UI --ar 16:9"`
""",
    "reputation/faq-library.md": """# Reputation & Midnight DM Auto-Reply Library

## 1. Midnight DM Lead Capture (US B2B & Creator Inquiries)
- **Trigger**: User DMs asking about pricing, website build, or AI automation after hours.
- **Draft Reply**:
  "Hey! Appreciate you reaching out to Manjot & the Cyber Singh team. Just caught your message—are you looking to automate your social/lead pipeline or build a custom high-converting site? Drop your URL here and Manjot will send over a custom 2-minute teardown first thing in the morning!"

## 2. Keyword Comment Auto-DM ("CYBER" / "SYSTEM")
- **Trigger**: Comment contains `CYBER`, `SYSTEM`, or `AGENT`.
- **Draft Reply**:
  "Sent! Check your DMs—just dropped the full AI Native Social Media Agent architecture + `cybersingh.in` resource link for you."

## 3. Episode & Lore Questions
- **Trigger**: "When is the next Cyber Singh episode dropping?"
- **Draft Reply**:
  "Episode prep is running in the studio right now! Follow `@cyber_singh.official` and check `https://cybersingh.in` for early scene drops."
""",
}


class BrandBrainStore:
    """Manages the markdown-backed Brand Brain files on disk."""

    def __init__(self, base_dir: Path | None = None, root_dir: Path | None = None) -> None:
        chosen = base_dir if base_dir is not None else root_dir
        self.base_dir = Path(chosen) if chosen is not None else BRAND_BRAIN_ROOT
        self.ensure_initialized()

    def ensure_initialized(self) -> None:
        """Creates default markdown worktrees if they do not exist yet."""
        self.base_dir.mkdir(parents=True, exist_ok=True)
        for rel_path, default_content in DEFAULT_BRAND_BRAIN_FILES.items():
            full_path = self.base_dir / rel_path
            full_path.parent.mkdir(parents=True, exist_ok=True)
            if not full_path.exists():
                full_path.write_text(default_content.strip() + "\n", encoding="utf-8")
                logger.info("Initialized Brand Brain worktree: %s", rel_path)

    def list_worktrees(self) -> list[dict[str, Any]]:
        """Returns metadata and content for all 5 Brand Brain markdown worktrees."""
        self.ensure_initialized()
        items: list[dict[str, Any]] = []
        for rel_path in DEFAULT_BRAND_BRAIN_FILES:
            full_path = self.base_dir / rel_path
            content = full_path.read_text(encoding="utf-8") if full_path.exists() else ""
            items.append({
                "path": rel_path,
                "name": Path(rel_path).name,
                "folder": Path(rel_path).parent.name,
                "size_bytes": len(content.encode("utf-8")),
                "lines": len(content.splitlines()),
                "preview": content[:240].strip(),
                "content": content,
            })
        return items

    def read_worktree(self, rel_path: str) -> str:
        """Read a specific markdown file from the Brand Brain."""
        self.ensure_initialized()
        clean = rel_path.replace("\\", "/").lstrip("/")
        if clean not in DEFAULT_BRAND_BRAIN_FILES:
            raise ValueError(f"Unknown brand brain worktree: {rel_path}")
        full_path = self.base_dir / clean
        return full_path.read_text(encoding="utf-8")

    def write_worktree(self, rel_path: str, content: str) -> dict[str, Any]:
        """Update a specific markdown file in the Brand Brain."""
        self.ensure_initialized()
        clean = rel_path.replace("\\", "/").lstrip("/")
        if clean not in DEFAULT_BRAND_BRAIN_FILES:
            raise ValueError(f"Unknown brand brain worktree: {rel_path}")
        full_path = self.base_dir / clean
        full_path.write_text((content or "").strip() + "\n", encoding="utf-8")
        return {
            "path": clean,
            "size_bytes": len(content.encode("utf-8")),
            "ok": True,
        }

    def combined_context(self) -> str:
        """Returns a combined markdown prompt context of all 5 Brand Brain files."""
        self.ensure_initialized()
        sections = []
        for rel_path in DEFAULT_BRAND_BRAIN_FILES:
            text = self.read_worktree(rel_path)
            sections.append(f"--- WORKTREE: {rel_path} ---\n{text}")
        return "\n\n".join(sections)


_DEFAULT_STORE: BrandBrainStore | None = None


def get_brand_brain_store() -> BrandBrainStore:
    global _DEFAULT_STORE
    if _DEFAULT_STORE is None:
        _DEFAULT_STORE = BrandBrainStore()
    return _DEFAULT_STORE
