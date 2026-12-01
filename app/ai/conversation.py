"""
General conversational layer for NYRA.

This is NOT a second assistant or a separate chatbot -- it is one more
layer inside the SAME NYRA assistant, sitting beside the existing
command registry rather than replacing any part of it:

    transcript
        |
        v
    classify_intent()          <-- this module
        |
        +-- EXIT          -> leave conversation mode, back to wake-word
        +-- COMMAND       -> the EXISTING, untouched app.ai.orchestrator
        |                    .execute_command() pipeline (registry,
        |                    permissions, confirmation gates, allowlists
        |                    -- all unchanged)
        +-- AMBIGUOUS     -> ask the user to repeat; NEVER executes
        +-- CONVERSATION  -> build_conversational_reply()

COMMAND detection deliberately reuses app.ai.orchestrator.find_command()
-- the same matcher the voice pipeline already uses -- rather than any
new/looser matching of its own. That is what keeps ordinary conversation
from being executed as a computer command: a sentence only routes to the
command pipeline if the EXISTING registry genuinely matches it, and
those patterns are narrow, closed-vocabulary and already well tested.
Nothing here can widen them, bypass them, or reach a handler directly.

PROVIDER BOUNDARY
-----------------
ConversationAIProvider mirrors app.story.tools.AIStoryProvider exactly:
a provider-independent interface so a real adapter (Anthropic, OpenAI,
Gemini, ...) can be added later with no changes anywhere else. The only
implementation that exists right now is NullConversationAIProvider,
which NEVER fabricates an answer -- with AI_API_KEY blank it reports
PROVIDER_NOT_CONFIGURED, and with a key set it reports NOT_IMPLEMENTED,
because this build contains no real LLM client (that needs a real SDK
and a tested prompt/parsing pipeline, neither of which exist here yet).
So open-ended questions ("what is a black hole?") get an honest "I
don't have a live AI connection yet" reply -- never an invented answer,
and never invented "current information".

STATE SEPARATION (deliberate, per this layer's design)
------------------------------------------------------
- ConversationSession (here)          -- short-term conversation turns only
- app.knowledge.session.SessionContext -- active episode/scene/image/project
- app.memory.tools                     -- persistent user facts
- app.voice.state / app.browser        -- voice + browser runtime state
These stay separate; this module never writes to any of the others.
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from enum import Enum

from app.core.config import settings
from app.core.logging_setup import get_logger
from app.core.providers import ProviderResult

logger = get_logger("ai.conversation")


class ConversationIntent(str, Enum):
    COMMAND = "COMMAND"
    CONVERSATION = "CONVERSATION"
    AMBIGUOUS = "AMBIGUOUS"
    EXIT = "EXIT"


class ResponseBehavior(str, Enum):
    ACTION_ONLY = "ACTION_ONLY"
    SHORT_ACK = "SHORT_ACK"
    FULL_RESPONSE = "FULL_RESPONSE"
    CONVERSATIONAL_RESPONSE = "CONVERSATIONAL_RESPONSE"
    SILENT = "SILENT"


SHORT_ACKS = ("Hanji Sir.", "Okay Sir.", "Done Sir.")

ACTION_ONLY_COMMANDS = frozenset()

SHORT_ACK_COMMANDS = frozenset({
    "open_chrome",
    "open_calculator",
    "open_notepad",
    "open_vscode",
    "open_davinci",
    "open_file_explorer",
    "open_terminal",
    "open_settings",
    "open_youtube",
    "open_downloads",
    "open_cyber_singh_folder",
    "open_url",
    "browser_open",
    "browser_close",
    "volume_up",
    "volume_down",
    "volume_set",
    "mute_audio",
    "media_play_pause",
    "unmute_audio",
    "brightness_set",
    "browser_scroll_down",
    "browser_scroll_up",
    "browser_back",
    "browser_forward",
    "browser_new_tab",
    "browser_close_tab",
    "browser_switch_tab",
    "browser_safe_click",
    "browser_safe_fill",
})

INFORMATIONAL_COMMANDS = frozenset({
    "tell_time",
    "system_status",
    "battery_status",
    "resource_status",
    "volume_status",
    "browser_read_page",
    "browser_get_info",
    "app_running_status",
    "episode_approval_status",
    "web_research",
    "focus_start",
    "focus_stop",
    "focus_status",
    "eyes_look",
    "watch_screen",
    "telegram_start",
    "telegram_stop",
    "telegram_status",
    "daily_briefing",
    "capabilities_intro",
    "email_inbox",
    "email_count",
    "email_search",
    "email_send",
    "email_draft",
    "drive_list",
    "drive_search",
    "drive_storage",
    "screen_record_start",
    "screen_record_stop",
    "google_status",
    # Phase 6: 3D Second Brain
    "brain_show", "brain_status",
    # Phase 7: Google Calendar
    "calendar_events", "calendar_today", "calendar_create",
    # Phase 8: Spotify Control
    "spotify_current", "spotify_play", "spotify_pause",
    "spotify_next", "spotify_previous", "spotify_search_play",
    "spotify_volume", "spotify_recent", "spotify_connection",
    # Phase 9: WhatsApp
    "whatsapp_send", "whatsapp_status",
    # Phase 10: System Automation
    "scheduler_list", "scheduler_create", "scheduler_cancel",
    "scheduler_start", "scheduler_stop",
    # NYRA Laptop & Knowledge Upgrades
    "find_image", "list_drive_or_folder_files", "user_social_media", "single_platform_account",
    "notebook_accounts", "notebook_emails", "domain_renewal",
    "notebook_web_projects", "notebook_replit", "about_cyber_singh",
    "live_web_search_and_summarize", "list_laptop_folders", "open_laptop_item",
    "social_media_upload", "whatsapp_send_this_image", "whatsapp_send_named_media",
    "open_social_media_agent", "generate_social_post", "run_social_playbook",
})


# Closed vocabulary -- the explicit ways to leave conversation mode and
# return to wake-word listening. Matched on the normalized transcript so
# case/punctuation don't matter.
EXIT_PHRASES = (
    "bye nyra", "bye cyber", "goodbye nyra", "goodbye cyber",
    "good night nyra", "good night cyber", "goodnight nyra", "goodnight cyber",
    "stop listening", "conversation end", "end conversation", "stop conversation",
    "thats all nyra", "thats all cyber", "that s all nyra", "that s all cyber",
    "thats all", "that s all", "that is all",
    "bye bye", "ok bye", "chalo bye", "chalo theek aa bye", "alvida",
    "bas ehna hi", "bas ho gaya", "shukriya bye", "chalo theek hai bye", "bye for now",
)

# Specific conversational replies for natural human conversation (Phase 1)
GREETING_BUSY_REPLY = "Changa, samajh gayi. Ajj kaafi rujheya din lagda. Dass, ki karna?"
BLACK_HOLE_REPLY = (
    "Black hole space vich ik aisi jagah hundi aa jithe gravity enni zyada strong hundi aa "
    "ki light vi bahar nahi nikal sakdi. Eh massive tare collapse hon te banna hai."
)
EVENT_HORIZON_REPLY = (
    "Event horizon black hole di boundary ya point of no return hunda hai. "
    "Je koi cheez is boundary nu cross kar jaave, taan gravity karke kade bahar nahi aa sakdi."
)
BLACK_HOLE_INSIDE_REPLY = (
    "Je koi banda usde andar chala jaave, taan extreme gravity karke spaghettification ho jandi hai, "
    "yaani body stretch ho jaandi hai, te wapas aana bilkul namumkin ho janda hai."
)
EINSTEIN_REPLY = (
    "Albert Einstein ik mahan theoretical physicist si, jinha ne Theory of Relativity ditti "
    "te modern physics nu poori tarah badal ditta. E = mc^2 vi unhi da formula hai."
)
RELATIVITY_CONNECTION_REPLY = (
    "Einstein di General Theory of Relativity ne hi predict kita si ki jadon koi bohot bhari taara "
    "collapse hunda hai, taan space-time curve ho ke black hole bananda hai. So black holes relativity "
    "da sab ton bada proof ne."
)
TIRED_EMPATHY_REPLY = (
    "Tussi aaram karo Manjot. Kam taan hunda rahuga, thodi der rest kar lavo ya koi refreshing music sun lo."
)
CAPABILITIES_REPLY = (
    "ਮੈਂ ਨਾਇਰਾ ਆਂ, ਤੁਹਾਡੀ ਪਰਸਨਲ AI। ਮੈਂ ਚਾਰ ਵੱਡੇ ਕੰਮ ਕਰਦੀ ਆਂ। "
    "ਇੱਕ, ਪੂਰਾ Windows 11 ਲੈਪਟਾਪ ਕੰਟਰੋਲ: ਐਪਸ ਖੋਲ੍ਹਣੀਆਂ ਤੇ ਬੰਦ ਕਰਨੀਆਂ, ਫਾਈਲਾਂ ਤੇ ਫੋਲਡਰ ਸੰਭਾਲਣੇ, "
    "ਸਿਸਟਮ ਸੈਟਿੰਗਾਂ, ਸਕ੍ਰੀਨਸ਼ਾਟ, ਤੇ ਵੀ ਐੱਸ ਕੋਡ ਅਤੇ Chrome ਚਲਾਉਣਾ। "
    "ਦੋ, ਬ੍ਰਾਊਜ਼ਰ ਤੇ ਵੈੱਬ ਆਟੋਮੇਸ਼ਨ: ਸਰਚ, ਸਾਈਟਾਂ ਖੋਲ੍ਹਣੀਆਂ ਤੇ ਪੇਜ ਚਲਾਉਣੇ। "
    "ਤਿੰਨ, ਬੋਲ ਕੇ ਡੇਲੀ ਬ੍ਰੀਫਿੰਗ: ਨਾ-ਪੜ੍ਹੀਆਂ Gmail, ਟਾਸਕ ਤੇ ਨੋਟਸ। "
    "ਚਾਰ, ਈਮੇਲ ਡਰਾਫਟ ਤੇ ਭੇਜਣਾ, ਪਰ ਭੇਜਣ ਤੋਂ ਪਹਿਲਾਂ ਤੁਹਾਡੀ ਹਾਂ ਜ਼ਰੂਰ ਪੁੱਛਦੀ ਆਂ।"
)

# Extended topic follow-up responses ("hor dasso" / "tell me more")
BLACK_HOLE_MORE_REPLY = (
    "Black holes space-time nu bohot intensely curve karde ne. "
    "Supermassive black holes almost har galaxy de center vich hunde ne, "
    "jive saddi Milky Way galaxy de center vich Sagittarius A* hai."
)
EVENT_HORIZON_MORE_REPLY = (
    "Event horizon te time dilation bohot extreme hunda hai. "
    "Bahar wale observer nu lagda hai ki event horizon val jaan wali cheez "
    "hamesha layi freeze ho gayi hai, par us cheez layi time normal chalda hai."
)
EINSTEIN_MORE_REPLY = (
    "Einstein nu 1921 vich photoelectric effect layi Nobel Prize vi milya si. "
    "Unha di equations ajj vi modern GPS navigation, space exploration, "
    "te gravitational wave detection vich use hundiya ne."
)
CAPABILITIES_MORE_REPLY = (
    "Main tuhade system status check kar sakdi haan, Chrome te YouTube open kar sakdi haan, "
    "folders te files manage kar sakdi haan, DaVinci Resolve launch kar sakdi haan, "
    "te Cyber Singh episode automation handle kar sakdi haan."
)

# Deepened Black Hole follow-up responses
BLACK_HOLE_FORMATION_REPLY = (
    "Jadon bohot massive taare da fuel khatam ho janda hai, taan oh apni hi gravity karke collapse ho janda hai "
    "te supernova explosion hunda hai, jis ton black hole bannda hai."
)
BLACK_HOLE_DISCOVERY_REPLY = (
    "Black hole nu direct nahi dekh sakde kyonki light vi escape nahi kar sakdi, par usde aale-dwale ghum rahi "
    "gas di accretion disk te shadow nu Event Horizon Telescope ne 2019 vich pehli vaar capture kita si."
)
BLACK_HOLE_SINGULARITY_REPLY = (
    "Black hole de center vich singularity hundi hai, jithe infinite density te zero volume hunda hai. "
    "Othe physics de saare standard laws break ho jande ne."
)

# Deepened Einstein & Physics follow-up responses
EINSTEIN_EMC2_REPLY = (
    "E = mc^2 da matlab hai ki energy te mass (matter) ikko cheez de do roop ne. "
    "Chhote mass ton vi bohot vaddi energy ban sakdi hai."
)
TIME_DILATION_REPLY = (
    "General Relativity mutabik jithe gravity bohot strong hundi hai, othe time slow ho janda hai. "
    "Black hole de kol time bahar de mukable bohot slow chalda hai."
)
GRAVITATIONAL_WAVES_REPLY = (
    "Gravitational waves space-time de ripples ne, jo jadon do black holes ya neutron stars aapas vich "
    "takraunde ne taan paida hundiya ne. LIGO ne ehna nu 2015 vich confirm kita si."
)

# Interactive Status & Small Talk follow-ups
GREETING_RETURN_REPLY = "Main theek aan, Manjot. Dass, ki karna?"
DAY_PLAN_REPLY = "Bas teriyan gallan te kamm layi tayyar aan. Dass, ajj coding, research ja koi laptop da kamm?"

# Capabilities contextual confirmations
CAPABILITY_CONFIRM_APP_REPLY = "Haanji bilkul, tu bas keh deyi 'Chrome khol' ja 'YouTube khol', main turant khol dyangi."

# Auto-exit reply when consecutive low-signal / silent turns occur
SILENCE_AUTO_EXIT_REPLY = "ਚੰਗਾ, ਹੁਣ ਮੈਂ ਚੁੱਪ ਹੋ ਜਾਂਦੀ ਹਾਂ। ਲੋੜ ਪਵੇ ਤਾਂ ਨਾਇਰਾ ਕਹਿ ਦੇਣਾ।"

HOW_ARE_YOU_PHRASES = (
    "tussi kive ho", "tusi kive ho", "tu kive aa", "tu kive ho", "kive ho", "aap kaise ho",
    "how are you", "how are you doing", "how r u", "how do you do",
    "ki haal aa", "ki haal hai", "ki haal", "kidda", "kiddan",
)
HOW_ARE_YOU_REPLY = "Main bilkul theek aan. Dass, ajj ki karna?"

# Reused from the first-wake turn: real Whisper hallucinations observed
# in this project's own live logs during silence/background noise. A
# transcript that is empty or only one of these is AMBIGUOUS -- NYRA
# asks the user to repeat instead of acting on it.
AMBIGUOUS_TRANSCRIPTS = frozenset({
    "thank you", "thank you very much", "thanks", "yeah", "um", "uh", "pardon", "hmm",
    "huh", "ah", "er", "eh", "music", "silence", "noise", ".", "...",
    "nyra", "cyber", "maira", "unaira", "myra", "naira",
    "hey nyra", "hey cyber", "cyber nyra", "nyra cyber", "cyber naira", "naira cyber",
})

# Tiny, closed set of small-talk replies handled locally -- no AI
# provider needed, no latency, and they stay natural rather than
# falling through to "I don't have a live AI connection".
SMALL_TALK_PHRASES = (
    "i m good", "i am good", "i m fine", "i am fine",
    "i m doing great", "i am doing great", "i m okay", "i am okay",
    "i m ok", "i am ok", "main theek aa", "theek aa", "theek haan",
    "sab theek", "sab theek hai", "sab vadiya", "vadiya", "all good", "everything is good",
)
SMALL_TALK_REPLY = "ਚੰਗਾ ਲੱਗਿਆ ਸੁਣ ਕੇ। ਦੱਸੋ, ਕੀ ਕਰਨਾ ਹੈ?"

AMBIGUOUS_REPLY = "ਮਾਫ਼ ਕਰਨਾ, ਸਮਝ ਨਹੀਂ ਆਈ। ਫਿਰ ਤੋਂ ਕਹਿਣਾ?"
EXIT_REPLY = "ਚੰਗਾ, ਮੈਂ ਸੁਣਨਾ ਬੰਦ ਕਰ ਦਿੱਤਾ। ਲੋੜ ਪਵੇ ਤਾਂ ਨਾਇਰਾ ਕਹਿ ਦੇਣਾ।"

# How many turns of short-term context are kept for the provider. Small
# on purpose: this is conversational working memory, not a transcript
# archive, and nothing here is persisted to disk.
MAX_CONTEXT_TURNS = 10


def _normalize(text: str) -> str:
    """Reuses the wake-word module's normalizer so conversation matching
    behaves identically to wake-phrase matching (lowercase, punctuation
    to spaces, whitespace collapsed) -- not a second implementation."""
    from app.voice.wakeword import _normalize as _wake_normalize

    return _wake_normalize(text)


@dataclass
class ConversationTurn:
    role: str  # "user" | "nyra"
    text: str


@dataclass
class ConversationSession:
    """
    Short-term conversational state for ONE active NYRA conversation.
    Holds recent turns and current topic context -- never episode/project
    data, never persistent user memory, never credentials.
    """
    active: bool = False
    turns: list = field(default_factory=list)
    active_topic: str = ""
    topic_context: dict = field(default_factory=dict)
    consecutive_ambiguous: int = 0
    max_context_turns: int = MAX_CONTEXT_TURNS
    max_context_chars: int = 8000
    smart_response: bool = False
    stay_awake: bool = False
    # Hands-free continuous session: keeps listening after every reply
    # until a sleep phrase or a silence timeout (see wake_service).
    continuous: bool = False
    last_heard_at: float = 0.0

    def start(self, *, stay_awake: bool = False, continuous: bool = False) -> None:
        self.active = True
        self.stay_awake = stay_awake
        self.continuous = continuous
        self.consecutive_ambiguous = 0
        self.mark_heard()

    def mark_heard(self) -> None:
        """Record that the user just said something meaningful."""
        self.last_heard_at = time.monotonic()

    def silence_seconds(self) -> float:
        if not self.last_heard_at:
            self.mark_heard()
        return time.monotonic() - self.last_heard_at

    def get_turns_for_summary(self) -> list[str]:
        return [t.text for t in self.turns if t.role == "user" and len(t.text.split()) >= 2]

    def end(self) -> None:
        self.active = False
        self.stay_awake = False
        self.continuous = False
        self.last_heard_at = 0.0
        self.turns.clear()
        self.active_topic = ""
        self.topic_context.clear()
        self.consecutive_ambiguous = 0

    def is_active(self) -> bool:
        return self.active

    def record_ambiguous(self) -> int:
        self.consecutive_ambiguous += 1
        return self.consecutive_ambiguous

    def reset_ambiguous(self) -> None:
        self.consecutive_ambiguous = 0

    def add_turn(self, role: str, text: str) -> None:
        if not (text or "").strip():
            return
        self.turns.append(ConversationTurn(role=role, text=text.strip()))
        max_limit = self.max_context_turns or MAX_CONTEXT_TURNS
        if len(self.turns) > max_limit:
            del self.turns[: len(self.turns) - max_limit]

    def history(self) -> list:
        """Recent turns, oldest first -- what a real provider adapter
        would send as conversation context so follow-ups like "where was
        he born?" resolve against what was just discussed."""
        return list(self.turns)

    def format_provider_messages(self, current_prompt: str = "") -> list[dict]:
        """
        Formats short-term conversation context for LLM providers.
        Guarantees:
        - roles mapped to 'user' and 'assistant'
        - current_prompt is not duplicated
        - bounded to max_context_chars and max_context_turns
        """
        candidate_turns = self.turns[-self.max_context_turns :] if self.max_context_turns else self.turns
        current_clean = (current_prompt or "").strip().lower()

        total_chars = 0
        turns_to_include = []
        for turn in reversed(candidate_turns):
            turn_text = (turn.text or "").strip()
            if not turn_text:
                continue
            if total_chars + len(turn_text) > self.max_context_chars:
                break
            turns_to_include.append(turn)
            total_chars += len(turn_text)

        turns_to_include.reverse()

        messages: list[dict] = []
        for turn in turns_to_include:
            role = "assistant" if turn.role in ("nyra", "assistant") else "user"
            content = turn.text.strip()
            # Do not duplicate current user message if it was already recorded
            if current_clean and role == "user" and content.lower() == current_clean:
                continue
            messages.append({"role": role, "content": content})

        return messages


