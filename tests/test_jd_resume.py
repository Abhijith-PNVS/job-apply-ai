import asyncio
import re

from job_apply.dashboard import FoundryResumeGenerator
from job_apply.jd_resume import Employment, JobPlan, JDReview, ProposedContent, ProposedRole, ResumeAnchors, RoleStory, StoryCritique


import pytest


@pytest.mark.parametrize('counts,fail_reviews', [((1,), 0), ((6, 6), 1), ((10, 10, 10, 10, 10), 5),
                                                ((11, 10), 0), ((11, 11), 0)])
def test_default_resume_uses_optional_role_references_and_bounds_bullets(monkeypatch, counts, fail_reviews):
    calls = []
    reviews = []
    preparations = []
    source = 'Test Candidate\na@example.test\nCompany A | 2020 - Present | Remote\nOld Title: built legacy widgets\nBuilt Python migration checks.\nExample University, BS'
    job = 'Lead platform migrations using Python.'

    class FakeModel:
        def with_structured_output(self, schema, **kwargs):
            class Runner:
                async def ainvoke(self, messages):
                    if schema is JobPlan:
                        assert messages[-1].content == job
                        preparations.append('job')
                        return JobPlan(target_role='Platform Lead', core_technologies=[dict(name='Python', aliases=[])], story=RoleStory(role_mission='Deliver migrations',
                            defining_requirements=['Python'], acceptance_test='Original generic test'), requirements=[
                            dict(requirement='Python', priority='required'),
                            dict(requirement='Migration leadership', priority='required')])
                    if schema is ResumeAnchors:
                        preparations.append('anchors')
                        assert 'Migration leadership' in messages[-2].content
                        assert messages[-1].content == source
                        return ResumeAnchors(name='Test Candidate', contacts=['a@example.test'],
                            employment=[Employment(workplace='Company A', period='2020 - Present', location='Remote', title='Old Title', reference_bullets=[dict(quote='built legacy widgets', requirement='Unrelated topic'), dict(quote='not a source quote', requirement='Python'), dict(quote='Built Python migration checks.', requirement='Python'), dict(quote='Old Title', requirement='Migration leadership')])],
                            education=['Example University, BS'])
                    if schema is StoryCritique:
                        assert not calls and job in messages[-1].content
                        assert 'Original generic test' in messages[-1].content and 'legacy widgets' not in str(messages)
                        preparations.append('critic')
                        return StoryCritique(writing_brief=RoleStory(role_mission='Lead production migrations',
                            defining_requirements=['Migration leadership'], acceptance_test='Show migration ownership and outcome'),
                            pitfalls=['Do not substitute tool familiarity for ownership.'])
                    assert 'Show migration ownership and outcome' in str(messages)
                    assert 'Original generic test' not in str(messages)
                    if schema is JDReview:
                        assert job in messages[-1].content and '## PROFESSIONAL EXPERIENCE' in messages[-1].content
                        reviews.append(len(calls))
                        checks = [dict(requirement='Python', priority='required', coverage='covered', reason='Lists Python.')]
                        if len(reviews) > fail_reviews:
                            checks.append(dict(requirement='Migration leadership', priority='required', coverage='covered', reason='Role example.'))
                        return JDReview(verdict='pass', score=89, findings=[], revision_instructions=[], requirements=checks,
                                        off_target_passages=['Widget catalog'] if fail_reviews and len(reviews) == 1 else [])
                    assert schema is ProposedContent
                    assert 'Migration leadership' in messages[1].content
                    if reviews:
                        assert 'PREVIOUS RESUME:' in messages[-1].content and 'Migration leadership' in messages[-1].content
                    assert job in messages[1].content
                    assert 'built legacy widgets' not in messages[1].content
                    assert 'Old Title' in messages[1].content
                    if reviews:
                        import json
                        actions = json.loads(messages[-1].content.split('WRITER ACTIONS:\n')[1])
                        assert len(actions) <= 3
                        if len(reviews) == 1:
                            assert any(a['operation'] == 'remove_passage' and a['target'] == 'Widget catalog' for a in actions)
                    assert 'not a source quote' not in messages[1].content
                    assert 'a@example.test' not in messages[1].content
                    count = counts[len(calls)]
                    calls.append(count)
                    return ProposedContent(summary='Widget catalog' if len(reviews) < fail_reviews else 'Platform engineering', skill_groups=['Languages: Python'],
                        roles=[ProposedRole(title='Platform Lead', bullets=[f'Automated migration check {i} with {"Java" if len(reviews) < fail_reviews else "Python"} to catch regressions.' for i in range(count)])])
            return Runner()

    monkeypatch.setattr('job_apply.dashboard.build_foundry_chat_model', FakeModel)
    if counts[-1] > 10:
        with pytest.raises(ValueError, match='employment blocks and bullets'):
            asyncio.run(FoundryResumeGenerator().generate(source, job))
        assert calls == list(counts)
        return
    result = asyncio.run(FoundryResumeGenerator().generate(source, job))
    assert calls == list(counts)
    assert result.resume_markdown.count('- Automated migration check') == counts[-1]
    assert all(field in result.resume_markdown for field in ('Test Candidate', 'a@example.test',
        'Example University, BS', 'Company A | 2020 - Present', 'Old Title | Remote', 'Languages: Python'))
    assert 'legacy widgets' not in result.resume_markdown
    assert result.resume_markdown.startswith('# Test Candidate\na@example.test\n## PROFESSIONAL SUMMARY\n')
    assert preparations == ['job', 'anchors', 'critic']
    assert result.revision_count == (4 if fail_reviews > 4 else fail_reviews) == len(reviews) - 1
    assert result.review.score == 89
    assert result.review.verdict == ('revise' if fail_reviews > 4 else 'pass')
    assert result.job_match_percent == (50 if fail_reviews > 4 else 100)
    assert (result.status == 'revision_limit_reached') == (fail_reviews > 4)
    assert bool(result.core_stack_gaps) == (fail_reviews > 4)
    assert result.requires_local_approval and not result.automatic_submission_permitted


