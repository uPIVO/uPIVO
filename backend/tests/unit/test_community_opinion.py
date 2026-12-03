from app.ai.dto import CommunityOpinionCommentInput, CommunityOpinionInput
from app.ai.openrouter import OpenRouterAdapter
from app.core.config import Settings
from app.services.community_opinion import should_regenerate_opinion


def test_should_regenerate_opinion_rules():
    # Ниже минимума -> skip или delete
    assert (
        should_regenerate_opinion(None, None, new_count=2, new_fingerprint="fp1")
        == "skip"
    )
    assert (
        should_regenerate_opinion(4, "fp_old", new_count=2, new_fingerprint="fp1")
        == "delete"
    )

    # Первое создание при >= 3
    assert (
        should_regenerate_opinion(None, None, new_count=3, new_fingerprint="fp1")
        == "create"
    )

    # Тот же fingerprint -> noop
    assert (
        should_regenerate_opinion(10, "fp1", new_count=20, new_fingerprint="fp1")
        == "noop"
    )

    # Малый прирост (< +5 и < +25%) -> noop
    assert (
        should_regenerate_opinion(10, "fp1", new_count=12, new_fingerprint="fp2")
        == "noop"
    )

    # Прирост >= +25% (ceil(10 * 1.25) = 13) -> regenerate
    assert (
        should_regenerate_opinion(10, "fp1", new_count=13, new_fingerprint="fp2")
        == "regenerate"
    )

    # Прирост >= +5 (на большом числе: 40 -> 45, где +25% было бы 50) -> regenerate
    assert (
        should_regenerate_opinion(40, "fp1", new_count=45, new_fingerprint="fp2")
        == "regenerate"
    )


def test_community_opinion_fingerprint_is_deterministic():
    adapter = OpenRouterAdapter(Settings(llm_api_key="test-key"))
    payload = CommunityOpinionInput(
        target_kind="feed_item",
        target_id=10,
        title="Релиз Python 3.14",
        comments=[
            CommunityOpinionCommentInput(
                body_text="Очень полезное обновление для производительности.",
                score=12,
                selection_bucket="top",
            )
        ],
    )
    fp1 = adapter.community_opinion_fingerprint_for(payload)
    fp2 = adapter.community_opinion_fingerprint_for(payload)
    assert fp1 == fp2
    assert len(fp1) == 64