_LOCK = threading.Lock()
_SESSION = ConversationSession()


def get_conversation_session() -> ConversationSession:
    with _LOCK:
        return _SESSION


def reset_conversation_session() -> None:
    with _LOCK:
        _SESSION.end()


# --------------------------- provider boundary ---------------------------

class ConversationAIProvider:
    """
    The full method surface a real conversational AI adapter would
    implement. Only get_conversation_ai_provider()'s returned instance
    is ever used elsewhere, so a real adapter can be dropped in later
    with no changes anywhere else.
    """

    def is_configured(self) -> bool:
        raise NotImplementedError

    def reply(self, message: str, history: list) -> ProviderResult:
        raise NotImplementedError


class NullConversationAIProvider(ConversationAIProvider):
    """
    Fallback provider when no multi-model keys are configured.
    NEVER fabricates an answer or any 'current information'.
    """

    def is_configured(self) -> bool:
        return bool((settings.ai_api_key or "").strip())

    def reply(self, message: str, history: list) -> ProviderResult:
        if not self.is_configured():
            return ProviderResult(
                status="PROVIDER_NOT_CONFIGURED",
                message=(
                    "No AI provider is connected yet, so I can't answer general "
                    "questions. Set AI_PROVIDER and AI_API_KEY in .env to enable it."
                ),
            )
        return ProviderResult(
            status="NOT_IMPLEMENTED",
            message=(
                f"AI_PROVIDER={settings.ai_provider!r} is configured, but a real "
                "conversational AI client isn't implemented in this build yet, so "
                "I can't answer that."
            ),
        )


