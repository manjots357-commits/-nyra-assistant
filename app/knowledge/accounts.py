"""
Phase 26: Connected Accounts and Project Resource Metadata.

Maintains NON-SECRET project identifiers, URLs, channel IDs, social handles,
email-to-service mappings, domain renewal records, and Notion portfolio project registries
for Manjot Singh (Param) & Cyber Singh.

NEVER stores or exposes:
- passwords
- API keys
- access tokens / refresh tokens
- cookies / session secrets
"""
from __future__ import annotations

import re
import webbrowser
from typing import Any

from app.core.config import settings

# Canonical Cyber Singh public web & social destinations
DEFAULT_WEBSITE_URL = "https://cybersingh.in"
DEFAULT_INSTAGRAM_URL = "https://www.instagram.com/cyber_singh.official/"
DEFAULT_INSTAGRAM_CANVA_URL = "https://www.instagram.com/canva_by_mr.writer/"
DEFAULT_YOUTUBE_CHANNEL_ID = "UC_CYBER_SINGH_OFFICIAL"
DEFAULT_YOUTUBE_HANDLE = "@cybersinghai"

_SECRET_PATTERN = re.compile(
    r"(?i)(password|token|api[_-]?key|secret|credential|bearer|cookie|auth)",
)


def redact_secrets(data: Any) -> Any:
    """Recursively redact any key or string matching secret patterns."""
    if isinstance(data, dict):
        cleaned = {}
        for k, v in data.items():
            if _SECRET_PATTERN.search(str(k)):
                cleaned[k] = "[REDACTED]"
            else:
                cleaned[k] = redact_secrets(v)
        return cleaned
    elif isinstance(data, list):
        return [redact_secrets(item) for item in data]
    elif isinstance(data, str):
        if _SECRET_PATTERN.search(data) and ("=" in data or ":" in data):
            return "[REDACTED]"
        return data
    return data


# =====================================================================
# Master Notebook Accounts & Email Registry (Zero Passwords)
# =====================================================================

EMAIL_ACCOUNTS_MAP: dict[str, dict[str, Any]] = {
    "manjots357@gmail.com": {
        "name": "Primary Google & Developer Flow",
        "owner": "Manjot Singh (Param)",
        "role": "Primary master identity for Google ecosystems, cloud, AI engineering and coding",
        "services": [
            "Primary Google Flow",
            "Gemini",
            "Google AI Studio",
            "Antigravity",
            "Android Developer",
            "AWS Account",
            "LinkedIn",
            "GitHub",
            "Behance",
            "Notion",
            "Replit",
        ],
        "replit_projects": ["Heaven Beauty Salon", "Cyber Singh Portfolio"],
        "domain_owned": "cybersingh.in",
    },
    "cybersinghai0506@gmail.com": {
        "name": "Cyber Singh Commercial & Social Flow",
        "alias": "cybersingh0506@gmail.com",
        "owner": "Cyber Singh / Manjot Singh",
        "role": "Commercial client services, creator socials, creator monetization & Vercel deployment",
        "services": [
            "Fiverr",
            "Vercel",
            "Twitter/X",
            "Pinterest",
            "Beacons",
            "PayPal",
            "Replit",
        ],
        "replit_projects": ["Rook Saloon (3D Website Saloon)"],
    },
    "manjot8503@gmail.com": {
        "name": "E-Commerce & Digital Products Flow",
        "owner": "Manjot Singh",
        "role": "E-commerce store, digital downloads, marketplace sales & portfolio mirror",
        "services": [
            "Amazon",
            "Gumroad",
            "Replit",
        ],
        "replit_projects": ["Pending Cyber Portfolio"],
    },
    "cybersingh0517@gmail.com": {
        "name": "Cyber Singh Retail & Cloud Flow",
        "owner": "Cyber Singh",
        "role": "New dedicated Amazon store and commercial supply account",
        "services": [
            "New Amazon Account",
        ],
        "replit_projects": [],
    },
    "dailysmarttips0517@gmail.com": {
        "name": "Daily Smart Tips Media Flow",
        "owner": "Daily Smart Tips / Manjot Singh",
        "role": "Dedicated content channel for smart productivity tips, tech tutorials, and YouTube shorts",
        "services": [
            "New YouTube Account (Daily Smart Tips)",
            "New Dedicated Gmail",
        ],
        "replit_projects": [],
    },
    "Gadgetgurugg95@gmail.com": {
        "name": "Crypto & Web3 Trading Flow",
        "owner": "Manjot Singh",
        "role": "Crypto asset management, exchange operations & digital currency flow",
        "services": [
            "Binance Account",
        ],
        "replit_projects": [],
    },
}

OFFICIAL_DOMAIN: dict[str, str] = {
    "domain": "cybersingh.in",
    "owner": "Manjot Singh (Param)",
    "owner_email": "manjots357@gmail.com",
    "renewal_date": "27 October 2027",
    "status": "Active & Secured",
    "url": DEFAULT_WEBSITE_URL,
    "description": "Official flagship website and AI sci-fi story universe of Cyber Singh",
}