def test_core_stack_distinguishes_work_examples_from_related_or_listed_terms():
    from job_apply.jd_resume import CoreTechnology, _core_stack_gaps

    stack = [CoreTechnology(name='C#', aliases=['C Sharp']), CoreTechnology(name='.NET', aliases=['dotnet']),
             CoreTechnology(name='Java', aliases=[])]
    markdown = '## TECHNICAL SKILLS\n- C#\n## PROFESSIONAL EXPERIENCE\n- Built dotnet APIs and JavaScript clients.'
    gaps = _core_stack_gaps(stack, markdown)
    assert len(gaps) == 2
    assert gaps[0].startswith('C#: mentioned outside work examples only')
    assert gaps[1].startswith('Java: not mentioned')
    assert not _core_stack_gaps(stack[:2], markdown + '\n- Shipped C Sharp services.')


def test_core_aliases_do_not_substitute_other_technologies_or_prose():
    from job_apply.jd_resume import CoreTechnology

    assert not CoreTechnology(name='.NET Core', aliases=['.NET']).appears_in('Built .NET services')
    assert not CoreTechnology(name='C#', aliases=['C++']).appears_in('Built C++ services')
    assert not CoreTechnology(name='JavaScript', aliases=['TypeScript']).appears_in('Built TypeScript services')
    assert not CoreTechnology(name='Go', aliases=[]).appears_in('Helped the team go to market')
    assert not CoreTechnology(name='Go', aliases=[]).appears_in('Built go-to-market dashboards.')
    assert CoreTechnology(name='Go', aliases=['Golang']).appears_in('Built services with Go')
    assert CoreTechnology(name='Go', aliases=[]).appears_in('Shipped Go services that reduced latency.')
    assert CoreTechnology(name='C#', aliases=['C Sharp']).appears_in('Built services with C Sharp')


def test_experience_heading_at_start_is_recognized():
    from job_apply.jd_resume import CoreTechnology, _core_stack_gaps, _placement

    markdown = '## PROFESSIONAL EXPERIENCE\n- Built Python services.\n## EDUCATION\n- Java coursework.'
    assert _placement(CoreTechnology(name='Python', aliases=[]), markdown) == 'work_bullet'
    assert not _core_stack_gaps([CoreTechnology(name='Python', aliases=[])], markdown)
    assert _placement(CoreTechnology(name='Java', aliases=[]), markdown) == 'elsewhere'


def test_pdf_typography_is_equivalent_but_changed_dates_still_fail():
    from job_apply.jd_resume import _validate_anchors, _role_source_texts
    from job_apply.generation_errors import WorkflowValidationError

    source = 'Candidate\nField Oﬃce | 2020 – 2022\nBuilt APIs.'
    anchors = ResumeAnchors(name='Candidate', contacts=[], education=[], employment=[Employment(
        workplace='Field Office', period='2020 - 2022', location='', title='', reference_bullets=[])])
    _validate_anchors(source, anchors)
    assert 'Built APIs.' in _role_source_texts(source, anchors)[0]
    anchors.employment[0].period = '2019 - 2022'
    with pytest.raises(WorkflowValidationError, match='employment period'):
        _validate_anchors(source, anchors)


def test_role_source_spans_exclude_education_and_ambiguous_headers():
    from job_apply.jd_resume import _role_source_texts

    anchors = ResumeAnchors(name='Candidate', contacts=[], education=['University, BS'], employment=[
        Employment(workplace='Company A', period='2020 - 2022', location='', title='', reference_bullets=[])])
    source = ('Candidate\nCompany A | 2020 - 2022\nBuilt Java services.\n'
              'EDUCATION\nUniversity, BS\nBuilt a C# endpoint for coursework.')
    role_span, = _role_source_texts(source, anchors)
    assert 'Built Java services.' in role_span
    assert 'C# endpoint' not in role_span
    duplicate = source + '\nCompany A | 2020 - 2022\nOther work.'
    assert _role_source_texts(duplicate, anchors) == ['']


def test_ambiguous_later_employer_still_ends_previous_role_span():
    from job_apply.jd_resume import _role_source_texts

    anchors = ResumeAnchors(name='Candidate', contacts=[], education=[], employment=[
        Employment(workplace='Company A', period='2020 - 2022', location='', title='', reference_bullets=[]),
        Employment(workplace='Company B', period='2018 - 2020', location='', title='', reference_bullets=[])])
    source = ('Company A | 2020 - 2022\nBuilt Java services.\n'
              'Company B | 2018 - 2020\nBuilt C# services.\n'
              'Company B | 2018 - 2020\nBuilt Python services.')
    spans = _role_source_texts(source, anchors)
    assert spans[0] == 'Company A | 2020 - 2022 Built Java services.'
    assert spans[1] == ''