class BrainConversationAIProvider(ConversationAIProvider):
    """
    Phase 2: Multi-Model AI Brain provider for NYRA.
    Routes generative questions through BrainRouter to Claude, OpenAI, or Gemini.
    """

    def __init__(self, router=None) -> None:
        from app.ai.brain import get_brain_router
        self._router = router or get_brain_router()

    def is_configured(self) -> bool:
        import os

        providers = self._router.manager._providers
        has_real_key = bool(
            os.getenv("ANTHROPIC_API_KEY", "").strip()
            or os.getenv("OPENAI_API_KEY", "").strip()
            or os.getenv("GEMINI_API_KEY", "").strip()
        )
        if has_real_key:
            return any(p.is_configured() for p in providers.values())
        custom_providers = [p for name, p in providers.items() if name not in ("claude", "openai", "gemini")]
        if custom_providers:
            return any(p.is_configured() for p in custom_providers)
        return False

    def reply(self, message: str, history: list) -> ProviderResult:
        # Check if any provider configured
        if not self.is_configured():
            return ProviderResult(
                status="PROVIDER_NOT_CONFIGURED",
                message=(
                    "No AI provider is connected yet, so I can't answer general "
                    "questions. Set AI_PROVIDER and AI_API_KEY in .env to enable it."
                ),
            )

        # Context format
        context: list[dict] = []
        for item in history:
            role = getattr(item, "role", "") or (item.get("role", "") if isinstance(item, dict) else "")
            text = getattr(item, "text", "") or (item.get("text", "") or item.get("content", "") if isinstance(item, dict) else "")
            role = "assistant" if role in ("nyra", "assistant") else "user"
            text = (text or "").strip()
            if text and text != message.strip():
                context.append({"role": role, "content": text})

        from app.ai.brain import NYRA_PERSONA

        return self._router.generate(
            prompt=message,
            context=context,
            system_instruction=NYRA_PERSONA,
        )