SOCIAL_MEDIA_CHANNELS: dict[str, Any] = {
    "instagram": [
        {
            "handle": "@cyber_singh.official",
            "name": "Cyber Singh Official",
            "url": DEFAULT_INSTAGRAM_URL,
            "purpose": "Futuristic AI sci-fi, cinematic universe, animations, high-tech creator brand",
        },
        {
            "handle": "@canva_by_mr.writer",
            "name": "Canva by Mr. Writer",
            "url": DEFAULT_INSTAGRAM_CANVA_URL,
            "purpose": "Canva design templates, typography, aesthetic quotes, digital writer assets",
        },
    ],
    "youtube": [
        {
            "name": "Param World AI",
            "handle": "@paramworldai",
            "owner": "Manjot Singh (Param)",
            "purpose": "AI engineering, autonomous agent demonstrations, agentic workflows",
        },
        {
            "name": "Cyber Singh",
            "handle": DEFAULT_YOUTUBE_HANDLE,
            "url": f"https://www.youtube.com/{DEFAULT_YOUTUBE_HANDLE}",
            "purpose": "Sci-fi universe, AI superhero cinematic episodes, 3D animations",
        },
        {
            "name": "Daily Smart Tips",
            "email": "dailysmarttips0517@gmail.com",
            "purpose": "Daily smart phone tips, digital productivity, AI quick tricks",
        },
    ],
    "facebook": {
        "personal_account": "Manjot Singh Personal Profile",
        "pages": [
            "Cyber Singh Official Page",
            "Digital Creator / Business Agency Page",
        ],
        "url": "https://facebook.com/cybersinghai",
        "purpose": "Brand community, creator updates and client networking",
    },
    "promptbase": {
        "name": "PromptBase AI Marketplace",
        "email": "cybersinghai0506@gmail.com",
        "purpose": "AI prompt engineering, midjourney/cinematic prompts, digital store",
    },
    "tradingview": {
        "name": "TradingView",
        "email": "Gadgetgurugg95@gmail.com",
        "purpose": "Algorithmic charting, technical market indicators and analysis",
    },
    "entertainment": {
        "services": ["JioTV", "Streaming Media"],
        "owner": "Manjot Singh",
    },
    "google_ecosystem": {
        "email": "manjots357@gmail.com",
        "services": ["Google Flow", "Gemini", "Google AI Studio", "Antigravity", "Android Developer", "Claude"],
    },
    "twitter_x": {
        "handle": "@cybersinghai",
        "email": "cybersinghai0506@gmail.com",
        "url": "https://x.com/cybersinghai",
    },
    "pinterest": {
        "handle": "cybersingh0506",
        "email": "cybersingh0506@gmail.com",
        "url": "https://www.pinterest.com/cybersingh0506/",
    },
    "linkedin": {
        "name": "Manjot Singh",
        "email": "manjots357@gmail.com",
        "url": "https://www.linkedin.com/in/cyber-singh-ai",
        "purpose": "US B2B Client Agency, AI Engineering, Executive Networking",
    },
    "github": {
        "handle": "manjots357",
        "email": "manjots357@gmail.com",
        "url": "https://github.com/manjots357",
    },
    "behance": {
        "handle": "manjots357",
        "email": "manjots357@gmail.com",
        "url": "https://www.behance.net/manjots357",
    },
    "beacons": {
        "handle": "cybersinghai0506",
        "url": "https://beacons.ai/cybersingh",
    },
    "fiverr": {
        "handle": "cybersinghai0506",
        "email": "cybersinghai0506@gmail.com",
        "purpose": "AI Web Applications, Shopify store engineering, autonomous agency services",
    },
    "gumroad": {
        "email": "manjot8503@gmail.com",
        "purpose": "Digital creator products, AI prompt packs, templates",
    },
    "binance": {
        "email": "Gadgetgurugg95@gmail.com",
        "purpose": "Cryptocurrency assets & algorithmic investment",
    },
}