def test_source_inventory_rejects_omitted_immutable_details():
    from job_apply.jd_resume import _validate_anchor_inventory

    source = ('# Candidate\n'
              'candidate@example.test | +1 (555) 123-4567 | Example City, ST\n'
              '## PROFESSIONAL EXPERIENCE\n'
              '### Company A | 2022 - Present\n'
              '*Software Engineer | Remote*\n'
              '- Built Java services.\n'
              '### Company B | 2019 - 2022\n'
              '*Developer | Seattle*\n'
              '- Built Python services.\n'
              '## EDUCATION\n'
              'Example University, BS\n'
              'Second College, MS')
    roles = [Employment(workplace='Company A', period='2022 - Present', location='Remote',
                        title='Software Engineer', reference_bullets=[]),
             Employment(workplace='Company B', period='2019 - 2022', location='Seattle',
                        title='Developer', reference_bullets=[])]

    def anchors(*, contacts=None, employment=None, education=None):
        return ResumeAnchors(name='Candidate',
                             contacts=contacts if contacts is not None else
                             ['candidate@example.test', '+1 (555) 123-4567', 'Example City, ST'],
                             employment=employment if employment is not None else roles,
                             education=education if education is not None else
                             ['Example University, BS', 'Second College, MS'])

    _validate_anchor_inventory(source, anchors())
    with pytest.raises(ValueError, match='employment inventory'):
        _validate_anchor_inventory(source, anchors(employment=roles[:1]))
    with pytest.raises(ValueError, match='contact inventory'):
        _validate_anchor_inventory(source, anchors(contacts=['candidate@example.test', 'Example City, ST']))
    with pytest.raises(ValueError, match='contact inventory'):
        _validate_anchor_inventory(source, anchors(contacts=['candidate@example.test', '+1 (555) 123-4567']))
    with pytest.raises(ValueError, match='education inventory'):
        _validate_anchor_inventory(source, anchors(education=['Example University, BS']))
    with pytest.raises(ValueError, match='job title inventory'):
        _validate_anchor_inventory(source, anchors(employment=[roles[0].model_copy(update={'title': ''}), roles[1]]))


def test_plain_source_title_is_an_immutable_anchor():
    from job_apply.jd_resume import _validate_anchor_inventory

    source = 'Candidate\nCompany A | 2022 - Present\nSoftware Engineer\nBuilt Java services.'
    role = Employment(workplace='Company A', period='2022 - Present', location='',
                      title='Software Engineer', reference_bullets=[])
    _validate_anchor_inventory(source, ResumeAnchors(name='Candidate', contacts=[],
                                                     employment=[role], education=[]))
    with pytest.raises(ValueError, match='job title inventory'):
        _validate_anchor_inventory(source, ResumeAnchors(name='Candidate', contacts=[],
                                                         employment=[role.model_copy(update={'title': ''})], education=[]))


def test_source_inventory_ignores_prose_date_range_outside_role_header():
    from job_apply.jd_resume import _validate_anchor_inventory

    source = ('# Candidate\n## PROFESSIONAL SUMMARY\n'
              'Migrated from a 2018 - 2020 baseline.\n'
              '## PROFESSIONAL EXPERIENCE\n### Company A | 2022 - Present\n'
              '*Engineer | Remote*\n- Built services.\n')
    anchors = ResumeAnchors(name='Candidate', contacts=[], education=[], employment=[
        Employment(workplace='Company A', period='2022 - Present', location='Remote',
                   title='Engineer', reference_bullets=[]),
    ])
    _validate_anchor_inventory(source, anchors)


def test_source_inventory_detects_omitted_stacked_employment_role():
    from job_apply.jd_resume import _validate_anchor_inventory

    source = ('Candidate\n## EXPERIENCE\nAcme\nSenior Engineer\n'
              'Jan 2022 - Dec 2024\n- Built services.\n')
    with pytest.raises(ValueError, match='employment inventory'):
        _validate_anchor_inventory(
            source, ResumeAnchors(name='Candidate', contacts=[], education=[], employment=[])
        )


def test_omitted_employer_stops_graph_before_writing():
    from langchain_core.messages import HumanMessage
    from job_apply.jd_resume import build_jd_resume_graph

    class FakeModel:
        def with_structured_output(self, schema, **kwargs):
            class Runner:
                async def ainvoke(self, messages):
                    if schema is JobPlan:
                        return JobPlan(target_role='Engineer', core_technologies=[],
                                       requirements=[dict(requirement='Java', priority='required')],
                                       story=RoleStory(role_mission='Build services',
                                                       defining_requirements=['Java'], acceptance_test='Deliver'))
                    if schema is ResumeAnchors:
                        return ResumeAnchors(name='Candidate', contacts=['candidate@example.test'],
                                             employment=[Employment(workplace='Company A', period='2022 - Present',
                                                                    location='', title='Engineer', reference_bullets=[])],
                                             education=['Example University, BS'])
                    raise AssertionError('Writer must not see a shortened source inventory.')
            return Runner()

    source = ('Candidate\ncandidate@example.test\nCompany A | 2022 - Present\nEngineer\n'
              'Company B | 2019 - 2022\nDeveloper\nExample University, BS')
    request = HumanMessage(content=f'RESUME:\n{source}\nJOB DESCRIPTION:\nBuild Java services.')
    with pytest.raises(ValueError, match='employment inventory'):
        asyncio.run(build_jd_resume_graph(FakeModel()).ainvoke({'messages': [request]}))


