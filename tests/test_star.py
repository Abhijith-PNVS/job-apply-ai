import pytest

from job_apply.star import StarBullet, assess_star_bullet


def test_star_bullet_renders_action_context_and_result_without_forcing_metric() -> None:
    bullet = StarBullet(
        situation="a high-volume catalog workflow",
        task="seller item onboarding",
        action="Designed reusable validation services",
        result="faster and more reliable item setup",
        technologies=["Java 17", "Spring Boot"],
    )

    rendered = bullet.render()
    assessment = assess_star_bullet(rendered)

    assert rendered.startswith("Designed")
    assert "resulting in faster and more reliable item setup" in rendered
    assert assessment.passes


def test_star_bullet_requires_a_result() -> None:
    with pytest.raises(ValueError, match="requires a result"):
        StarBullet(task="catalog onboarding", action="Designed services", result="")


def test_star_bullet_requires_situation_or_task_context() -> None:
    with pytest.raises(ValueError, match="situation or task context"):
        StarBullet(task="", action="Implemented changes", result="fewer failures")


def test_star_assessment_flags_responsibility_only_bullet() -> None:
    assessment = assess_star_bullet("Responsible for Java services.")

    assert not assessment.passes
    assert len(assessment.issues) == 3


def test_star_assessment_does_not_treat_a_version_as_a_result() -> None:
    assessment = assess_star_bullet(
        "Implemented Java 17 services for the internal catalog platform."
    )

    assert assessment.has_action
    assert assessment.has_context
    assert not assessment.has_result
    assert not assessment.passes


def test_star_assessment_recognizes_order_count_as_a_result() -> None:
    assessment = assess_star_bullet(
        "Automated fulfillment for retail operations, processing 500 orders daily."
    )
    assert assessment.has_result