NOTION_PORTFOLIO_PROJECTS: dict[str, Any] = {
    "ai_projects": [
        {
            "name": "NYRA - AI Assistant",
            "category": "Voice & Holographic AI Operating Assistant",
            "description": "Full-stack Jarvis-style companion with Once-Per-Boot voice unlock, Gurmukhi/Hinglish speech, non-blocking Edge TTS, local brain fallback, and laptop control.",
        },
        {
            "name": "Cyber AI Assistant",
            "category": "System & Workspace Assistant",
            "description": "Desktop orchestrator managing background automations, app launching, DaVinci Resolve, and system telemetry.",
        },
        {
            "name": "Cyber Singh AI Super Hero",
            "category": "Cinematic Universe & Digital IP",
            "description": "Original sci-fi superhero narrative universe featuring 3D AI animations, cinematic storyboards, and digital brand presence.",
        },
        {
            "name": "AI Trading Tool",
            "category": "Fintech & Algorithmic Analysis",
            "description": "Automated technical chart pattern detector and market signal processor integrated with TradingView concepts.",
        },
        {
            "name": "AI Powered Digital Solutions",
            "category": "Enterprise & Agency Capabilities",
            "description": "Core offering covering AI Engineering, Prototyping, Autonomous Agents, AI Voice, Computer Control, Browser Control, Vision/Image Understanding, Multi-AI Provider Architecture, Prompt Engineering, Automation, and Workflows.",
        },
    ],
    "web_projects": [
        {
            "number": 1,
            "name": "SKS Gym",
            "category": "Fitness & Lifestyle",
            "description": "High-energy gym website with membership tiers, trainer profiles, and interactive workout schedule.",
        },
        {
            "number": 2,
            "name": "SRAN Medical Store",
            "category": "Healthcare & Pharmacy",
            "description": "Modern pharmacy web presence with medicine inventory showcase, prescription consultation, and local store info.",
        },
        {
            "number": 3,
            "name": "Shehnaaz Hair & Beauty Salon",
            "category": "Salon & Aesthetics",
            "description": "Chic beauty salon website with appointment bookings, hairstyle gallery, and service catalogue.",
        },
        {
            "number": 4,
            "name": "Heaven Beauty Salon",
            "category": "Salon & Replit Web App",
            "account": "manjots357@gmail.com",
            "description": "Full salon web platform built, deployed, and managed on Replit with modern styling.",
        },
        {
            "number": 5,
            "name": "3D Website Saloon / Rook Saloon",
            "category": "3D Web Experience",
            "account": "cybersingh0506@gmail.com",
            "description": "Immersive Three.js 3D salon virtual showroom hosted on Replit.",
        },
        {
            "number": 6,
            "name": "Surrey Hills Cafe",
            "category": "Cafe & Hospitality",
            "description": "Artisan cafe and roastery landing page with digital menu, ambience photos, and event reservations.",
        },
        {
            "number": 7,
            "name": "Hill Cafe Resort",
            "category": "Resort & Travel",
            "description": "Scenic hillside resort website with cabin bookings, dining experiences, and panoramic view galleries.",
        },
        {
            "number": 8,
            "name": "Cyber Singh Portfolio",
            "category": "Personal Brand & Agency Showcase",
            "account": "manjots357@gmail.com / manjot8503@gmail.com",
            "description": "Flagship 3D portfolio showcasing Manjot Singh's AI development, web engineering stack, and creative projects.",
        },
    ],
    "web_stack": [
        "Website, Web App, Landing Page & Portfolio Development",
        "HTML5, CSS3, Modern JavaScript, React.js, Three.js 3D Interactive Experiences",
        "Responsive Redesign, API Integration, Custom Hosting, Vercel Deployment",
        "Full-Stack AI/Web/Desktop/SaaS Applications with Secure Auth & Dashboards",
        "Shopify Store Development, Theme Customization, App Integrations & Payment Setup",
    ],
}


# =====================================================================
# Safe Metadata Retrieval
# =====================================================================

def get_website_url() -> str:
    """Return the canonical project website URL."""
    return DEFAULT_WEBSITE_URL


def get_youtube_channel_info() -> dict[str, str]:
    """Return non-secret YouTube channel metadata."""
    return {
        "channel_id": DEFAULT_YOUTUBE_CHANNEL_ID,
        "channel_name": "Cyber Singh AI",
        "handle": DEFAULT_YOUTUBE_HANDLE,
        "url": f"https://www.youtube.com/{DEFAULT_YOUTUBE_HANDLE}",
    }


def get_connected_accounts_metadata() -> dict[str, Any]:
    """
    Return a safe dictionary of non-secret project and account identifiers.
    Guaranteed to contain zero secrets, keys, or passwords.
    """
    ai_provider = getattr(settings, "ai_provider", "none") or "none"
    image_provider = getattr(settings, "image_provider", "none") or "none"
    video_provider = getattr(settings, "video_provider", "none") or "none"
    tts_provider = getattr(settings, "tts_provider", "local") or "local"

    meta = {
        "project_name": "Cyber Singh",
        "primary_source_root": "E:\\CYBER SINGH\\CYBER SINGH",
        "domain": OFFICIAL_DOMAIN,
        "emails": EMAIL_ACCOUNTS_MAP,
        "social": SOCIAL_MEDIA_CHANNELS,
        "portfolio": NOTION_PORTFOLIO_PROJECTS,
        "configured_providers": {
            "ai_provider": ai_provider,
            "image_provider": image_provider,
            "video_provider": video_provider,
            "tts_provider": tts_provider,
        },
    }
    return redact_secrets(meta)


def get_email_accounts_map() -> dict[str, Any]:
    return dict(EMAIL_ACCOUNTS_MAP)


def get_domain_info() -> dict[str, str]:
    return dict(OFFICIAL_DOMAIN)


def get_social_channels() -> dict[str, Any]:
    return dict(SOCIAL_MEDIA_CHANNELS)


def get_notion_portfolio() -> dict[str, Any]:
    return dict(NOTION_PORTFOLIO_PROJECTS)


# =====================================================================
# Spoken Summaries (Gurmukhi Punjabi)
# =====================================================================