@pytest.mark.parametrize('add_after_review', [False, True])
def test_new_technology_and_points_are_not_evidence_gated(monkeypatch, add_after_review):
    source = 'Candidate\nCompany A | 2022\nBuilt Java APIs.\nUniversity, BS'
    requirement = 'Deliver C# services'
    calls = []

    class FakeModel:
        def with_structured_output(self, schema, **kwargs):
            class Runner:
                async def ainvoke(self, messages):
                    if schema is JobPlan:
                        return JobPlan(target_role='Engineer', core_technologies=[dict(name='C#', aliases=[])],
                            requirements=[dict(requirement=requirement, priority='required')],
                            story=RoleStory(role_mission='Deliver APIs', defining_requirements=[requirement], acceptance_test='Deliver'))
                    if schema is ResumeAnchors:
                        return ResumeAnchors(name='Candidate', contacts=[], education=['University, BS'],
                            employment=[Employment(workplace='Company A', period='2022', location='', title='', reference_bullets=[])])
                    if schema is StoryCritique:
                        return StoryCritique(writing_brief=RoleStory(role_mission='Deliver APIs',
                            defining_requirements=[requirement], acceptance_test='Deliver'), pitfalls=[])
                    if schema is ProposedContent:
                        calls.append(messages)
                        bullet = 'Built C# APIs using .NET Core.' if not add_after_review or len(calls) > 1 else 'Built Java APIs.'
                        return ProposedContent(summary='Engineer', skill_groups=['Languages: C#', 'Frameworks: .NET Core'],
                            roles=[ProposedRole(title='Lead Engineer', bullets=[bullet])])
                    assert schema is JDReview
                    return JDReview(verdict='pass', score=90, revision_instructions=[],
                        requirements=[dict(requirement=requirement, priority='required', coverage='covered', reason='Reviewed')],
                        off_target_passages=[])
            return Runner()

    monkeypatch.setattr('job_apply.dashboard.build_foundry_chat_model', FakeModel)
    result = asyncio.run(FoundryResumeGenerator().generate(source, requirement))
    assert len(calls) == (2 if add_after_review else 1)
    assert 'Built C# APIs using .NET Core.' in result.resume_markdown
    assert all(value in result.resume_markdown for value in ('Lead Engineer', 'Company A | 2022', 'University, BS'))
    assert result.review.verdict == 'pass'
    assert not result.core_stack_gaps and not result.confirmation_items
    assert result.requires_local_approval and not result.automatic_submission_permitted


@pytest.mark.parametrize('scores,expected_status', [
    ([70] * 5, 'revision_limit_reached'),
    ([93], 'score_threshold_reached'),
    ([92, 93], 'score_threshold_reached'),
])
def test_missing_job_technology_stops_at_score_or_revision_limit(monkeypatch, scores, expected_status):
    calls = []

    class FakeModel:
        def with_structured_output(self, schema, **kwargs):
            class Runner:
                async def ainvoke(self, messages):
                    if schema is JobPlan:
                        return JobPlan(target_role='Engineer', core_technologies=[dict(name='C#', aliases=[])],
                            requirements=[dict(requirement='C#', priority='required')],
                            story=RoleStory(role_mission='Build services', defining_requirements=[], acceptance_test='Build'))
                    if schema is ResumeAnchors:
                        return ResumeAnchors(name='Candidate', contacts=[], education=[], employment=[
                            Employment(workplace='Company A', period='2022', location='', title='', reference_bullets=[])])
                    if schema is StoryCritique:
                        return StoryCritique(writing_brief=RoleStory(role_mission='Build services',
                            defining_requirements=[], acceptance_test='Build'), pitfalls=[])
                    if schema is ProposedContent:
                        calls.append(messages)
                        return ProposedContent(summary='Engineer', skill_groups=[], roles=[
                            ProposedRole(title='Engineer', bullets=['Built Java APIs.'])])
                    assert schema is JDReview
                    return JDReview(verdict='revise', score=scores[len(calls) - 1], revision_instructions=[],
                        requirements=[dict(requirement='C#', priority='required', coverage='missing', reason='Missing')],
                        off_target_passages=[])
            return Runner()

    monkeypatch.setattr('job_apply.dashboard.build_foundry_chat_model', FakeModel)
    result = asyncio.run(FoundryResumeGenerator().generate('Candidate\nCompany A | 2022\nBuilt Java APIs.', 'Use C#.'))
    assert len(calls) == len(scores) and result.revision_count == len(scores) - 1
    assert result.status == expected_status
    assert result.review.verdict == 'revise' and result.requires_local_approval
    assert result.confirmation_items == [] and result.core_stack_gaps


