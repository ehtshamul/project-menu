"""The syllabus configuration must match the FPSC examination structure exactly."""

from fpsc import syllabus


def test_section_marks():
    assert syllabus.section_marks("english") == 20
    assert syllabus.section_marks("professional") == 80


def test_english_has_three_areas():
    names = [t.name for t in syllabus.english_topics()]
    assert names == ["Vocabulary", "Grammar Usage", "Sentence Structuring"]


def test_professional_has_thirteen_categories():
    assert len(syllabus.professional_topics()) == 13


def test_every_topic_has_subtopics_and_unique_ids():
    topics = syllabus.all_topics()
    ids = [t.id for t in topics]
    assert len(ids) == len(set(ids))
    assert all(t.subtopics for t in topics)


def test_unrelated_subjects_are_excluded():
    excluded = {s.lower() for s in syllabus.excluded_subjects()}
    assert {"pakistan affairs", "islamic studies", "current affairs", "general knowledge"} <= excluded
    category_names = {t.name.lower() for t in syllabus.professional_topics()}
    assert not (excluded & category_names)