def format_full_master_accounts_summary_punjabi() -> str:
    """
    Comprehensive untruncated spoken summary of all 27+ notebook accounts,
    emails, projects, domain renewal, and social handles for Manjot Singh (Param).
    """
    return (
        "ਮਨਜੋਤ ਸਿੰਘ ਪਰਮ ਜੀ, ਤੁਹਾਡੇ ਨੋਟਬੁੱਕ ਅਤੇ ਸਾਰੇ ਕਨੈਕਟਡ ਪਲੇਟਫਾਰਮਸ ਦੀ ਕੁੱਲ ਮਾਸਟਰ ਲਿਸਟ ਅਤੇ IDs ਇਸ ਤਰ੍ਹਾਂ ਹਨ: "
        "ਤੁਹਾਡੇ 6 ਮੁੱਖ ਈਮੇਲ ਅਕਾਊਂਟਸ: "
        "1. manjots357@gmail.com — Google Flow, Gemini, Antigravity, Android Developer, Claude, AWS, LinkedIn, GitHub (manjots357), Behance, Notion, Replit ਪ੍ਰੋਜੈਕਟਸ (Heaven Beauty Salon, Cyber Singh Portfolio) ਅਤੇ ਅਧਿਕਾਰਤ ਵੈੱਬਸਾਈਟ https://cybersingh.in (ਰਿਨਿਊਅਲ 27 ਅਕਤੂਬਰ 2027)। "
        "2. cybersinghai0506@gmail.com (alias cybersingh0506@gmail.com) — Fiverr, PromptBase AI ਮਾਰਕੀਟਪਲੇਸ, Vercel, Twitter/X @cybersinghai, Pinterest cybersingh0506, Beacons, PayPal ਅਤੇ Rook Saloon (3D Saloon) Replit। "
        "3. manjot8503@gmail.com — Amazon Store, Gumroad ਅਤੇ Pending Cyber Portfolio Replit। "
        "4. cybersingh0517@gmail.com — ਨਵਾਂ ਸਮਰਪਿਤ Amazon Store ਅਕਾਊਂਟ। "
        "5. dailysmarttips0517@gmail.com — ਨਵਾਂ YouTube ਚੈਨਲ Daily Smart Tips ਅਤੇ ਨਵੀਂ ਸਮਰਪਿਤ ਜੀਮੇਲ। "
        "6. Gadgetgurugg95@gmail.com — Binance ਕ੍ਰਿਪਟੋ ਅਕਾਊਂਟ ਅਤੇ TradingView। "
        "ਸੋਸ਼ਲ ਮੀਡੀਆ ਹੈਂਡਲਜ਼ ਅਤੇ ਪਲੇਟਫਾਰਮਸ: "
        "Instagram (ਇੰਸਟਾਗ੍ਰਾਮ, 2 Accounts): 1. @cyber_singh.official ਅਤੇ 2. @canva_by_mr.writer। "
        "Facebook (ਫੇਸਬੁੱਕ): 1 ਮੁੱਖ ਪਰਸਨਲ ਅਕਾਊਂਟ ਅਤੇ 2 ਅਧਿਕਾਰਤ Pages (Cyber Singh Page ਅਤੇ Creator/Business Agency Page)। "
        "YouTube (ਯੂਟਿਊਬ, 3 Channels): 1. Param World AI, 2. Cyber Singh (@cybersinghai), ਅਤੇ 3. Daily Smart Tips। "
        "AI ਅਤੇ ਫ੍ਰੀਲਾਂਸਿੰਗ: Fiverr, PromptBase, GitHub, 3 Replit ਅਕਾਊਂਟਸ, Vercel, LinkedIn, Behance, Notion, AWS, JioTV ਮੀਡੀਆ, ਅਤੇ Binance। "
        "ਨੋਟਬੁੱਕ ਦੇ 8 ਪ੍ਰੈਕਟੀਕਲ ਵੈੱਬ ਪ੍ਰੋਜੈਕਟਸ: 1. SKS Gym, 2. SRAN Medical Store, 3. Shehnaaz Hair & Beauty Salon, 4. Heaven Beauty Salon, 5. 3D Website Saloon (Rook Saloon), 6. Surrey Hills Cafe, 7. Hill Cafe Resort, 8. Cyber Singh Portfolio। "
        "ਅਤੇ 5 AI ਪ੍ਰੋਜੈਕਟਸ: 1. NYRA - AI Assistant, 2. Cyber AI Assistant, 3. Cyber Singh AI Super Hero, 4. AI Trading Tool, 5. AI Powered Digital Solutions।"
    )