def test_target_role_and_ordered_employment_reach_all_stages_on_revision(monkeypatch):
    import json

    target = 'Senior Platform Engineer (Individual Contributor)'
    source = ('Candidate\nCompany A | 2022 - Present | Remote\n'
              'Company B | 2019 - 2022 | Seattle\nUniversity, BS')
    writer_calls = []
    reviews = []

    class FakeModel:
        def with_structured_output(self, schema, **kwargs):
            class Runner:
                async def ainvoke(self, messages):
                    if schema is JobPlan:
                        assert 'individual contributor' in messages[0].content
                        assert 'do not assume a lead is a manager' in messages[0].content
                        return JobPlan(target_role=target, core_technologies=[],
                            requirements=[dict(requirement='Platform delivery', priority='required')],
                            story=RoleStory(role_mission='Build platforms', defining_requirements=[], acceptance_test='Deliver'))
                    if schema is ResumeAnchors:
                        return ResumeAnchors(name='Candidate', contacts=[], education=['University, BS'], employment=[
                            Employment(workplace='Company A', period='2022 - Present', location='Remote', title='', reference_bullets=[]),
                            Employment(workplace='Company B', period='2019 - 2022', location='Seattle', title='', reference_bullets=[])])
                    assert target in messages[1].content
                    if schema is StoryCritique:
                        return StoryCritique(writing_brief=RoleStory(role_mission='Build platforms',
                            defining_requirements=[], acceptance_test='Deliver'), pitfalls=[])
                    if schema is ProposedContent:
                        context = messages[1].content.split('ORDERED EMPLOYMENT CONTEXT: ')[1].split('\n')[0]
                        assert json.loads(context) == [
                            {'workplace': 'Company A', 'period': '2022 - Present', 'location': 'Remote', 'historical_title': ''},
                            {'workplace': 'Company B', 'period': '2019 - 2022', 'location': 'Seattle', 'historical_title': ''}]
                        assert 'OPTIONAL ROLE REFERENCES: [[], []]' in messages[1].content
                        if writer_calls:
                            assert 'PREVIOUS RESUME:' in messages[-1].content
                        writer_calls.append(messages)
                        return ProposedContent(summary='Platform engineer', skill_groups=['Cloud: Azure'], roles=[
                            ProposedRole(title='Engineer', bullets=['Built Azure platforms.']),
                            ProposedRole(title='Developer', bullets=['Built delivery tooling.'])])
                    assert schema is JDReview
                    reviews.append(messages)
                    return JDReview(verdict='revise' if len(reviews) == 1 else 'pass', score=90,
                        revision_instructions=['Clarify platform delivery'] if len(reviews) == 1 else [],
                        requirements=[dict(requirement='Platform delivery', priority='required',
                                           coverage='covered', reason='Work examples')], off_target_passages=[])
            return Runner()

    monkeypatch.setattr('job_apply.dashboard.build_foundry_chat_model', FakeModel)
    result = asyncio.run(FoundryResumeGenerator().generate(source, 'Senior Platform Engineer; platform delivery.'))
    assert len(writer_calls) == len(reviews) == 2
    assert result.target_role == target
    assert 'Built Azure platforms.' in result.resume_markdown
    assert result.resume_markdown.index('Company A | 2022 - Present') < result.resume_markdown.index('Company B | 2019 - 2022')
    assert 'University, BS' in result.resume_markdown
    assert result.requires_local_approval and not result.automatic_submission_permitted


@pytest.mark.parametrize('target_role', [
    'Junior Software Engineer',
    'Software Engineer (Mid-level)',
    'Senior Software Engineer',
    'Staff Software Engineer',
    'Principal Software Engineer',
    'Enterprise Architect',
])
def test_writer_uses_target_level_and_employment_context_for_draft_and_revision(monkeypatch, target_role):
    """Level-aware writing applies across roles, not just full-stack postings."""
    import json

    source = ('Test Candidate\nCompany A | 2022 - Present\nBuilt service APIs.\n'
              'Company B | 2019 - 2022\nImplemented data integrations.\nExample University, BS')
    job = f'{target_role}: deliver product services and operate them in production.'
    writer_calls = []
    review_calls = []

    class FakeModel:
        def with_structured_output(self, schema, **kwargs):
            class Runner:
                async def ainvoke(self, messages):
                    if schema is JobPlan:
                        return JobPlan(target_role=target_role, core_technologies=[],
                            requirements=[dict(requirement='Deliver product services', priority='required')],
                            story=RoleStory(role_mission='Deliver services',
                                defining_requirements=['Deliver product services'],
                                acceptance_test='Show delivery and operation'))
                    if schema is ResumeAnchors:
                        return ResumeAnchors(name='Test Candidate', contacts=[],
                            education=['Example University, BS'], employment=[
                                Employment(workplace='Company A', period='2022 - Present',
                                           location='', title='', reference_bullets=[]),
                                Employment(workplace='Company B', period='2019 - 2022',
                                           location='', title='', reference_bullets=[])])
                    if schema is StoryCritique:
                        return StoryCritique(writing_brief=RoleStory(role_mission='Deliver services',
                            defining_requirements=['Deliver product services'],
                            acceptance_test='Show delivery and operation'), pitfalls=[])
                    if schema is ProposedContent:
                        writer_calls.append(messages)
                        return ProposedContent(summary='Software engineer delivering product services.',
                            skill_groups=['Backend & APIs: REST'], roles=[
                                ProposedRole(title='Software Engineer', bullets=['Delivered service APIs.']),
                                ProposedRole(title='Software Developer', bullets=['Implemented data integrations.'])])
                    assert schema is JDReview
                    review_calls.append(messages)
                    return JDReview(verdict='revise' if len(review_calls) == 1 else 'pass',
                        score=74 if len(review_calls) == 1 else 90,
                        revision_instructions=['Make a delivery decision and outcome concrete']
                        if len(review_calls) == 1 else [],
                        requirements=[dict(requirement='Deliver product services', priority='required',
                                           coverage='covered', reason='Service delivery example')],
                        off_target_passages=[])
            return Runner()

    monkeypatch.setattr('job_apply.dashboard.build_foundry_chat_model', FakeModel)
    result = asyncio.run(FoundryResumeGenerator().generate(source, job))

    assert len(writer_calls) == len(review_calls) == 2
    for messages in writer_calls:
        assert f'TARGET ROLE (from the job description): {target_role}' in messages[1].content
        context = messages[1].content.split('ORDERED EMPLOYMENT CONTEXT: ', 1)[1].split('\n', 1)[0]
        assert json.loads(context) == [
            {'workplace': 'Company A', 'period': '2022 - Present', 'location': '', 'historical_title': ''},
            {'workplace': 'Company B', 'period': '2019 - 2022', 'location': '', 'historical_title': ''},
        ]

    guidance = writer_calls[0][0].content.casefold()
    for level_pattern in (r'early|entry|junior', r'mid', r'senior', r'staff',
                          r'principal', r'architect'):
        assert re.search(level_pattern, guidance), level_pattern
    assert re.search(r'(?:target|job).{0,100}(?:level|seniority)|'
                     r'(?:level|seniority).{0,100}(?:target|job)', guidance)
    assert re.search(r'(?:historical|employment|earlier).{0,130}(?:role|scope|level)|'
                     r'(?:role|scope|level).{0,130}(?:historical|employment|earlier)', guidance)
    assert writer_calls[1][0].content == writer_calls[0][0].content
    assert 'PREVIOUS RESUME:' in writer_calls[1][-1].content
    assert re.search(r'(?i)(?:level|seniority|scope|ownership|outcome)',
                     writer_calls[1][-1].content)
    assert result.revision_count == 1 and result.review.verdict == 'pass'