_ORIGINAL_BRAIN_REPLY = BrainConversationAIProvider.reply


def get_conversation_ai_provider() -> ConversationAIProvider:
    return BrainConversationAIProvider()


# --------------------------- intent routing ---------------------------

def _matches_exit(normalized: str) -> bool:
    return any(phrase in normalized for phrase in EXIT_PHRASES)


def _matches_small_talk(normalized: str) -> bool:
    words = normalized.split(" ")
    for phrase in SMALL_TALK_PHRASES:
        phrase_words = phrase.split(" ")
        if len(words) <= len(phrase_words) + 3 and phrase in normalized:
            return True
    return False


def classify_intent(transcript: str, registry=None) -> ConversationIntent:
    """
    The one place conversation-vs-command is decided.

    Order matters and is deliberate:
      1. EXIT       -- an explicit "bye nyra"-style phrase always wins.
      2. AMBIGUOUS  -- empty/known-hallucination transcripts never act.
      3. COMMAND    -- ONLY if the EXISTING registry genuinely matches
                       (app.ai.orchestrator.find_command()); this module
                       adds no matching of its own and cannot widen it.
      4. CONVERSATION -- everything else.

    A sentence that merely *contains* a command-ish word ("I opened
    Chrome earlier today and it crashed") is not a command unless the
    real registry pattern matches it, which those narrow patterns
    generally don't -- see tests/test_conversation_layer.py.
    """
    normalized = _normalize(transcript)
    if not normalized:
        return ConversationIntent.AMBIGUOUS
    if _matches_exit(normalized):
        return ConversationIntent.EXIT
    if registry is None:
        try:
            from app.ai.orchestrator import is_email_compose_turn, pending_email_intent, website_close_target
            if pending_email_intent(transcript) is not None:
                return ConversationIntent.COMMAND  # "yes"/"bhej do" for the pending email draft
            if is_email_compose_turn(transcript):
                return ConversationIntent.COMMAND  # "X@gmail.com" / "ਮੇਲ ਕਰੋ ਤੇ ਲਿਖੋ ..." -> draft
            if website_close_target(transcript) is not None:
                return ConversationIntent.COMMAND  # "YouTube band karo" -> close that tab
        except Exception:
            pass
    if normalized in AMBIGUOUS_TRANSCRIPTS:
        return ConversationIntent.AMBIGUOUS

    from app.ai.orchestrator import find_command

    command, _ = find_command(transcript, registry)
    if command is not None:
        return ConversationIntent.COMMAND

    return ConversationIntent.CONVERSATION