# Spoken platform names / STT spelling variants -> canonical platform key.
# Order matters: longer / more specific aliases first.
_KNOWN_PLATFORM_ALIASES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("instagram", ("instagram", "insta", "ਇੰਸਟਾਗ੍ਰਾਮ", "ਇੰਸਟਾਗਰਾਮ", "ਇਨਸਟਾਗ੍ਰਾਮ", "ਇਨਸਟਾਗਰਾਮ", "ਇੰਸਟਾ", "इंस्टाग्राम", "इंस्टा")),
    ("facebook", ("facebook", "ਫੇਸਬੁੱਕ", "ਫੇਸਬੁਕ", "ਫੇਸ ਬੁੱਕ", "ਫ਼ੇਸਬੁੱਕ", "फेसबुक")),
    ("youtube", ("youtube", "ਯੂਟਿਊਬ", "ਯੂ ਟਿਊਬ", "ਯੂਟਿਉਬ", "ਯੂਟਯੂਬ", "यूट्यूब")),
    ("twitter_x", ("twitter", "ਟਵਿੱਟਰ", "ਟਵਿਟਰ", "ट्विटर")),
    ("pinterest", ("pinterest", "ਪਿੰਟਰੈਸਟ", "ਪਿੰਟਰੇਸਟ", "पिंटरेस्ट")),
    ("linkedin", ("linkedin", "ਲਿੰਕਡਇਨ", "ਲਿੰਕਡਿਨ", "ਲਿੰਕਡ ਇਨ", "लिंक्डइन")),
    ("github", ("github", "ਗਿੱਟਹੱਬ", "ਗਿਟਹੱਬ", "ਗਿਟਹਬ")),
    ("behance", ("behance", "ਬੀਹੈਂਸ", "ਬਿਹੈਂਸ")),
    ("beacons", ("beacons", "ਬੀਕਨਜ਼", "ਬੀਕਨਸ")),
    ("promptbase", ("promptbase", "prompt base", "ਪ੍ਰੌਮਪਟਬੇਸ", "ਪ੍ਰੋਂਪਟ ਬੇਸ")),
    ("fiverr", ("fiverr", "ਫਾਈਵਰ", "ਫਾਇਵਰ")),
    ("replit", ("replit", "ਰੈਪਲਿਟ", "ਰਿਪਲਿਟ")),
    ("tradingview", ("tradingview", "trading view", "ਟ੍ਰੇਡਿੰਗਵਿਊ", "ਟ੍ਰੇਡਿੰਗ ਵਿਊ")),
)

# Platforms NYRA has no saved account for -> she must ASK instead of guessing.
_UNKNOWN_PLATFORM_ALIASES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("TikTok", ("tiktok", "tik tok", "ਟਿਕਟੌਕ", "ਟਿਕਟੋਕ", "ਟਿਕ ਟੌਕ")),
    ("Snapchat", ("snapchat", "snap chat", "ਸਨੈਪਚੈਟ", "ਸਨੈਪ ਚੈਟ")),
    ("Threads", ("threads", "ਥ੍ਰੈਡਸ", "ਥਰੈੱਡਜ਼")),
    ("Telegram", ("telegram", "ਟੈਲੀਗ੍ਰਾਮ", "ਟੈਲੀਗਰਾਮ", "ਟੈਲੀਗ੍ਰਾਮ")),
    ("WhatsApp", ("whatsapp", "whats app", "ਵਟਸਐਪ", "ਵਟਸਅਪ", "ਵਾਟਸਐਪ")),
    ("Discord", ("discord", "ਡਿਸਕੌਰਡ", "ਡਿਸਕੋਰਡ")),
    ("Reddit", ("reddit", "ਰੈਡਿਟ", "ਰੈੱਡਇਟ")),
    ("Spotify", ("spotify", "ਸਪੋਟੀਫਾਈ")),
    ("Medium", ("medium.com",)),
    ("Quora", ("quora", "ਕੋਰਾ")),
    ("Twitch", ("twitch", "ਟਵਿੱਚ")),
)

_FULL_LIST_HINTS = (
    "ਸਾਰੇ", "ਸਾਰੀਆਂ", "ਪੂਰੀ ਲਿਸਟ", "saare", "sare ", "all accounts", "full list",
    "notebook", "ਨੋਟਬੁੱਕ", "ਕਾਪੀ", "ਕੀ-ਕੀ ਪਤਾ", "ਕੀ ਕੀ ਪਤਾ", "सारे", "सभी",
)


def _alias_hit(q: str, alias: str) -> bool:
    if alias.isascii():
        return re.search(rf"(?<![a-z0-9]){re.escape(alias)}(?![a-z0-9])", q) is not None
    return alias in q


def _detect_platform(q: str, table: tuple[tuple[str, tuple[str, ...]], ...]) -> str | None:
    for key, aliases in table:
        if any(_alias_hit(q, a) for a in aliases):
            return key
    return None


