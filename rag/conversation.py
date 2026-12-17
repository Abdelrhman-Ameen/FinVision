"""Route standalone conversational turns before evidence retrieval."""

from datetime import datetime
import re
import unicodedata
from zoneinfo import ZoneInfo

from rag.data_tools.rag_library import ARABIC


DEVELOPER_URL = "https://github.com/Abdelrhman-Ameen"

# Match the whole turn so that a greeting or thanks followed by a question still reaches RAG.
TURNS = {
    "ar": {
        "greeting": (
            "أهلاً! تحب تسأل عن إيه في مشروعك؟",
            "أهلا|أهلا وسهلا|أهلا بيك|مرحبا|هلا|هاي|هالو|صباح الخير|صباح النور|مساء الخير|مساء النور",
        ),
        "salaam": (
            "وعليكم السلام! تحب تسأل عن إيه في مشروعك؟",
            "سلام عليكم|السلام عليكم|السلام عليكم ورحمة الله|السلام عليكم ورحمة الله وبركاته",
        ),
        "check_in": ("تمام، جاهز أساعدك. تحب تسأل عن إيه؟", "إزيك|إزيك عامل إيه|عامل إيه|كيف حالك|أخبارك إيه|إيه الأخبار"),
        "thanks": ("العفو!", "شكرا|شكرا ليك|شكرا جدا|متشكر|متشكر جدا|تسلم|تسلمي|تسلم إيدك|ميرسي"),
        "acknowledgment": ("تمام.", "تمام|تمام كده|تمام فهمت|ماشي|أوكي|أوك|طيب|آه|أيوه|فهمت|واضح"),
        "farewell": ("مع السلامة!", "باي|مع السلامة|تصبح على خير|أشوفك بعدين"),
        "identity": (
            "أنا FinChat، مساعد FinVision لأصحاب المشاريع. عملني بشمهندس عبدالرحمن أمين، وهو اللي بيطوّرني.",
            "إنت مين|مين إنت|إنت أصلاً مين|مين حضرتك|إيه اسمك|اسمك إيه|عرفني بنفسك|إنت عبارة عن إيه|"
            "مين عملك|مين اللي عملك|مين الي عملك|مين مطورك|مين طورك|من طورك|مين برمجك|مين اللي برمجك",
        ),
        "date": (
            "",
            "النهارده يوم إيه|النهارده إيه|إيه تاريخ النهارده|تاريخ النهارده|تاريخ النهارده كام|النهارده كام|النهارده كام في الشهر|إحنا يوم إيه",
        ),
        "help": (
            "أقدر أساعدك بأسئلة عن السوق والتمويل والتسعير والتوسع. قولّي بتفكر في إيه.",
            "بتعمل إيه|إنت بتعمل إيه|أقدر أسألك عن إيه|ممكن تساعدني|ساعدني",
        ),
        "clarification": ("اتفضل، قولّي سؤالك.", "عندي سؤال|عندي استفسار|ممكن أسأل|ممكن سؤال|عايز أسأل"),
    },
    "en": {
        "greeting": ("Hi! What would you like to know about your business?", "hello|hi|hey|hi there|hello there|good morning|good afternoon|good evening"),
        "check_in": ("I'm here and ready to help. What would you like to ask?", "how are you|how are you doing|what's up|how's it going"),
        "thanks": ("You're welcome!", "thanks|thank you|thanks a lot|thanks so much|thank you so much|many thanks"),
        "acknowledgment": ("Got it.", "ok|okay|got it|understood|sounds good|makes sense"),
        "farewell": ("See you!", "bye|goodbye|see you|see you later|good night"),
        "identity": (
            "I'm FinChat, the FinVision assistant for business owners. Abdelrhman Ameen built me and continues to develop me.",
            "who are you|whats your name|what is your name|introduce yourself|who built you|who made you|who developed you",
        ),
        "date": ("", "what day is it|what day is it today|whats the date|what is the date|whats todays date|what is todays date|todays date"),
        "help": ("I can help with market research, funding, pricing, and expansion. What are you working on?",
                 "what can you do|how can you help|can you help me|help me"),
        "clarification": ("Go ahead. What's your question?", "i have a question|can i ask you something|can i ask a question"),
    },
}


def normalize(message: str) -> str:
    text = unicodedata.normalize("NFKC", message)
    text = re.sub(r"[\u0640\u064B-\u065F\u0670\u200B-\u200D'’]", "", text).translate(ARABIC).casefold()
    text = re.sub(r"\bانهارده\b", "النهارده", text)
    return " ".join(re.findall(r"[^\W_]+", text))


PHRASES = {
    normalize(phrase): (locale, intent)
    for locale, turns in TURNS.items()
    for intent, (_, variants) in turns.items()
    for phrase in variants.split("|")
}
LEAD_INS = tuple(
    phrase for phrase, (_, intent) in PHRASES.items()
    if intent in {"greeting", "salaam", "acknowledgment"}
)
WEEKDAYS_AR = ("الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد")
MONTHS_AR = ("يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو", "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر")


def today_reply(locale: str) -> str:
    today = datetime.now(ZoneInfo("Africa/Cairo")).date()
    if locale == "ar":
        return f"النهارده {WEEKDAYS_AR[today.weekday()]} {today.day} {MONTHS_AR[today.month - 1]} {today.year} بتوقيت القاهرة."
    return f"Today in Cairo is {today:%A, %B} {today.day}, {today.year}."


def conversational_turn(message: str) -> tuple[str, str] | None:
    text = normalize(message)
    if not text:
        return "clarification", TURNS["ar"]["clarification"][0]
    matched = PHRASES.get(text)
    if matched is None:
        # The remainder must also be an entire conversational turn.
        for prefix in LEAD_INS:
            if text.startswith(prefix + " ") and (tail := PHRASES.get(text[len(prefix) + 1:])):
                lead = PHRASES[prefix]
                matched = lead if lead[1] in {"greeting", "salaam"} and tail[1] not in {"identity", "date"} else tail
                break
    if matched:
        locale, intent = matched
        return intent, today_reply(locale) if intent == "date" else TURNS[locale][intent][0]
    return None
