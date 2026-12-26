"""«اسأل عن المحاضرة» — سؤال مؤسَّس على نص ملف من المكتبة.

الإجابة من مقتطفات المحاضرة نفسها مع ذكر رقم المقتطف، ولو النقطة
مش موجودة فيها البوت يعترف بدل ما يخترع (انظر services/grounding).
"""
from __future__ import annotations

import logging

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

from .. import texts
from ..models import User
from ..services import ai, ai_usage, grounding, learner
from ..services import files as files_service
from ..states import QaFlow
from .helpers import back_button, escape

log = logging.getLogger(__name__)
router = Router(name="qa")


@router.callback_query(F.data.startswith("qa:ask:"))
async def cb_ask(callback: CallbackQuery, db_user: User, db_session, state: FSMContext) -> None:
    file_id = int(callback.data.split(":")[-1])
    item = await files_service.get_file(db_session, file_id)
    if not files_service.can_view_file(item, db_user):
        await callback.answer("الملف غير موجود", show_alert=True)
        return
    text = await files_service.get_indexed_text(db_session, file_id)
    if not text or len(text.strip()) < 80:
        await callback.answer(
            "مفيش نص مستخرج من الملف ده عشان أسأل عنه.", show_alert=True)
        return
    await state.set_state(QaFlow.waiting_question)
    await state.update_data(qa_file_id=file_id, qa_title=item.title)
    builder = InlineKeyboardBuilder()
    builder.row(back_button("✖️ إلغاء", f"file:view:{file_id}"))
    await callback.message.answer(
        texts.header("explain", subtitle="اسأل عن المحاضرة")
        + f"\n\n📄 <b>{escape(item.title[:80])}</b>\n"
        "اكتب سؤالك وهجاوب من نص المحاضرة نفسها مع ذكر المقتطف. "
        "ولو النقطة مش موجودة فيها هقولك صراحة بدل ما أخترع.",
        reply_markup=builder.as_markup(), parse_mode="HTML",
    )
    await callback.answer()


@router.message(QaFlow.waiting_question, F.text)
async def on_question(message: Message, db_user: User, db_session,
                      state: FSMContext) -> None:
    question = (message.text or "").strip()
    if len(question) < 4:
        await message.answer("⚠️ اكتب سؤالًا أوضح شوية.")
        return
    data = await state.get_data()
    file_id = data.get("qa_file_id")
    title = str(data.get("qa_title") or "")
    text = await files_service.get_indexed_text(db_session, file_id) if file_id else ""
    if not text:
        await state.clear()
        await message.answer("⚠️ تعذّر قراءة نص المحاضرة — ابدأ من الملف تاني.")
        return

    # الرفض الحتمي لا يستهلك رصيد ذكاء اصطناعي، فالفحص بعد الاسترجاع
    excerpts = grounding.retrieve(question, text)
    if excerpts and ai.is_configured():
        allowed, _used, _limit = await ai_usage.check(db_session, db_user.id)
        if not allowed:
            await message.answer(
                await ai_usage.limit_message(db_session, db_user.id),
                parse_mode="HTML")
            return

    result = await grounding.answer_question(question, text, title=title)
    if result.used_ai:
        await ai_usage.record(db_session, db_user.id, "explain",
                              ok=True, provider=ai.get_provider().key)
    await learner.log_event(
        db_session, db_user.id, "explain", topic=question[:120],
        detail="سؤال محاضرة" if result.grounded else "سؤال خارج المحاضرة",
    )
    await db_session.commit()

    body = result.text or f"⚠️ {escape(result.note or 'تعذّرت الإجابة.')}"
    if result.note and result.text:
        body += f"\n\n<i>{escape(result.note)}</i>"
    for part in texts.split_for_send(body):
        await message.answer(part, parse_mode="HTML",
                             disable_web_page_preview=True)

    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(
        text="❓ سؤال تاني عن نفس المحاضرة", callback_data=f"qa:ask:{file_id}"))
    builder.row(back_button("⬅️ الملف", f"file:view:{file_id}"))
    builder.row(back_button(callback_data="menu:main"))
    await message.answer("تحب تسأل عن إيه كمان؟", reply_markup=builder.as_markup())
    await state.clear()