def _short_platform_reply(key: str) -> str:
    if key == "instagram":
        return (
            "ਤੁਹਾਡੇ Instagram ਦੇ 2 ਅਕਾਊਂਟ ਨੇ: "
            "@cyber_singh.official ਤੇ @canva_by_mr.writer।"
        )
    if key == "facebook":
        return (
            "ਤੁਹਾਡਾ 1 ਪਰਸਨਲ Facebook ਅਕਾਊਂਟ ਹੈ ਤੇ 2 ਅਧਿਕਾਰਤ Pages ਨੇ: "
            "Cyber Singh Official Page ਤੇ Digital Creator / Business Agency Page (facebook.com/cybersinghai)।"
        )
    if key == "youtube":
        return (
            "ਤੁਹਾਡੇ YouTube ਦੇ 3 ਚੈਨਲ ਨੇ: "
            "Param World AI (@paramworldai), Cyber Singh (@cybersinghai) ਤੇ Daily Smart Tips।"
        )
    if key == "twitter_x":
        return "ਤੁਹਾਡਾ X (Twitter) ਅਕਾਊਂਟ @cybersinghai ਹੈ।"
    if key == "pinterest":
        return "ਤੁਹਾਡਾ Pinterest ਅਕਾਊਂਟ cybersingh0506 ਹੈ।"
    if key == "linkedin":
        return "ਤੁਹਾਡਾ LinkedIn ਪ੍ਰੋਫਾਈਲ linkedin.com/in/cyber-singh-ai ਹੈ।"
    if key == "github":
        return "ਤੁਹਾਡਾ GitHub ਅਕਾਊਂਟ manjots357 ਹੈ।"
    if key == "behance":
        return "ਤੁਹਾਡਾ Behance ਅਕਾਊਂਟ manjots357 ਹੈ।"
    if key == "beacons":
        return "ਤੁਹਾਡਾ Beacons ਲਿੰਕ beacons.ai/cybersingh ਹੈ।"
    if key == "promptbase":
        return "ਤੁਹਾਡਾ PromptBase ਅਕਾਊਂਟ cybersinghai0506 ਵਾਲੀ ਜੀਮੇਲ ਨਾਲ ਹੈ।"
    if key == "fiverr":
        return "ਤੁਹਾਡਾ Fiverr ਅਕਾਊਂਟ cybersinghai0506 ਹੈ।"
    if key == "tradingview":
        return "ਤੁਹਾਡਾ TradingView ਅਕਾਊਂਟ Gadgetgurugg95 ਵਾਲੀ ਜੀਮੇਲ ਨਾਲ ਹੈ।"
    if key == "replit":
        return format_replit_projects_punjabi()
    return ""


def format_unknown_platform_punjabi(platform: str) -> str:
    return (
        f"ਮੈਨੂੰ ਤੁਹਾਡੇ {platform} ਅਕਾਊਂਟ ਬਾਰੇ ਨਹੀਂ ਪਤਾ। "
        f"ਤੁਸੀਂ ਮੈਨੂੰ ਦੱਸ ਦਿਓ ਤੁਹਾਡਾ {platform} ਅਕਾਊਂਟ ਕਿਹੜਾ ਹੈ?"
    )


def format_accounts_count_punjabi() -> str:
    """Short spoken count — NOT the full notebook dump."""
    return (
        "ਮਨਜੋਤ ਸਿੰਘ ਜੀ, ਮੇਰੇ ਕੋਲ ਤੁਹਾਡੇ ਇਹ ਅਕਾਊਂਟ ਸੇਵ ਨੇ: ਇੰਸਟਾਗ੍ਰਾਮ 2 (@cyber_singh.official ਤੇ @canva_by_mr.writer), "
        "ਫੇਸਬੁੱਕ 1 ਪਰਸਨਲ ਤੇ 2 ਪੇਜ, ਯੂਟਿਊਬ 3 ਚੈਨਲ, ਨਾਲ X, Pinterest, LinkedIn, GitHub, Behance, Fiverr, PromptBase "
        "ਤੇ ਵੈੱਬਸਾਈਟ https://cybersingh.in। "
        "ਕਿਸੇ ਇੱਕ ਦਾ ਨਾਮ ਲਓ, ਮੈਂ ਉਹੀ ਦੱਸਾਂਗੀ। ਜੇ ਕੋਈ ਗਲਤ ਜਾਂ ਮਿਸਿੰਗ ਹੈ ਤਾਂ ਮੈਨੂੰ ਦੱਸ ਦਿਓ।"
    )


def format_single_platform_punjabi(query: str) -> str | None:
    """
    Short answer for ONE platform ("ਮੇਰਾ ਇੰਸਟਾਗ੍ਰਾਮ ਦਾ ਅਕਾਊਂਟ ਦੱਸੋ" -> only Instagram).
    For a platform NYRA has no saved account for, she asks the user instead of guessing.
    Returns None when no platform is named.
    """
    q = (query or "").lower()
    key = _detect_platform(q, _KNOWN_PLATFORM_ALIASES)
    if key:
        return _short_platform_reply(key)
    unknown = _detect_platform(q, _UNKNOWN_PLATFORM_ALIASES)
    if unknown:
        return format_unknown_platform_punjabi(unknown)
    return None


def answer_accounts_query(query: str) -> str:
    """
    Single entry point for spoken account questions:
    one platform -> only that platform; explicit "ਸਾਰੇ / notebook / total" -> full list;
    anything else ("ਮੇਰੇ ਅਕਾਊਂਟ ਕਿੰਨੇ ਆ") -> short count, never the giant dump.
    """
    single = format_single_platform_punjabi(query)
    if single:
        return single
    q = (query or "").lower()
    if any(h in q for h in _FULL_LIST_HINTS):
        return format_full_master_accounts_summary_punjabi()
    return format_accounts_count_punjabi()


