import asyncio
import json

from langchain_core.messages import HumanMessage

from job_apply.jd_resume import (
    CoreTechnology,
    Employment,
    JobPlan,
    JobRequirement,
    JDResumeResult,
    JDReview,
    ProposedContent,
    ProposedRole,
    ResumeAnchors,
    RoleReference,
    RoleStory,
    StoryCritique,
    WriterAction,
    _diagnostic_event,
    build_jd_resume_graph,
)


def test_diagnostics_report_only_run_scoped_identifiers_and_placement():
    technology = CoreTechnology(name='C#', aliases=[])
    plan = JobPlan(
        target_role='Private role', core_technologies=[technology],
        requirements=[JobRequirement(requirement='C#', priority='required')],
        story=RoleStory(role_mission='Private mission', defining_requirements=[], acceptance_test='Private'),
    )
    anchors = ResumeAnchors(
        name='Private Name', contacts=['private@example.test'], education=[],
        employment=[Employment(workplace='Private Employer', period='2020', location='', title='',
                               reference_bullets=[RoleReference(quote='Built C# API', requirement='C#')])],
    )
    state = {
        'job_plan': plan, 'anchors': anchors, 'revision_count': 1,
        'previous_resume': '## TECHNICAL SKILLS\n- C#',
        'resume': '## PROFESSIONAL EXPERIENCE\n- Built C# API.',
    }
    action = WriterAction(
        operation='address_core_stack', target='Private Name', weight=8, role_index=1,
        reference_id='role-1-reference-1', reference_quote='Built C# API', technologies=['C#'],
    )

    event = _diagnostic_event(state, [action])  # type: ignore[arg-type]
    assert event['technologies'][0] == {
        'id': 'tech-1', 'requirement_ids': ['req-1'], 'reference_ids': ['role-1-reference-1'],
        'previous_placement': 'elsewhere', 'placement': 'work_bullet',
    }
    assert event['applied_actions'] == []
    assert event['next_actions'][0]['reference_id'] == 'role-1-reference-1'
    serialized = json.dumps(event)
    for secret in ('Private', 'private@example.test', 'Built C# API', 'C#'):
        assert secret not in serialized


def test_graph_diagnostics_are_opt_in_and_do_not_expose_input():
    class FakeModel:
        def with_structured_output(self, schema, **kwargs):
            class Runner:
                async def ainvoke(self, messages):
                    if schema is JobPlan:
                        return JobPlan(target_role='Engineer', core_technologies=[CoreTechnology(name='C#', aliases=[])],
                                       requirements=[JobRequirement(requirement='C#', priority='required')],
                                       story=RoleStory(role_mission='API', defining_requirements=[], acceptance_test='delivery'))
                    if schema is ResumeAnchors:
                        return ResumeAnchors(name='Private Name', contacts=['private@example.test'], education=[],
                                             employment=[Employment(workplace='Private Company', period='2020', location='', title='',
                                                                    reference_bullets=[RoleReference(quote='Built C# API', requirement='C#')])])
                    if schema is StoryCritique:
                        return StoryCritique(writing_brief=RoleStory(role_mission='API', defining_requirements=[], acceptance_test='delivery'), pitfalls=[])
                    if schema is ProposedContent:
                        return ProposedContent(summary='Engineer', skill_groups=['Languages: C#'],
                                               roles=[ProposedRole(title='Engineer', bullets=['Built C# API.'])])
                    if schema is JDReview:
                        return JDReview(verdict='pass', score=90, revision_instructions=[], off_target_passages=[],
                                        requirements=[dict(requirement='C#', priority='required', coverage='covered', reason='Example')])
                    raise AssertionError(schema)
            return Runner()

    graph = build_jd_resume_graph(FakeModel())
    request = HumanMessage(content=(
        'RESUME:\nPrivate Name\nprivate@example.test\nPrivate Company | 2020\n'
        '- Built C# API\n\nJOB DESCRIPTION:\nBuild C# APIs.'
    ))
    for enabled in (False, True):
        result_state = asyncio.run(graph.ainvoke({'messages': [request], 'diagnostics_enabled': enabled}))
        result = JDResumeResult.model_validate_json(result_state['messages'][-1].content)
        assert (result.diagnostics is not None) is enabled
        if enabled:
            assert result.diagnostics['stop_reason'] == 'passed'
            encoded = json.dumps(result.diagnostics)
            for private in ('Private', 'private@example.test', 'Built C# API', 'C#'):
                assert private not in encoded
