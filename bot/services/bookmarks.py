"""محفوظات الطالب: ملفات يرجع لها بسرعة من غير بحث من جديد.

جدول جديد كليًا (`user_bookmarks`) فيُنشأ تلقائيًا بـ`create_all`
على القواعد الحالية — لا أعمدة جديدة على جداول قائمة.
"""
from __future__ import annotations

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import FileItem, FileStatus, UserBookmark


async def is_bookmarked(session: AsyncSession, user_id: int, file_id: int) -> bool:
    found = await session.scalar(
        select(UserBookmark.id).where(
            UserBookmark.user_id == user_id,
            UserBookmark.file_id == file_id,
        )
    )
    return found is not None


async def toggle_bookmark(session: AsyncSession, user_id: int,
                          file_id: int) -> bool:
    """يبدّل الحفظ ويعيد الحالة الجديدة (True = محفوظ الآن). بلا commit."""
    if await is_bookmarked(session, user_id, file_id):
        await session.execute(
            delete(UserBookmark).where(
                UserBookmark.user_id == user_id,
                UserBookmark.file_id == file_id,
            )
        )
        await session.flush()
        return False
    session.add(UserBookmark(user_id=user_id, file_id=file_id))
    await session.flush()
    return True


async def list_bookmarks(session: AsyncSession, user_id: int,
                         *, limit: int = 100) -> list[FileItem]:
    """محفوظات المستخدم الأحدث أولًا — بلا ملفات محذوفة/مرفوضة."""
    return list(
        await session.scalars(
            select(FileItem)
            .join(UserBookmark, UserBookmark.file_id == FileItem.id)
            .where(
                UserBookmark.user_id == user_id,
                FileItem.status == FileStatus.APPROVED.value,
            )
            .order_by(UserBookmark.created_at.desc(), UserBookmark.id.desc())
            .limit(limit)
        )
    )