def build_full_accounts_markdown() -> str:
    """
    Builds a structured, complete GitHub Flavored Markdown card
    displaying all 27+ notebook accounts, emails, projects, and handles for the HUD.
    """
    return (
        "### 📋 Manjot Singh (Param) — Master Notebook Registry (27+ Accounts & Projects)\n\n"
        "#### 📧 6 Master Email Accounts & Associated Platforms\n"
        "1. **`manjots357@gmail.com`** *(Primary Google & AI Engineering Flow)*\n"
        "   - **Services**: Google Flow, Gemini, Google AI Studio, Antigravity, Android Developer, Claude, AWS Account, LinkedIn, GitHub (`manjots357`), Behance, Notion, Replit\n"
        "   - **Replit Projects**: Heaven Beauty Salon, Cyber Singh Portfolio\n"
        "   - **Flagship Domain**: `cybersingh.in` (Renews: **27 October 2027** — Active & Secured)\n\n"
        "2. **`cybersinghai0506@gmail.com`** *(Alias: `cybersingh0506@gmail.com` — Commercial & Social Flow)*\n"
        "   - **Services**: Fiverr, PromptBase (AI Prompt Marketplace), Vercel Deployment, Twitter/X, Pinterest, Beacons, PayPal, Replit\n"
        "   - **Replit Projects**: Rook Saloon (3D Website Saloon)\n\n"
        "3. **`manjot8503@gmail.com`** *(E-Commerce & Digital Creator Products Flow)*\n"
        "   - **Services**: Amazon Store, Gumroad, Replit\n"
        "   - **Replit Projects**: Pending Cyber Portfolio\n\n"
        "4. **`cybersingh0517@gmail.com`** *(Retail & Commercial Supply Flow)*\n"
        "   - **Services**: New Dedicated Amazon Account\n\n"
        "5. **`dailysmarttips0517@gmail.com`** *(Daily Smart Tips Media Flow)*\n"
        "   - **Services**: New YouTube Channel (`Daily Smart Tips`), New Dedicated Gmail\n\n"
        "6. **`Gadgetgurugg95@gmail.com`** *(Crypto & Web3 Asset Management)*\n"
        "   - **Services**: Binance Account, TradingView\n\n"
        "---\n\n"
        "#### 📱 Official Social Media Channels & Handles\n"
        "- **Instagram (2 Accounts)**:\n"
        "  - `@cyber_singh.official` (Cyber Singh Official — AI Sci-Fi Universe, Cinematic 3D)\n"
        "  - `@canva_by_mr.writer` (Canva by Mr. Writer — Templates, Typography & Quotes)\n"
        "- **Facebook (1 Main Profile + 2 Official Pages)**:\n"
        "  - `Manjot Singh` Personal Profile\n"
        "  - `Cyber Singh Official Page`\n"
        "  - `Digital Creator / Business Agency Page` (`https://facebook.com/cybersinghai`)\n"
        "- **YouTube Channels (3 Channels)**:\n"
        "  - `Param World AI` (`@paramworldai` — AI Engineering & Agentic Workflows)\n"
        "  - `Cyber Singh` (`@cybersinghai` — Sci-Fi Universe & Cinematic AI Episodes)\n"
        "  - `Daily Smart Tips` (`dailysmarttips0517@gmail.com` — Productivity & Tech Shortcuts)\n"
        "- **AI, Freelance & Creator Platforms**:\n"
        "  - **Fiverr**: `cybersinghai0506` (AI Web Apps & Shopify Engineering)\n"
        "  - **PromptBase**: `cybersinghai0506` (AI Prompt Marketplace)\n"
        "  - **GitHub**: `manjots357` (https://github.com/manjots357)\n"
        "  - **Replit (3 Accounts)**: `manjots357@gmail.com`, `cybersinghai0506@gmail.com`, `manjot8503@gmail.com`\n"
        "  - **Vercel**: `cybersinghai0506@gmail.com` (Cloud Web Hosting)\n"
        "  - **Twitter / X**: `@cybersinghai`\n"
        "  - **Pinterest**: `cybersingh0506`\n"
        "  - **LinkedIn**: `Manjot Singh` (US B2B Client Agency & Executive Networking)\n"
        "  - **Behance**: `manjots357`\n"
        "  - **Beacons**: `cybersinghai0506` (https://beacons.ai/cybersingh)\n"
        "  - **Gumroad**: `manjot8503@gmail.com`\n"
        "  - **PayPal**: `cybersinghai0506@gmail.com`\n"
        "  - **Binance**: `Gadgetgurugg95@gmail.com`\n"
        "  - **TradingView**: `Gadgetgurugg95@gmail.com`\n"
        "  - **JioTV & Entertainment**: JioTV Streaming & Entertainment Flow\n"
        "  - **Google Ecosystem**: Google Flow, Gemini, Google AI Studio, Antigravity, Android Developer, Claude\n\n"
        "---\n\n"
        "#### 🌐 8 Practical Web Projects (Notion Portfolio)\n"
        "1. **SKS Gym** — Fitness & Lifestyle Platform (Tiers, Schedules, Trainer Profiles)\n"
        "2. **SRAN Medical Store** — Healthcare & Pharmacy Inventory Showcase\n"
        "3. **Shehnaaz Hair & Beauty Salon** — Aesthetics & Styling Appointment Booking\n"
        "4. **Heaven Beauty Salon** — Full Replit-Deployed Salon Web App (`manjots357@gmail.com`)\n"
        "5. **3D Website Saloon (Rook Saloon)** — Immersive Three.js 3D Virtual Showroom (`cybersinghai0506@gmail.com`)\n"
        "6. **Surrey Hills Cafe** — Artisan Cafe & Roastery Digital Menu & Events\n"
        "7. **Hill Cafe Resort** — Panoramic Hillside Resort & Cabin Reservations\n"
        "8. **Cyber Singh Portfolio** — Flagship 3D Creator & AI Development Showcase\n\n"
        "---\n\n"
        "#### 🤖 5 AI Engineering & Innovation Projects\n"
        "1. **NYRA - AI Assistant** — Jarvis-Style Voice & Holographic Operating Companion\n"
        "2. **Cyber AI Assistant** — Desktop System & DaVinci Resolve Orchestrator\n"
        "3. **Cyber Singh AI Super Hero** — Original Sci-Fi Story Universe & 3D Narrative IP\n"
        "4. **AI Trading Tool** — Automated Chart Pattern & Market Signal Processor\n"
        "5. **AI Powered Digital Solutions** — Full-Spectrum AI Agency Capabilities"
    )