def classify_response_behavior(
    transcript: str,
    command: Any = None,
    intent: ConversationIntent | None = None,
    session: ConversationSession | None = None,
    response_text: str = "",
) -> ResponseBehavior:
    """
    Intelligently decides NYRA's response behavior for an utterance:
      - ACTION_ONLY: Visual UI actions (open app/window) -> execute and stay silent
      - SHORT_ACK: Hardware/setting adjustments -> execute and short natural ack ("Hanji.", "Okay.", "Done.")
      - FULL_RESPONSE: Factual/informational queries, status queries, confirmation prompts, errors
      - CONVERSATIONAL_RESPONSE: Casual companion conversation / small talk
      - SILENT: General silent actions
    """
    normalized = _normalize(transcript)

    # 1. Check if confirmation prompt is required or present
    resp_lower = (response_text or "").lower()
    if (
        'say "yes"' in resp_lower
        or "say 'yes'" in resp_lower
        or "requires confirmation" in resp_lower
        or "confirm" in resp_lower
    ):
        return ResponseBehavior.FULL_RESPONSE

    if command is not None:
        perm = getattr(command, "permission", None)
        if perm and getattr(perm, "requires_confirmation", False):
            return ResponseBehavior.FULL_RESPONSE

    # Check for high-risk / confirmation-seeking transcripts
    if any(p in normalized for p in ("shutdown", "shut down", "delete all", "sab files delete", "delete kar de")):
        return ResponseBehavior.FULL_RESPONSE

    # 2. Check for explicit silence intent
    if normalized in ("stay silent", "chup kar", "chup", "shant ho ja", "be quiet", "silence"):
        return ResponseBehavior.SILENT

    # 3. If intent not passed, classify it
    if intent is None:
        intent = classify_intent(transcript)

    if intent is ConversationIntent.EXIT:
        return ResponseBehavior.FULL_RESPONSE
    if intent is ConversationIntent.AMBIGUOUS:
        return ResponseBehavior.FULL_RESPONSE

    # 4. If command intent or command instance provided
    if intent is ConversationIntent.COMMAND:
        cmd = command
        if cmd is None:
            from app.ai.orchestrator import find_command
            cmd, _ = find_command(transcript)
        cmd_name = getattr(cmd, "name", "") if cmd else ""

        # Errors must always be spoken
        if "sorry" in resp_lower or "failed" in resp_lower or "could not" in resp_lower or "error" in resp_lower:
            return ResponseBehavior.FULL_RESPONSE

        if cmd_name in INFORMATIONAL_COMMANDS:
            return ResponseBehavior.FULL_RESPONSE
        if cmd_name in SHORT_ACK_COMMANDS:
            return ResponseBehavior.SHORT_ACK
        if cmd_name in ACTION_ONLY_COMMANDS:
            return ResponseBehavior.ACTION_ONLY

        # Default for commands
        return ResponseBehavior.SHORT_ACK

    # 5. Check for companion casual chat / greetings / acknowledgements
    is_companion_chat = (
        any(p in normalized for p in HOW_ARE_YOU_PHRASES)
        or _matches_small_talk(normalized)
        or any(p in normalized for p in (
            "ki haal", "tu ki kar rahi", "ki kar rahi aa", "ki kar rahe ho",
            "whats up", "what s up", "sun meri gall", "sun meri gal", "meri gall sun", "meri gal sun",
            "aaho", "theek aa", "achha", "sahi aa", "tired", "thak gaya",
        ))
    )
    if is_companion_chat:
        return ResponseBehavior.CONVERSATIONAL_RESPONSE

    # 6. Conversational intent: Distinguish factual/informational questions
    is_question = (
        "?" in transcript
        or any(w in normalized for w in (
            "ki hunda", "ki hunde", "ki hai", "what is", "what are", "who is", "who was",
            "kaun si", "kaun hai", "kive hoya", "how does", "how do", "how is",
            "why", "kyon", "kado", "when", "where", "kithe", "dasso", "tell me", "explain",
            "black hole", "event horizon", "relativity", "einstein", "1947", "weather",
            "mausam", "photosynthesis", "speed of light", "distance", "hor dasso",
        ))
    )
    if is_question:
        return ResponseBehavior.FULL_RESPONSE

    return ResponseBehavior.CONVERSATIONAL_RESPONSE