def test_writer_requests_contextual_end_to_end_examples_and_behavior_in_experience(monkeypatch):
    """Product UI is conditional; ownership and influence belong in work examples."""
    source = 'Test Candidate\nCompany A | 2022 - Present\nBuilt service APIs.\nExample University, BS'
    job = 'Senior Full Stack Engineer: build a product interface and supporting services.'
    writer_system_prompts = []

    class FakeModel:
        def with_structured_output(self, schema, **kwargs):
            class Runner:
                async def ainvoke(self, messages):
                    if schema is JobPlan:
                        return JobPlan(target_role='Senior Full Stack Engineer', core_technologies=[],
                            requirements=[dict(requirement='Product interface delivery', priority='required')],
                            story=RoleStory(role_mission='Ship product experiences',
                                defining_requirements=['Product interface delivery'],
                                acceptance_test='Show product delivery'))
                    if schema is ResumeAnchors:
                        return ResumeAnchors(name='Test Candidate', contacts=[],
                            education=['Example University, BS'], employment=[Employment(
                                workplace='Company A', period='2022 - Present', location='',
                                title='', reference_bullets=[])])
                    if schema is StoryCritique:
                        return StoryCritique(writing_brief=RoleStory(role_mission='Ship product experiences',
                            defining_requirements=['Product interface delivery'],
                            acceptance_test='Show product delivery'), pitfalls=[])
                    if schema is ProposedContent:
                        writer_system_prompts.append(messages[0].content)
                        assert job in messages[1].content
                        return ProposedContent(summary='Software engineer delivering product systems.',
                            skill_groups=['Backend & APIs: REST'], roles=[ProposedRole(
                                title='Engineer', bullets=['Delivered product service APIs.'])])
                    assert schema is JDReview
                    return JDReview(verdict='pass', score=90, revision_instructions=[],
                        requirements=[dict(requirement='Product interface delivery', priority='required',
                                           coverage='covered', reason='Product example')],
                        off_target_passages=[])
            return Runner()

    monkeypatch.setattr('job_apply.dashboard.build_foundry_chat_model', FakeModel)
    asyncio.run(FoundryResumeGenerator().generate(source, job))

    assert len(writer_system_prompts) == 1
    guidance = writer_system_prompts[0].casefold()
    assert re.search(r'(?:user|business).{0,140}(?:need|problem)|'
                     r'(?:need|problem).{0,140}(?:user|business)', guidance)
    assert re.search(r'architec|design', guidance)
    assert re.search(r'trade.?off|technical decision', guidance)
    assert re.search(r'deliver|implement', guidance)
    assert re.search(r'operat|production', guidance)
    assert re.search(r'measur|outcome|scale', guidance)
    assert re.search(r'(?:user.facing|interface|front.end|\bui\b)', guidance)
    assert re.search(r'(?i)(?:if|when|where|relevant|calls for|requires).{0,180}'
                     r'(?:user.facing|interface|front.end|\bui\b)|'
                     r'(?:user.facing|interface|front.end|\bui\b).{0,180}'
                     r'(?:if|when|where|relevant|calls for|requires)', guidance)
    assert re.search(r'mentor|influenc|leadership|cross.team', guidance)
    assert re.search(r'(?i)(?:mentor|influenc|leadership|cross.team).{0,180}'
                     r'(?:experience|bullet|action)|'
                     r'(?:experience|bullet|action).{0,180}'
                     r'(?:mentor|influenc|leadership|cross.team)', guidance)
    assert 'technical skills' in guidance