def format_accounts_summary_punjabi() -> str:
    """Spoken summary of all notebook accounts for Manjot Singh."""
    return format_full_master_accounts_summary_punjabi()


def format_email_map_punjabi() -> str:
    """Spoken breakdown of which email is linked to which service."""
    return (
        "ਈਮੇਲ ਮੈਪਿੰਗ: Google AI Studio, Antigravity, AWS, LinkedIn ਤੇ GitHub ਲਈ manjots357@gmail.com ਹੈ। "
        "Fiverr, Vercel, Twitter ਤੇ Pinterest ਲਈ cybersinghai0506@gmail.com ਹੈ। "
        "Amazon ਤੇ Gumroad ਲਈ manjot8503@gmail.com ਹੈ। "
        "Daily Smart Tips YouTube ਲਈ dailysmarttips0517@gmail.com ਅਤੇ Binance ਲਈ Gadgetgurugg95@gmail.com ਹੈ।"
    )


def format_domain_renewal_punjabi() -> str:
    """Spoken domain renewal report."""
    return (
        f"ਸਾਡੀ ਅਧਿਕਾਰਤ ਵੈੱਬਸਾਈਟ {OFFICIAL_DOMAIN['domain']} ਦੀ ਰਿਨਿਊਅਲ ਡੇਟ 27 ਅਕਤੂਬਰ 2027 ਹੈ। "
        f"ਇਸਦਾ ਓਨਰ ID {OFFICIAL_DOMAIN['owner_email']} ਹੈ ਅਤੇ ਡੋਮੇਨ ਪੂਰੀ ਤਰ੍ਹਾਂ ਐਕਟਿਵ ਤੇ ਸੁਰੱਖਿਅਤ ਹੈ।"
    )


def format_web_projects_punjabi() -> str:
    """Spoken summary of the 8 practical web projects."""
    projects = NOTION_PORTFOLIO_PROJECTS["web_projects"]
    names = ", ".join(f"{p['number']}. {p['name']}" for p in projects)
    return (
        f"ਤੁਹਾਡੇ ਨੋਟਬੁੱਕ ਅਤੇ ਪੋਰਟਫੋਲੀਓ ਦੇ 8 ਪ੍ਰੈਕਟੀਕਲ ਵੈੱਬ ਪ੍ਰੋਜੈਕਟਸ ਹਨ: {names}। "
        "ਇਹ ਸਾਰੇ HTML, CSS, React, Three.js 3D ਅਤੇ Shopify ਸਟੈਕ 'ਤੇ ਆਧਾਰਿਤ ਹਨ।"
    )


def format_replit_projects_punjabi() -> str:
    """Spoken summary of Replit accounts and projects."""
    return (
        "Replit ਪ੍ਰੋਜੈਕਟਸ: "
        "1. manjots357@gmail.com ਵਿੱਚ 'Heaven Beauty Salon' ਅਤੇ 'Cyber Singh Portfolio' ਹਨ। "
        "2. cybersinghai0506@gmail.com ਵਿੱਚ '3D Website Saloon / Rook Saloon' ਹੈ। "
        "3. manjot8503@gmail.com ਵਿੱਚ 'Pending Cyber Portfolio' ਹੈ।"
    )


def open_instagram_accounts() -> list[str]:
    """Opens both Instagram accounts in the default browser."""
    urls = [
        DEFAULT_INSTAGRAM_URL,
        DEFAULT_INSTAGRAM_CANVA_URL,
    ]
    for u in urls:
        try:
            webbrowser.open(u)
        except Exception:
            pass
    return urls
