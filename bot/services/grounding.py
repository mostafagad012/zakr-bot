"""سؤال مؤسَّس على المحاضرة: استرجاع مقتطفات + رفض حتمي عند الغياب.

**اختبار الثقة:** لو سأل الطالب عن نقطة مش موجودة في المحاضرة، البوت
لازم يعترف إنها مش موجودة بدل ما يخترع إجابة. الاعتراف هنا قرار
**كود** لا قرار نموذج: نسترجع أقرب مقتطفات من نص المحاضرة بتطابق
كلمات مُطبَّعة عربيًا، ولو مفيش تطابق كافٍ نرفض قبل أي نداء ذكاء
اصطناعي أصلًا. ولو فيه، النموذج يجاوب من المقتطفات المرقّمة فقط
ويذكر رقم المقتطف، فالإجابة قابلة للتحقق من الطالب نفسه.

الدوال النقية (`chunk_text`/`retrieve`/`build_qa_prompt`) قابلة
للاختبار بلا شبكة ولا قاعدة بيانات.
"""
from __future__ import annotations

import logging
import math
import re
from dataclasses import dataclass

from . import ai, summarizer

log = logging.getLogger(__name__)

CHUNK_CHARS = 1200
CHUNK_OVERLAP = 200
#: أقل نسبة من كلمات السؤال المميزة لازم تظهر في أفضل مقتطف.
#: منخفض عمدًا: رفض سؤال موجود بصياغة مختلفة أسوأ من تمريره للنموذج
#: مع قاعدة «من المقتطفات فقط». الغياب الكلي (صفر تطابق) يُرفض دائمًا.
MIN_COVERAGE = 0.34

REFUSAL_TEXT = (
    "🔍 <b>النقطة دي مش موجودة في المحاضرة دي.</b>\n\n"
    "دورت في نصها وملقيتش ما يغطي سؤالك، فمش هخترع إجابة من عندي. "
    "جرّب تصيغ السؤال بكلمات من المحاضرة نفسها، أو اسألني عن نقطة "
    "تانية فيها — ولو عايز شرحًا عامًا للموضوع من برّه المحاضرة، "
    "استخدم «اشرح لي» من القائمة."
)

_QA_SYSTEM = (
    "أنت مساعد دراسي يجيب من مقتطفات محاضرة مرقّمة فقط. قواعد صارمة: "
    "لا تستخدم أي معرفة خارج المقتطفات، ولا تخترع أرقامًا أو تعريفات. "
    "اذكر رقم المقتطف الذي أخذت منه كل معلومة بصيغة [مقتطف ١]. "
    "لو المقتطفات لا تجيب عن السؤال، قُل صراحة إن النقطة غير موجودة "
    "في المحاضرة ولا تضف شيئًا من عندك. أجب بالعربية باختصار ووضوح."
)


@dataclass(frozen=True)
class Excerpt:
    index: int          # ترتيب المقتطف في المحاضرة (0-based)
    text: str
    score: float        # تغطية كلمات السؤال 0..1


def chunk_text(text: str, *, size: int = CHUNK_CHARS,
               overlap: int = CHUNK_OVERLAP) -> list[str]:
    """يقطّع النص لمقاطع متداخلة عند حدود فقرات/جمل قدر الإمكان."""
    body = re.sub(r"\n{3,}", "\n\n", (text or "").strip())
    if not body:
        return []
    if len(body) <= size:
        return [body]
    chunks: list[str] = []
    start = 0
    while start < len(body):
        end = min(start + size, len(body))
        if end < len(body):
            window = body[start:end]
            cut = max(window.rfind("\n\n"), window.rfind("\n"),
                      window.rfind(". "), window.rfind("؟ "))
            if cut > size // 2:
                end = start + cut + 1
        piece = body[start:end].strip()
        if piece:
            chunks.append(piece)
        if end >= len(body):
            break
        start = max(end - overlap, start + 1)
    return chunks