def _generate_with_quality_drafts(monkeypatch, first: ProposedContent, corrected: ProposedContent,
                                  *, invalid_on_revision: bool = False):
    """Exercise the real graph with only synthetic resume/JD data and a fake model."""
    source = ('Candidate\ncandidate@example.test\n'
              'Company A | 2021 - Present | Seattle, WA\n'
              'Built Python REST APIs with FastAPI.\nUniversity, BS')
    job = ('Python Developer: build Python REST APIs with FastAPI. '
           'The role is onsite in Boston, MA; relocation and visa details are discussed separately.')
    writer_calls = []
    review_calls = []

    class FakeModel:
        def with_structured_output(self, schema, **kwargs):
            class Runner:
                async def ainvoke(self, messages):
                    if schema is JobPlan:
                        return JobPlan(target_role='Python Developer',
                            core_technologies=[dict(name='Python', aliases=[]), dict(name='FastAPI', aliases=[])],
                            requirements=[dict(requirement='Python REST APIs', priority='required')],
                            story=RoleStory(role_mission='Build APIs',
                                defining_requirements=['Python REST APIs'], acceptance_test='Deliver APIs'))
                    if schema is ResumeAnchors:
                        return ResumeAnchors(name='Candidate', contacts=['candidate@example.test'],
                            education=['University, BS'], employment=[Employment(
                                workplace='Company A', period='2021 - Present', location='Seattle, WA',
                                title='', reference_bullets=[])])
                    if schema is StoryCritique:
                        return StoryCritique(writing_brief=RoleStory(role_mission='Build APIs',
                            defining_requirements=['Python REST APIs'], acceptance_test='Deliver APIs'), pitfalls=[])
                    if schema is ProposedContent:
                        writer_calls.append(messages)
                        bad_call = 2 if invalid_on_revision else 1
                        return first if len(writer_calls) == bad_call else corrected
                    assert schema is JDReview
                    review_calls.append(messages)
                    request_revision = invalid_on_revision and len(review_calls) == 1
                    return JDReview(verdict='revise' if request_revision else 'pass',
                        score=80 if request_revision else 90,
                        revision_instructions=['Sharpen the API delivery example'] if request_revision else [],
                        requirements=[dict(requirement='Python REST APIs', priority='required',
                                           coverage='covered', reason='API delivery example')],
                        off_target_passages=[])
            return Runner()

    monkeypatch.setattr('job_apply.dashboard.build_foundry_chat_model', FakeModel)
    return asyncio.run(FoundryResumeGenerator().generate(source, job)), len(writer_calls)


def test_summary_excludes_job_search_logistics_but_preserves_historical_role_location(monkeypatch):
    bad = ProposedContent(
        summary='Python developer based in Boston, available onsite and willing to relocate; any visa accepted.',
        skill_groups=['Languages: Python', 'Frameworks: FastAPI'],
        roles=[ProposedRole(title='Python Engineer', bullets=['Built Python REST APIs with FastAPI.'])])
    corrected = ProposedContent(
        summary='Python developer building REST APIs with FastAPI for backend services.',
        skill_groups=bad.skill_groups, roles=bad.roles)

    result, writer_calls = _generate_with_quality_drafts(monkeypatch, bad, corrected)
    assert writer_calls == 2
    summary = result.resume_markdown.split('## PROFESSIONAL SUMMARY\n', 1)[1].split('\n## TECHNICAL SKILLS', 1)[0]
    assert 'Python' in summary and 'API' in summary
    assert not re.search(r'(?i)\b(?:Boston|Seattle|onsite|on-site|relocat\w*|visa|local candidate)\b', summary)
    assert '*Python Engineer | Seattle, WA*' in result.resume_markdown
    assert result.requires_local_approval and not result.automatic_submission_permitted


def test_skills_are_categorized_technical_entries_not_prose_or_soft_skills(monkeypatch):
    bad = ProposedContent(
        summary='Python developer building REST APIs with FastAPI for backend services.',
        skill_groups=['Python and SQL for building reliable applications',
                      'Strengths: communication, teamwork, leadership',
                      'Frameworks: FastAPI and eager to learn',
                      'Location & Work Authorization: Boston, visa status, willing to relocate'],
        roles=[ProposedRole(title='Python Engineer', bullets=['Built Python REST APIs with FastAPI.'])])
    corrected = ProposedContent(
        summary=bad.summary,
        skill_groups=['Languages: Python, SQL', 'Frameworks: FastAPI', 'Databases: PostgreSQL', 'Tools: Git'],
        roles=bad.roles)

    result, writer_calls = _generate_with_quality_drafts(monkeypatch, bad, corrected)
    assert writer_calls == 2
    section = result.resume_markdown.split('## TECHNICAL SKILLS\n', 1)[1].split('\n## PROFESSIONAL EXPERIENCE', 1)[0]
    lines = section.splitlines()
    assert lines and all(line.startswith('- ') and ': ' in line and len(line) <= 100 for line in lines)
    categories = [line[2:].split(': ', 1)[0].casefold() for line in lines]
    assert len(categories) == len(set(categories))
    assert all(term in section for term in ('Python', 'SQL', 'FastAPI'))
    assert not re.search(r'(?i)\b(?:communication|teamwork|leadership|eager to learn|availability|onsite|Boston|visa|relocat\w*)\b', section)
    assert result.requires_local_approval and not result.automatic_submission_permitted


def test_persistent_nonprofessional_summary_and_skills_fail_without_exposing_text(monkeypatch):
    from job_apply.generation_errors import ValidationIssue, WorkflowValidationError

    bad = ProposedContent(
        summary='Based in Boston, willing to relocate for any visa.',
        skill_groups=['Location & Work Authorization: Boston, visa status'],
        roles=[ProposedRole(title='Python Engineer', bullets=['Built Python REST APIs with FastAPI.'])])
    with pytest.raises(WorkflowValidationError) as error:
        _generate_with_quality_drafts(monkeypatch, bad, bad)
    assert error.value.issue is ValidationIssue.PRESENTATION
    assert 'Boston' not in str(error.value) and 'visa status' not in str(error.value)


