"""Blueprint maths: 20:80 ratio, near-even spread, difficulty split."""

from fpsc import syllabus
from fpsc.generation import blueprint


def _by_section(quotas):
    totals = {"english": 0, "professional": 0}
    for quota in quotas:
        totals[quota.section] += quota.count
    return totals


def test_complete_exam_is_20_80():
    totals = _by_section(blueprint.build_quotas("complete", "Mixed"))
    assert totals == {"english": 20, "professional": 80}


def test_mode_specific_counts():
    assert _by_section(blueprint.build_quotas("english"))["english"] == 20
    assert _by_section(blueprint.build_quotas("professional"))["professional"] == 80


def test_all_thirteen_categories_receive_questions():
    quotas = blueprint.build_quotas("professional", "Mixed")
    seen = {q.topic_id for q in quotas if q.count > 0}
    assert seen == {t.id for t in syllabus.professional_topics()}


def test_near_even_spread_across_categories():
    quotas = blueprint.build_quotas("professional", "Mixed")
    per_category: dict[str, int] = {}
    for quota in quotas:
        per_category[quota.topic_id] = per_category.get(quota.topic_id, 0) + quota.count
    assert max(per_category.values()) - min(per_category.values()) <= 1


def test_rotation_changes_which_topics_get_extras():
    first = {q.topic_id for q in blueprint.build_quotas("professional", "Mixed", rotation=0) if q.count > 0}
    second = {q.topic_id for q in blueprint.build_quotas("professional", "Mixed", rotation=1) if q.count > 0}
    assert first == second  # all 13 always appear
    counts_a = {}
    counts_b = {}
    for quota in blueprint.build_quotas("professional", "Mixed", rotation=0):
        counts_a[quota.topic_id] = counts_a.get(quota.topic_id, 0) + quota.count
    for quota in blueprint.build_quotas("professional", "Mixed", rotation=1):
        counts_b[quota.topic_id] = counts_b.get(quota.topic_id, 0) + quota.count
    assert counts_a != counts_b


def test_difficulty_split_sums():
    for level in ("Easy", "Medium", "Hard", "Mixed"):
        mix = blueprint.difficulty_mix(level)
        assert abs(sum(mix.values()) - 1.0) < 1e-9
        assert sum(blueprint.split_difficulty(10, mix).values()) == 10


def test_custom_question_count_keeps_ratio():
    english, professional = blueprint.section_counts("complete", 50)
    assert english == 10 and professional == 40


def test_topic_filter_restricts_professional_questions():
    quotas = blueprint.build_quotas(
        "professional", "Mixed", professional_topics=["cataloguing", "classification"]
    )
    seen = {q.topic_id for q in quotas if q.count > 0}
    assert seen <= {"cataloguing", "classification"}
    assert sum(q.count for q in quotas) == 80