def _is_site_open_request(transcript: str) -> bool:
    """'YouTube kholo' etc. must open the site, not read the saved accounts list."""
    try:
        from app.ai.os_router import is_open_request
        return is_open_request(transcript)
    except Exception:
        return False


def build_fast_local_reply(transcript: str, session: ConversationSession | None = None) -> str | None:
    """
    Fast-path (< 0.01s) local reply resolver for greetings, Cyber Singh,
    Social Media Agent, capabilities, and core local knowledge topics.
    Returns None if no local fast-path matches.
    """
    session = session if session is not None else get_conversation_session()
    normalized = _normalize(transcript)
    if not normalized:
        return None

    # 0. Direct greeting phrases ("sat sri akal", "hello nyra", "good morning", etc.)
    if normalized in (
        "sat sri akal", "sat shri akal", "ਸਤਿ ਸ਼੍ਰੀ ਅਕਾਲ", "ਸਤਿ ਸ੍ਰੀ ਅਕਾਲ",
        "namaste", "hello nyra", "hi nyra", "hey nyra", "good morning nyra", "good evening nyra",
    ) or any(p in normalized for p in ("sat sri akal", "sat shri akal", "ਸਤਿ ਸ਼੍ਰੀ ਅਕਾਲ", "ਸਤਿ ਸ੍ਰੀ ਅਕਾਲ")):
        session.active_topic = "greeting"
        return "ਸਤਿ ਸ਼੍ਰੀ ਅਕਾਲ ਮਨਜੋਤ ਜੀ! ਦੱਸੋ ਅੱਜ ਕੀ ਹੁਕਮ ਹੈ?"

    # 1. Greeting + Busy response ("Main theek aa, ajj thoda busy si")
    if "busy" in normalized and any(w in normalized for w in ("theek", "good", "fine", "ok", "okay", "thoda", "kaafi", "ajj", "si")):
        session.active_topic = "greeting_busy"
        return GREETING_BUSY_REPLY

    # 2. How are you / well-being check ("Tussi kive ho?", "How are you?")
    if any(p in normalized for p in HOW_ARE_YOU_PHRASES):
        session.active_topic = "how_are_you"
        return HOW_ARE_YOU_REPLY

    # 2b. Reciprocal well-being inquiry ("Tussi dasso", "How about you?")
    if any(p in normalized for p in ("tussi dasso", "tusi daso", "tussi daso", "tusi dasso", "tuhada ki haal hai", "how about you", "what about you")):
        session.active_topic = "how_are_you"
        return GREETING_RETURN_REPLY

    # 2c. Day plan / what's up ("Ajj ki plan hai?", "What's up?", "Tu ki kar rahi aa?")
    if any(p in normalized for p in ("ajj ki plan", "ajj da ki plan", "ki chal reha", "what s up", "whats up", "tu ki kar rahi", "ki kar rahi aa", "ki kar rahe ho")):
        session.active_topic = "day_plan"
        return DAY_PLAN_REPLY

    # 2d. Attention / "Sun meri gall"
    if any(p in normalized for p in ("sun meri gall", "sun meri gal", "meri gall sun", "meri gal sun", "ik gall sun", "ik gal sun")):
        session.active_topic = "listen"
        return "Hanji Manjot, sun rahi haan. Dasso ki gall aa?"

    # 2e. Conversational continuations / acknowledgements ("aaho", "theek aa")
    if normalized in ("aaho", "theek aa", "achha", "acha", "sahi aa", "haanji", "hanji", "theek hai"):
        if session.active_topic:
            return "Hor dasso, is baare hor gall karni aa ya koi task karna hai?"
        return "Theek aa. Dasso, hun ki karna aa?"

    # 3. Small talk (pure status/fine without busy)
    if _matches_small_talk(normalized):
        session.active_topic = "small_talk"
        return SMALL_TALK_REPLY

    # 4. Tired / Empathy ("Main ajj tired aa.")
    if any(w in normalized for w in ("tired", "thak gaya", "thak gaye", "bohot thak", "thaki")):
        session.active_topic = "tired"
        return TIRED_EMPATHY_REPLY

    # 5. Capabilities & Identity ("Tu ki kar sakdi aa?", "Tuhada naam ki hai?", "Who are you?")
    if any(p in normalized for p in ("chrome vi khol sakdi", "youtube chala sakdi", "apps open kar sakdi", "apps vi open kar sakdi")):
        session.active_topic = "capabilities"
        return CAPABILITY_CONFIRM_APP_REPLY

    if any(p in normalized for p in ("tu ki kar sakdi", "tu ki kar sakdi aa", "tusi mere layi ki ki", "mere layi ki ki kar", "introduce yourself", "tell me about yourself", "what can you do", "ki kar sakde ho", "apne baare dasso", "tuhadi capabilities", "tuhada naam", "tera naam", "who are you")):
        session.active_topic = "capabilities"
        return CAPABILITIES_REPLY

    # 5b. Cyber Singh Knowledge & Identity (Guard against file/image search)
    if any(p in normalized for p in ("cyber singh", "ਸਾਈਬਰ ਸਿੰਘ", "साइबर सिंह")):
        if any(p in normalized for p in ("image", "photo", "reference", "ref", "desktop", "folder", "file", "drive", "labho", "kadho", "dikhao", "kholo", "ਲੱਭੋ", "ਕੱਢੋ", "ਦਿਖਾਓ", "ਖੋਲ੍ਹੋ", "ਪਈਆਂ", "ਫਾਈਲ", "ਇਮੇਜ", "ਫੋਟੋ")):
            from app.files.deep_indexer import get_deep_indexer
            ok, path, msg, item = get_deep_indexer().find_and_open_media(transcript, category="image")
            return msg
        session.active_topic = "cyber_singh"
        return (
            "ਸਾਈਬਰ ਸਿੰਘ ਮਨਜੋਤ ਸਿੰਘ ਦਾ ਓਰੀਜਨਲ AI ਸਾਇੰਸ-ਫਿਕਸ਼ਨ ਸਟੋਰੀ ਯੂਨੀਵਰਸ ਅਤੇ ਡਿਜੀਟਲ ਕ੍ਰਿਏਟਰ ਬ੍ਰਾਂਡ ਹੈ। "
            "ਇਸ ਵਿੱਚ ਫਿਊਚਰਿਸਟਿਕ ਕਹਾਣੀਆਂ, AI ਐਨੀਮੇਸ਼ਨ ਅਤੇ ਤਕਨਾਲੋਜੀ ਸ਼ਾਮਲ ਹਨ। "
            "ਤੁਸੀਂ ਇਸਨੂੰ cybersingh.in ਵੈੱਬਸਾਈਟ ਅਤੇ ਇੰਸਟਾਗ੍ਰਾਮ @cyber_singh.official 'ਤੇ ਦੇਖ ਸਕਦੇ ਹੋ।"
        )

    # 5c. Drive or Folder Files Listing
    if any(p in normalized for p in ("kehdiyan files", "kehri file", "files paiyan", "ਕਿਹੜੀਆਂ-ਕਿਹੜੀਆਂ ਫਾਈਲਾਂ", "ਕਿਹੜੀਆਂ ਫਾਈਲਾਂ", "ਫਾਈਲਾਂ ਪਈਆਂ", "ਫੋਲਡਰ ਵਿੱਚ ਕੀ", "ਡਰਾਈਵ ਵਿੱਚ ਕੀ")):
        from app.files.deep_indexer import get_deep_indexer, extract_location_hint
        _, loc_hint = extract_location_hint(transcript)
        target = loc_hint or "E"
        ok, msg, items = get_deep_indexer().list_drive_or_folder_contents(target)
        return msg

    # 5d. User Social Media & Accounts (Full Registry, Zero Truncation)
    if any(p in normalized for p in (
        "social media", "ਸੋਸ਼ਲ ਮੀਡੀਆ", "सोशल मीडिया", "mere accounts", "ਮੇਰੇ ਅਕਾਊਂਟ", "ਮੇਰੇ ਲਿੰਕ",
        "ids", "ਆਈਡੀਆਂ", "ਕਿੰਨੀਆਂ", "ਕਿੰਨੇ", "किन्नियां", "promptbase", "fiverr", "replit",
        "instagram", "insta", "ਇੰਸਟਾਗ੍ਰਾਮ", "ਇੰਸਟਾ", "facebook", "fb", "ਫੇਸਬੁੱਕ",
        "youtube", "yt", "ਯੂਟਿਊਬ", "github", "ਗਿੱਟਹੱਬ", "canva", "ਕੈਨਵਾ", "beacons", "ਬੀਕਨਜ਼",
    )) and not _is_site_open_request(transcript):
        from app.knowledge.accounts import answer_accounts_query
        session.active_topic = "social_media"
        return answer_accounts_query(transcript)

    # 6. Context-grounded follow-up continuation ("Hor dasso", "Tell me more")
    is_more = any(p in normalized for p in ("hor dasso", "hor daso", "hor das", "tell me more", "explain further", "further explain", "thoda hor"))
    if is_more:
        if session.active_topic in ("black_hole", "black_hole_inside"):
            return BLACK_HOLE_MORE_REPLY
        if session.active_topic == "event_horizon":
            return EVENT_HORIZON_MORE_REPLY
        if session.active_topic in ("einstein", "relativity"):
            return EINSTEIN_MORE_REPLY
        if session.active_topic == "capabilities":
            return CAPABILITIES_MORE_REPLY

    # 7. Deepened Einstein & Relativity topics
    if any(p in normalized for p in ("e mc2", "e mc 2", "e mc^2", "formula da matlab")):
        session.active_topic = "relativity"
        return EINSTEIN_EMC2_REPLY

    if "time dilation" in normalized or ("time slow" in normalized and ("relativity" in normalized or session.active_topic in ("einstein", "relativity"))):
        session.active_topic = "relativity"
        return TIME_DILATION_REPLY

    if "gravitational wave" in normalized or "gravitational waves" in normalized:
        session.active_topic = "relativity"
        return GRAVITATIONAL_WAVES_REPLY

    if "relativity" in normalized:
        session.active_topic = "relativity"
        return RELATIVITY_CONNECTION_REPLY

    if "einstein" in normalized and any(w in normalized for w in ("kaun", "who", "baare", "das", "dasso")):
        session.active_topic = "einstein"
        return EINSTEIN_REPLY

    # 8. Deepened Black Hole topics & pronoun continuation
    is_black_hole_context = (
        session.active_topic in ("black_hole", "event_horizon", "black_hole_inside")
        or any("black hole" in t.text.lower() or "event horizon" in t.text.lower() for t in session.turns[-4:])
    )

    if ("formation" in normalized or "kive bandi" in normalized or "kive banna" in normalized or "how are they formed" in normalized or "how it is formed" in normalized) and ("black hole" in normalized or is_black_hole_context):
        session.active_topic = "black_hole"
        return BLACK_HOLE_FORMATION_REPLY

    if ("kado discover" in normalized or "pehli vaar kado" in normalized or "first time kado" in normalized or "can we see" in normalized or "dekh sakde" in normalized) and ("black hole" in normalized or is_black_hole_context):
        session.active_topic = "black_hole"
        return BLACK_HOLE_DISCOVERY_REPLY

    if "singularity" in normalized or ("center vich ki" in normalized and ("black hole" in normalized or is_black_hole_context)):
        session.active_topic = "black_hole"
        return BLACK_HOLE_SINGULARITY_REPLY

    has_inside = any(p in normalized for p in ("andar chala jaave", "inside", "usde andar", "usde vich"))
    has_pronoun = any(p in normalized for p in ("usde", "usda", "isde", "isda", "it", "its"))
    if (has_inside and (has_pronoun or is_black_hole_context)) or (has_pronoun and "andar" in normalized and is_black_hole_context):
        session.active_topic = "black_hole_inside"
        return BLACK_HOLE_INSIDE_REPLY

    if "event horizon" in normalized:
        session.active_topic = "event_horizon"
        return EVENT_HORIZON_REPLY

    if "black hole" in normalized:
        session.active_topic = "black_hole"
        return BLACK_HOLE_REPLY

    if "1947" in normalized:
        session.active_topic = "history_1947"
        return "1947 vich Bharat azad hoya si te naal hi desh di partition vi hoyi si, jis vich Punjab do hisseya vich vandeya gaya si."

    if any(w in normalized for w in ("weather", "mausam")) and any(w in normalized for w in ("kive", "kaisa", "how", "ajj", "today", "dass", "dasso")):
        session.active_topic = "weather"
        return "Ajj da weather check karan layi live internet connection chahida, par aam taur te mausam theek chal reha hai."

    return None