def test_revision_writer_also_retries_summary_and_skill_presentation(monkeypatch):
    bad = ProposedContent(
        summary='Python developer onsite in Boston and willing to relocate.',
        skill_groups=['Location & Work Authorization: Boston', 'Strengths: communication and leadership'],
        roles=[ProposedRole(title='Python Engineer', bullets=['Built Python REST APIs with FastAPI.'])])
    corrected = ProposedContent(
        summary='Python developer delivering REST APIs with FastAPI for backend services.',
        skill_groups=['Languages: Python', 'Frameworks: FastAPI'], roles=bad.roles)

    result, writer_calls = _generate_with_quality_drafts(
        monkeypatch, bad, corrected, invalid_on_revision=True)
    assert writer_calls == 3
    assert result.revision_count == 1 and result.review.verdict == 'pass'
    assert 'onsite in Boston' not in result.resume_markdown
    assert 'Strengths: communication' not in result.resume_markdown
    assert '*Python Engineer | Seattle, WA*' in result.resume_markdown


def test_presentation_rejects_logistics_and_prose_skills_but_allows_technical_hybrid_summary():
    from job_apply.jd_resume import _is_application_constraint, _presentation_issues

    def issues_for(group: str) -> list[str]:
        content = ProposedContent(
            summary='Designed hybrid cloud architecture for Python data platforms.',
            skill_groups=[group], roles=[])
        return _presentation_issues(content)

    assert issues_for('Location & Work Authorization: eligible to work') == ['skills']
    assert issues_for('Frameworks: FastAPI and eager to learn') == ['skills']
    assert issues_for('Frameworks: FastAPI') == []
    assert _is_application_constraint('Visa eligibility') is True
    assert _is_application_constraint('Experience with Visa payment APIs') is False
    ordinary = ProposedContent(
        summary='Built services in Python, in addition to Java.',
        skill_groups=['Languages: Python, Java'], roles=[])
    assert _presentation_issues(ordinary) == []


def test_application_logistics_do_not_become_scored_resume_requirements(monkeypatch):
    import json

    source = ('Candidate\ncandidate@example.test\n'
              'Company A | 2021 - Present | Seattle, WA\n'
              'Built Python REST APIs with FastAPI.\nUniversity, BS')
    job = ('Python Developer: build Python REST APIs with FastAPI. '
           'Must be local to Boston, MA, work onsite in Boston, and meet visa requirements.')
    technical_requirement = 'Python REST API development'
    reviewed_checklists = []

    class FakeModel:
        def with_structured_output(self, schema, **kwargs):
            class Runner:
                async def ainvoke(self, messages):
                    if schema is JobPlan:
                        return JobPlan(target_role='Python Developer',
                            core_technologies=[dict(name='Python', aliases=[]), dict(name='FastAPI', aliases=[])],
                            requirements=[
                                dict(requirement=technical_requirement, priority='required'),
                                dict(requirement='Local to Boston, MA', priority='required'),
                                dict(requirement='Onsite work in Boston', priority='required'),
                                dict(requirement='Visa eligibility', priority='required'),
                            ],
                            story=RoleStory(role_mission='Build APIs',
                                defining_requirements=[technical_requirement, 'Local to Boston, MA'],
                                acceptance_test='Deliver APIs'))
                    if schema is ResumeAnchors:
                        return ResumeAnchors(name='Candidate', contacts=['candidate@example.test'],
                            education=['University, BS'], employment=[Employment(
                                workplace='Company A', period='2021 - Present', location='Seattle, WA',
                                title='', reference_bullets=[])])
                    if schema is StoryCritique:
                        return StoryCritique(writing_brief=RoleStory(role_mission='Build APIs',
                            defining_requirements=[technical_requirement], acceptance_test='Deliver APIs'),
                            pitfalls=[])
                    if schema is ProposedContent:
                        return ProposedContent(
                            summary='Python developer delivering REST APIs with FastAPI for backend services.',
                            skill_groups=['Languages: Python', 'Frameworks: FastAPI'],
                            roles=[ProposedRole(title='Python Engineer',
                                bullets=['Built Python REST APIs with FastAPI.'])])
                    assert schema is JDReview
                    checklist_json = messages[-1].content.split(
                        'Score each planned requirement once using its exact label and priority:\n', 1)[1].split(
                            '\nJudge role fit', 1)[0]
                    reviewed_checklists.append(json.loads(checklist_json)['requirements'])
                    return JDReview(verdict='pass', score=90, revision_instructions=[],
                        requirements=[dict(requirement=technical_requirement, priority='required',
                                           coverage='covered', reason='API delivery example')],
                        off_target_passages=[])
            return Runner()

    monkeypatch.setattr('job_apply.dashboard.build_foundry_chat_model', FakeModel)
    result = asyncio.run(FoundryResumeGenerator().generate(source, job))

    assert reviewed_checklists == [[{'requirement': technical_requirement, 'priority': 'required'}]]
    assert [check.requirement for check in result.review.requirements] == [technical_requirement]
    assert result.job_match_percent == 100
    assert '*Python Engineer | Seattle, WA*' in result.resume_markdown
    assert result.requires_local_approval and not result.automatic_submission_permitted
