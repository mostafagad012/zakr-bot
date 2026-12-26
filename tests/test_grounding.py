"""اختبارات السؤال المؤسَّس على المحاضرة ومراجعة الامتحان والبحث."""
from bot.services import grounding, search
from bot.services.exam import Question, grade, result_text

LECTURE = (
    "قانون أوم يربط الجهد والتيار والمقاومة في الدائرة الكهربائية. "
    "الجهد يساوي التيار مضروبًا في المقاومة، ووحدة قياس المقاومة هي الأوم. "
    "عند زيادة المقاومة مع ثبات الجهد يقل التيار المار في الموصل. "
) * 6 + (
    "التمثيل الضوئي عملية تصنع بها النباتات غذاءها من ضوء الشمس والماء "
    "وثاني أكسيد الكربون وينتج عنها الأكسجين والجلوكوز. "
) * 6


def test_retrieve_finds_present_topic():
    excerpts = grounding.retrieve("ما علاقة الجهد بالمقاومة في قانون أوم؟", LECTURE)
    assert excerpts
    assert "أوم" in excerpts[0].text
    assert excerpts[0].score >= grounding.MIN_COVERAGE


def test_retrieve_absent_topic_refuses():
    # اختبار الثقة: نقطة غير موجودة في المحاضرة ⇒ لا مقتطفات ⇒ رفض حتمي
    assert grounding.retrieve("اشرح نظرية النسبية العامة وانحناء الزمكان", LECTURE) == []


def test_chunk_text_overlap_and_bounds():
    chunks = grounding.chunk_text("أ" * 5000, size=1200, overlap=200)
    assert len(chunks) >= 4
    assert all(len(c) <= 1200 for c in chunks)
    assert grounding.chunk_text("") == []


def test_build_qa_prompt_numbers_excerpts():
    excerpts = grounding.retrieve("التمثيل الضوئي والأكسجين", LECTURE)
    prompt = grounding.build_qa_prompt("ما نواتج التمثيل الضوئي؟", excerpts, title="أحياء")
    assert "[مقتطف 1]" in prompt
    assert "من المقتطفات فقط" in prompt


def test_exam_review_includes_explanation():
    questions = [
        Question(text="٢+٢؟", options=["٣", "٤"], correct_index=1,
                 explanation="لأن جمع اثنين واثنين يساوي أربعة"),
        Question(text="عاصمة مصر؟", options=["القاهرة", "الرياض"], correct_index=0),
    ]
    result = grade(questions, [0, 0])
    assert result.correct == 1
    assert result.wrong_details[0][3].startswith("لأن جمع")
    text = result_text(result)
    assert "💡 ليه:" in text and "يساوي أربعة" in text


def test_highlight_snippet_escapes_html():
    out = search.highlight_snippet("قانون <أوم> والمقاومة", ["المقاومة", "<أوم>"])
    assert "<b>المقاومة</b>" in out
    assert "&lt;" in out and "<أوم>" not in out.replace("<b>", "").replace("</b>", "")


async def test_bookmarks_toggle_and_list():
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from bot.models import Base, FileItem, User
    from bot.services import bookmarks

    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    maker = async_sessionmaker(engine, expire_on_commit=False)
    async with maker() as session:
        user = User(telegram_id=1)
        item = FileItem(subject_id=1, category_id=1, title="محاضرة",
                        status="approved")
        session.add_all([user, item])
        await session.flush()
        assert await bookmarks.toggle_bookmark(session, user.id, item.id) is True
        assert await bookmarks.is_bookmarked(session, user.id, item.id)
        listed = await bookmarks.list_bookmarks(session, user.id)
        assert [f.id for f in listed] == [item.id]
        assert await bookmarks.toggle_bookmark(session, user.id, item.id) is False
        assert await bookmarks.list_bookmarks(session, user.id) == []
    await engine.dispose()


def test_audit_masks_agent_keys():
    from bot.services.audit import is_secret, mask_value

    assert is_secret("myagent_api_key")
    assert is_secret("AI_API_KEY")
    assert mask_value("myagent_api_key", "sk-live-123") == "«مفتاح»"
    assert not is_secret("AI_MODEL")


def test_file_visibility_guard():
    from types import SimpleNamespace

    from bot.services.files import can_view_file

    student = SimpleNamespace(id=2, is_staff=lambda: False)
    owner = SimpleNamespace(id=1, is_staff=lambda: False)
    staff = SimpleNamespace(id=3, is_staff=lambda: True)
    pending = SimpleNamespace(status="pending", uploader_id=1)
    approved = SimpleNamespace(status="approved", uploader_id=1)
    assert can_view_file(approved, student)
    assert not can_view_file(pending, student)
    assert can_view_file(pending, owner)
    assert can_view_file(pending, staff)
    assert not can_view_file(None, staff)