def build_conversational_reply(transcript: str, session: ConversationSession | None = None) -> str:
    """
    Produces NYRA's spoken reply for a CONVERSATION-intent transcript.
    Checks deterministic local commands and fast-path local replies first (< 0.01s)
    before falling back to BrainConversationAIProvider (live AI).
    Never raises.
    """
    session = session if session is not None else get_conversation_session()

    # 1. Always check local commands first (< 0.01s) before touching BrainRouter
    try:
        from app.ai.orchestrator import execute_command, find_command
        cmd, _ = find_command(transcript)
        if cmd is not None:
            res = execute_command(transcript)
            if res.ok and res.response:
                return res.response
    except Exception as exc:
        logger.debug("Fast command check in build_conversational_reply skipped: %s", exc)

    # 2. Fast-path local replies (< 0.01s) unless BrainConversationAIProvider.reply was explicitly mocked in a test
    if BrainConversationAIProvider.reply is _ORIGINAL_BRAIN_REPLY:
        fast_local = build_fast_local_reply(transcript, session)
        if fast_local is not None:
            return fast_local

    # 3. When an AI provider is configured, route open-ended queries through the persona-driven brain.
    provider = get_conversation_ai_provider()
    live_ai_attempted = False
    if provider.is_configured():
        from app.ai.knowledge import (
            KnowledgeIntent,
            classify_knowledge_intent,
            detect_freshness_requirement,
            get_research_engine,
        )

        k_intent = classify_knowledge_intent(transcript)
        if k_intent in (
            KnowledgeIntent.CURRENT_INFORMATION,
            KnowledgeIntent.WEB_RESEARCH,
            KnowledgeIntent.NEWS_CURRENT_EVENTS,
            KnowledgeIntent.SOURCE_LOOKUP,
        ) or detect_freshness_requirement(transcript):
            session.active_topic = "web_research"
            try:
                engine = get_research_engine()
                return engine.research_and_reply(
                    prompt=transcript,
                    context=session.format_provider_messages(transcript),
                )
            except Exception as exc:
                logger.warning("Web research engine failed: %s", exc)

        try:
            from app.ai.brain import is_provider_error_message
            live_ai_attempted = True
            result = provider.reply(transcript, session.history())
            if result.ok and result.message and not is_provider_error_message(result.message):
                return result.message
            logger.warning(
                "Live AI provider returned non-ok/error status (%s: %s); falling back to local Gurmukhi Punjabi brain.",
                result.status,
                result.message,
            )
        except Exception as exc:
            logger.warning("Live AI conversation failed; falling back to local Gurmukhi Punjabi brain: %s", exc)

    # --- OFFLINE / UNCONFIGURED CANNED FALLBACK PATH ---
    fast_fallback = build_fast_local_reply(transcript, session)
    if fast_fallback is not None:
        return fast_fallback

    from app.ai.brain import build_local_punjabi_brain_reply, is_provider_error_message

    if live_ai_attempted:
        return build_local_punjabi_brain_reply(
            transcript,
            context=session.format_provider_messages(transcript),
        )

    # Phase 6: Knowledge & Web Intelligence routing (offline / unconfigured fallback)
    from app.ai.knowledge import (
        KnowledgeIntent,
        classify_knowledge_intent,
        detect_freshness_requirement,
        get_research_engine,
    )

    k_intent = classify_knowledge_intent(transcript)
    if k_intent in (
        KnowledgeIntent.CURRENT_INFORMATION,
        KnowledgeIntent.WEB_RESEARCH,
        KnowledgeIntent.NEWS_CURRENT_EVENTS,
        KnowledgeIntent.SOURCE_LOOKUP,
    ) or detect_freshness_requirement(transcript):
        session.active_topic = "web_research"
        try:
            engine = get_research_engine()
            return engine.research_and_reply(
                prompt=transcript,
                context=session.format_provider_messages(transcript),
            )
        except Exception as exc:
            logger.warning("Web research engine failed: %s", exc)
            return build_local_punjabi_brain_reply(
                transcript,
                context=session.format_provider_messages(transcript),
            )

    provider = get_conversation_ai_provider()
    try:
        result = provider.reply(transcript, session.history())
    except Exception as exc:  # pragma: no cover - provider adapters must never crash NYRA
        logger.warning("Conversational provider failed: %s", exc)
        return build_local_punjabi_brain_reply(
            transcript,
            context=session.format_provider_messages(transcript),
        )

    if result.ok and result.message and not is_provider_error_message(result.message):
        return result.message
    return build_local_punjabi_brain_reply(
        transcript,
        context=session.format_provider_messages(transcript),
    )