def _content_words(text: str) -> list[str]:
    """كلمات مميزة مُطبَّعة، مع فكّ الحروف الملتصقة (بـ/لـ/و+ال).

    «بالمقاومة» في السؤال و«المقاومة» في المحاضرة لازم يتقابلوا،
    وإلا رفضنا سؤالًا موجودًا فعلًا — أخطر من تمريره للنموذج.
    """
    out = []
    for word in summarizer.tokenize(text):
        word = word.strip("؟?.,،؛:()«»\"''")
        for prefix in ("بال", "وال", "لال", "فال"):
            if word.startswith(prefix) and len(word) > len(prefix) + 2:
                word = word[len(prefix):]
                break
        else:
            if word.startswith("ال") and len(word) > 4:
                word = word[2:]
        if word not in summarizer.STOPWORDS and len(word) > 2:
            out.append(word)
    return out


def retrieve(question: str, text: str, *, k: int = 4) -> list[Excerpt]:
    """أقرب مقتطفات للسؤال بتغطية الكلمات المميزة (IDF خفيف).

    التغطية = نسبة كلمات السؤال المميزة الموجودة في المقتطف، مرجّحة
    بندرة الكلمة داخل المحاضرة كلها — فكلمة نادرة مطابقة أثقل من
    كلمة تتكرر في كل صفحة.
    """
    q_words = list(dict.fromkeys(_content_words(question)))
    chunks = chunk_text(text)
    if not q_words or not chunks:
        return []
    chunk_words = [set(_content_words(c)) for c in chunks]
    doc_freq = {w: sum(1 for cw in chunk_words if w in cw) for w in q_words}
    weights = {w: math.log(1 + len(chunks) / (1 + doc_freq[w])) for w in q_words}
    total_weight = sum(weights.values()) or 1.0

    scored: list[Excerpt] = []
    for i, cw in enumerate(chunk_words):
        matched = [w for w in q_words if w in cw]
        if not matched:
            continue
        coverage = sum(weights[w] for w in matched) / total_weight
        scored.append(Excerpt(index=i, text=chunks[i], score=coverage))
    scored.sort(key=lambda e: e.score, reverse=True)
    return [e for e in scored[:k] if e.score >= MIN_COVERAGE]


def build_qa_prompt(question: str, excerpts: list[Excerpt],
                    *, title: str = "") -> str:
    """طلب النموذج: مقتطفات مرقّمة محميّة + سؤال، بلا أي مصدر آخر."""
    blocks = []
    for n, excerpt in enumerate(excerpts, start=1):
        blocks.append(f"[مقتطف {n}]\n{ai.wrap_untrusted(excerpt.text, limit=CHUNK_CHARS + 200)}")
    head = f"المحاضرة: {title}\n\n" if title else ""
    return (
        f"{head}المقتطفات:\n\n" + "\n\n".join(blocks)
        + f"\n\nالسؤال: {question.strip()}\n\n"
        "أجب من المقتطفات فقط واذكر رقم المقتطف [مقتطف N] مع كل معلومة."
    )


@dataclass
class QaResult:
    text: str
    grounded: bool      # وُجدت مقتطفات كافية أصلًا
    used_ai: bool
    note: str = ""


async def answer_question(question: str, material_text: str,
                          *, title: str = "") -> QaResult:
    """يجاوب عن سؤال من نص المحاضرة — أو يرفض حتميًا عند الغياب."""
    excerpts = retrieve(question, material_text)
    if not excerpts:
        return QaResult(REFUSAL_TEXT, grounded=False, used_ai=False)
    if not ai.is_configured():
        # بلا ذكاء اصطناعي: نعرض أقرب مقتطف كما هو بدل الصمت
        best = excerpts[0]
        return QaResult(
            "📄 <b>أقرب جزء في المحاضرة لسؤالك:</b>\n\n"
            + ai.to_html(best.text[:1500]),
            grounded=True, used_ai=False,
            note="الشرح الذكي غير مُعدّ — عرضت المقتطف الأقرب كما هو.",
        )
    try:
        answer = await ai.complete(
            build_qa_prompt(question, excerpts, title=title),
            system=_QA_SYSTEM, max_tokens=900,
        )
    except ai.AIError as exc:
        log.info("فشل سؤال المحاضرة: %s", type(exc).__name__)
        return QaResult("", grounded=True, used_ai=False,
                        note=f"تعذّرت الإجابة الآن: {exc}")
    if not answer.strip():
        return QaResult("", grounded=True, used_ai=False,
                        note="لم ترجع إجابة — جرّب صياغة أخرى.")
    return QaResult(ai.to_html(answer), grounded=True, used_ai=True)
