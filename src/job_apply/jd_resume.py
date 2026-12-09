"""JD-led working resumes. Identity and employment anchors are not writer output."""

import json
import re
from collections import Counter
import unicodedata
from typing import Literal
from typing_extensions import NotRequired

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field

from job_apply.foundry_workflow import HostedState, _human_conversation_text, _split_request
from job_apply.generation_errors import ValidationIssue, WorkflowValidationError
from job_apply.resume_design import CLASSIC_ATS


class RoleReference(BaseModel):
    quote: str
    requirement: str


class Employment(BaseModel):
    workplace: str
    period: str
    location: str
    title: str
    reference_bullets: list[RoleReference]


class ResumeAnchors(BaseModel):
    name: str
    contacts: list[str]
    employment: list[Employment]
    education: list[str]


class ProposedRole(BaseModel):
    title: str
    bullets: list[str]


class ProposedContent(BaseModel):
    summary: str
    skill_groups: list[str]
    roles: list[ProposedRole]


class JobRequirement(BaseModel):
    requirement: str
    priority: Literal['required', 'preferred']


class RoleStory(BaseModel):
    role_mission: str
    defining_requirements: list[str]
    acceptance_test: str


class CoreTechnology(BaseModel):
    name: str
    aliases: list[str]

    def appears_in(self, text: str) -> bool:
        # Model-provided aliases can be adjacent technologies rather than synonyms.
        synonyms = {'c sharp': 'c#', 'dotnet': '.net', 'golang': 'go',
                    'js': 'javascript', 'ts': 'typescript'}
        canonical = lambda value: synonyms.get(value.strip().casefold(), value.strip().casefold())
        terms = [self.name, *(a for a in self.aliases if canonical(a) == canonical(self.name))]
        for term in terms:
            if not term.strip():
                continue
            pattern = rf'(?<![\w+#]){re.escape(term.strip())}(?![\w+#])'
            if canonical(self.name) == 'go' and term.strip().casefold() == 'go':
                # Bare "go" is ordinary prose; require an implementation context or noun.
                pattern = (r'\bgo\b(?=\s+(?:services?|apis?|backends?|microservices?|'
                           r'applications?|workers?|libraries|modules|code|programs?|pipelines?|'
                           r'sdks?|runtimes?)\b)|'
                           r'\b(?:using|with|in|built|developed|implemented|wrote|written in|'
                           r'shipped|deployed|maintained|scaled)\s+go\b'
                           r'(?![\s-]+(?:to|ahead|live|forward|back|through|on)\b)')
            if re.search(pattern, text, re.I):
                return True
        return False


class JobPlan(BaseModel):
    core_technologies: list[CoreTechnology]
    target_role: str
    requirements: list[JobRequirement]
    story: RoleStory


class StoryCritique(BaseModel):
    writing_brief: RoleStory
    pitfalls: list[str]


class WriterAction(BaseModel):
    operation: Literal['address_core_stack', 'address_requirement', 'remove_passage', 'revise_text']
    target: str
    weight: int
    disposition: Literal['rewrite', 'needs_confirmation'] = 'rewrite'
    role_index: int | None = None
    reference_id: str | None = None
    reference_quote: str | None = None
    technologies: list[str] = Field(default_factory=list)


class ResumeState(HostedState):
    actions: NotRequired[list[WriterAction]]
    previous_resume: NotRequired[str]
    anchors: NotRequired[ResumeAnchors]
    job_plan: NotRequired[JobPlan]
    critique: NotRequired[StoryCritique]
    core_stack_gaps: NotRequired[list[str]]
    diagnostics_enabled: NotRequired[bool]
    diagnostic_events: NotRequired[list[dict]]


class RequirementCheck(JobRequirement):
    coverage: Literal['covered', 'partial', 'missing']
    reason: str


class JDReview(BaseModel):
    verdict: Literal['pass', 'revise']
    score: int = Field(ge=0, le=100)
    revision_instructions: list[str]
    requirements: list[RequirementCheck]
    off_target_passages: list[str]

    def match_percent(self) -> int:
        possible = earned = 0
        for item in self.requirements:
            weight = 3 if item.priority == 'required' else 1
            possible += 2 * weight
            earned += weight * {'covered': 2, 'partial': 1, 'missing': 0}[item.coverage]
        if not possible:
            raise WorkflowValidationError(ValidationIssue.REVIEW)
        return round(100 * earned / possible)


class JDResumeResult(BaseModel):
    status: str = 'jd_resume_for_confirmation'
    target_role: str = ''
    resume_markdown: str
    review: JDReview
    job_match_percent: int
    core_stack_gaps: list[str]
    confirmation_items: list[str] = Field(default_factory=list)
    diagnostics: dict | None = None
    previous_resume: str | None = None
    revision_count: int = 0
    requires_local_approval: bool = True
    automatic_submission_permitted: bool = False


_APPLICATION_LOGISTICS = re.compile(
    r'\b(?:relocat\w*|commut\w*|sponsorship|work\s+authori[sz]\w*|'
    r'visa\s+(?:eligibility|status|sponsorship|sponsor(?:ship)?|requirements?|authorization|required)|'
    r'(?:work\s+)?(?:visa|immigration)\s+(?:eligibility|status|sponsorship|authorization|required)|'
    r'(?:require|needs?|must|eligible).{0,30}\bvisa\b|'
    r'authori[sz]ed\s+to\s+work|eligible\s+to\s+work|work\s+permit|green\s+card|'
    r'citizen(?:ship)?|(?:on[\s-]?site|hybrid|remote)\s+'
    r'(?:work|role|position|opportunity|schedule|arrangement|only\b|in\b)|'
    r'(?:work|working|role|position)\s+(?:on[\s-]?site|hybrid|remote)\b|'
    r'(?:available|willing|open)\s+(?:(?:for|to\s+work)\s+)?'
    r'(?:on[\s-]?site|hybrid|remote)\b|'
    r'(?:based|located|living|residing)\s+in|(?:local|nearby)\s+(?:to|candidate|resident)|'
    r'only\s+locals?\b|locals?\s+only\b|'
    r'willing\s+to\s+(?:move|travel)|open\s+to\s+(?:move|work))\b', re.I
)
_CITY_STATE = re.compile(
    r'\b[A-Z][a-z]+(?:\s+[A-Z][a-z]+){0,2},\s*'
    r'(?:AL|AK|AZ|AR|CA|CO|CT|DE|FL|GA|HI|ID|IL|IN|IA|KS|KY|LA|ME|MD|MA|MI|'
    r'MN|MS|MO|MT|NE|NV|NH|NJ|NM|NY|NC|ND|OH|OK|OR|PA|RI|SC|SD|TN|TX|UT|'
    r'VT|VA|WA|WV|WI|WY|DC)\b'
)
_SKILL_CATEGORY = re.compile(r'[A-Za-z][A-Za-z0-9 &/+.-]{0,39}')
_NONTECHNICAL_SKILL = re.compile(
    r'\b(?:communication|collaboration|teamwork|interpersonal|adaptability|'
    r'problem[ -]solving|leadership|work\s+ethic|motivated|passionate|'
    r'eager\s+to\s+learn|fast\s+learner|'
    r'expert|proficient|strong|experienced|familiar)\b', re.I
)


def _presentation_issues(content: ProposedContent) -> list[str]:
    """Check section boundaries and layout without judging whether skills are sourced."""

    issues = []
    summary = content.summary.strip()
    if not summary or _APPLICATION_LOGISTICS.search(summary) or _CITY_STATE.search(summary):
        issues.append('summary')

    categories = set()
    for group in content.skill_groups:
        category, separator, values = group.partition(':')
        category = category.strip()
        values = values.strip()
        items = [item.strip() for item in values.split(',')]
        if (not separator or not _SKILL_CATEGORY.fullmatch(category)
                or category.casefold() in categories or not values
                or len(group) > 140 or len(items) > 8 or any(not item for item in items)
                or (len(items) == 1 and len(values.split()) > 6)
                or re.search(r'[!?]|\.(?:\s|$)|[;\n]', values)
                or _APPLICATION_LOGISTICS.search(group) or _CITY_STATE.search(group)
                or _NONTECHNICAL_SKILL.search(group)):
            issues.append('skills')
            break
        categories.add(category.casefold())
    return issues


def _is_application_constraint(requirement: str) -> bool:
    """Keep hiring logistics out of the resume-relevance scoring checklist."""

    return bool(_APPLICATION_LOGISTICS.search(requirement))


def _experience_bullets(markdown: str) -> str:
    match = re.search(r'(?m)^## PROFESSIONAL EXPERIENCE[ \t]*\r?\n', markdown)
    if not match:
        return ''
    experience = re.split(r'(?m)^## ', markdown[match.end():], maxsplit=1)[0]
    return '\n'.join(line for line in experience.splitlines() if line.startswith('- '))


def _core_stack_gaps(technologies: list[CoreTechnology], markdown: str) -> list[str]:
    bullets = _experience_bullets(markdown)
    gaps = []
    for tech in technologies:
        if not tech.appears_in(bullets):
            detail = 'mentioned outside work examples only' if tech.appears_in(markdown) else 'not mentioned'
            gaps.append(f'{tech.name}: {detail}. Show a concrete work example.')
    return gaps


_PDF_TYPOGRAPHY = str.maketrans({'–': '-', '—': '-', '‑': '-', '’': "'", '‘': "'", '\u00ad': '',
                                'ﬀ': 'ff', 'ﬁ': 'fi', 'ﬂ': 'fl', 'ﬃ': 'ffi', 'ﬄ': 'ffl'})


def _anchor_text(value: str) -> str:
    return ' '.join(unicodedata.normalize('NFC', value).translate(_PDF_TYPOGRAPHY).split())


def _validate_anchors(source: str, anchors: ResumeAnchors) -> None:
    source_text = _anchor_text(source)
    def check(value: str, issue: ValidationIssue) -> None:
        if value and _anchor_text(value) not in source_text:
            raise WorkflowValidationError(issue)

    check(anchors.name, ValidationIssue.NAME)
    for value in anchors.contacts:
        check(value, ValidationIssue.CONTACT)
    for value in anchors.education:
        check(value, ValidationIssue.EDUCATION)
    for role in anchors.employment:
        check(role.workplace, ValidationIssue.WORKPLACE)
        check(role.period, ValidationIssue.PERIOD)
        check(role.location, ValidationIssue.LOCATION)
        check(role.title, ValidationIssue.TITLE)


def _role_source_texts(source: str, anchors: ResumeAnchors) -> list[str]:
    """Return conservative role spans; ambiguous headers have no usable references."""
    lines = source.splitlines()
    positions = []
    candidate_positions = []
    for role in anchors.employment:
        name = _anchor_text(role.workplace)
        period = _anchor_text(role.period)
        pattern = rf'(?<!\w){re.escape(name)}(?!\w)'
        matches = [index for index, line in enumerate(lines)
                   if name and not line.lstrip().startswith(('-', '*', '•'))
                   and re.search(pattern, _anchor_text(line), re.I)
                   and (not period or period.casefold() in
                        _anchor_text(' '.join(lines[index:index + 3])).casefold())]
        candidate_positions.extend(matches)
        positions.append(matches[0] if len(matches) == 1 else None)
    heading = re.compile(r'^\s*(?:#{1,6}\s*)?(?:education|academic(?: background)?|projects|'
                         r'personal projects|certifications|skills|technical skills|publications|'
                         r'volunteer(?: experience)?|awards|references)\s*:?\s*$', re.I)
    education = {' '.join(item.split()).casefold() for item in anchors.education if item.strip()}
    spans = []
    for start in positions:
        if start is None:
            spans.append('')
            continue
        stops = [pos for pos in candidate_positions if pos > start]
        stops.extend(i for i in range(start + 1, len(lines))
                     if heading.match(lines[i]) or ' '.join(lines[i].split()).casefold() in education)
        spans.append(' '.join(' '.join(lines[start:min(stops, default=len(lines))]).split()))
    return spans


def _validate_anchor_inventory(source: str, anchors: ResumeAnchors) -> None:
    """Fail closed when plainly identifiable source identity/history was omitted."""
    lines = source.splitlines()
    heading = re.compile(r'^\s*(?:#{1,6}\s*)?(?:professional experience|work experience|experience|'
                         r'employment history|work history|education|academic background|'
                         r'projects|certifications|technical skills|skills)\s*:?', re.I)
    month_year = r'(?:(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+)?(?:19|20)\d{2}'
    date_range = re.compile(
        rf'{month_year}\s*(?:[-–—]|\bto\b)\s*(?:{month_year}|present|current)', re.I
    )
    title_marker = re.compile(r'\b(?:engineer|developer|architect|analyst|manager|designer|'
                              r'consultant|specialist|scientist|director|intern|tester)\b', re.I)
    education_marker = re.compile(r'\b(?:university|college|bachelor|master|degree|ph\.?d\.?|'
                                  r'b\.?s\.?|b\.?a\.?|m\.?s\.?|m\.?a\.?)\b', re.I)
    source_headers: list[tuple[int, str, str, str]] = []
    education_lines = []
    section = ''
    for index, line in enumerate(lines):
        stripped = line.strip()
        matched_heading = heading.fullmatch(stripped)
        if matched_heading:
            section = matched_heading.group(0).lstrip('# ').rstrip(':').strip().casefold()
            continue
        if section in {'education', 'academic background'}:
            if stripped:
                education_lines.append(stripped.lstrip('-* ').strip())
            continue
        if section in {'projects', 'certifications', 'technical skills', 'skills'}:
            continue
        if not stripped or stripped.startswith(('-', '*', '•')) or len(stripped) > 180:
            continue
        if not matched_heading and education_marker.search(stripped) and not section:
            education_lines.append(stripped.lstrip('-* ').strip())
            continue
        parts = [part.strip() for part in stripped.lstrip('# ').split('|')]
        period = next((part for part in parts[1:] if date_range.fullmatch(part)), '')
        if period and parts[0]:
            inline_title = parts[1] if len(parts) > 2 and parts[1] != period else ''
            source_headers.append((index, parts[0], period, inline_title))
        elif (section in {'professional experience', 'work experience', 'experience',
                          'employment history', 'work history'}
              and date_range.fullmatch(stripped) and index >= 2):
            source_title = lines[index - 1].strip().strip('*')
            workplace = lines[index - 2].strip().lstrip('# ').strip()
            if title_marker.search(source_title) and workplace and '|' not in workplace:
                source_headers.append((index - 2, workplace, stripped, source_title))

    anchor_headers = Counter((' '.join(role.workplace.casefold().split()),
                              ' '.join(role.period.casefold().split())) for role in anchors.employment)
    expected_headers = Counter((' '.join(name.casefold().split()),
                                ' '.join(period.casefold().split())) for _, name, period, _ in source_headers)
    if expected_headers - anchor_headers:
        raise ValueError('Source employment inventory is incomplete; retry with the full resume.')

    for index, name, period, inline_title in source_headers:
        next_line = lines[index + 1].strip() if index + 1 < len(lines) else ''
        source_title = inline_title
        if not source_title and re.fullmatch(r'\*[^*\n]+\*', next_line):
            source_title = next_line.strip('*').split('|', 1)[0].strip()
        elif (not source_title and len(next_line) <= 80 and not next_line.startswith(('-', '•', '#'))
              and title_marker.search(next_line)
              and not next_line.endswith(('.', '!', '?'))):
            source_title = re.sub(r'^title\s*:\s*', '', next_line.split('|', 1)[0], flags=re.I).strip()
        if source_title:
            matching = [role for role in anchors.employment
                        if role.workplace.casefold() == name.casefold()
                        and role.period.casefold() == period.casefold()]
            if matching and all(role.title != source_title for role in matching):
                raise ValueError('Source job title inventory is incomplete; retry with the full resume.')

    header_end = min((index for index, _, _, _ in source_headers), default=len(lines))
    header_end = min((i for i, line in enumerate(lines[:header_end]) if heading.fullmatch(line.strip())),
                     default=header_end)
    contact_header = '\n'.join(lines[:header_end])
    contact_tokens = re.findall(r'[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}|https?://[^\s|]+|'
                                r'(?:linkedin|github)\.com/[^\s|]+|'
                                r'(?<!\d)(?:\+\d{1,3}[ .-]?)?\(?\d{3}\)?[ .-]?\d{3}[ .-]?\d{4}(?!\d)',
                                contact_header, re.I)
    contacts = ' '.join(anchors.contacts).casefold()
    if any(token.casefold().rstrip('.,;') not in contacts for token in contact_tokens):
        raise ValueError('Source contact inventory is incomplete; retry with the full resume.')
    for line in lines[:header_end]:
        if '|' not in line or not any(token in line for token in contact_tokens):
            continue
        for part in line.split('|'):
            value = re.sub(r'^\s*(?:email|phone|mobile|location|linkedin|github|website)\s*:\s*',
                           '', part.strip(), flags=re.I)
            if value and value.casefold() != anchors.name.casefold() and value.casefold() not in contacts:
                raise ValueError('Source contact inventory is incomplete; retry with the full resume.')
    education = ' '.join(' '.join(item.split()) for item in anchors.education).casefold()
    if any(' '.join(line.split()).casefold() not in education for line in education_lines):
        raise ValueError('Source education inventory is incomplete; retry with the full resume.')


def _placement(tech: CoreTechnology, markdown: str) -> str:
    bullets = _experience_bullets(markdown)
    if tech.appears_in(bullets):
        return 'work_bullet'
    return 'elsewhere' if tech.appears_in(markdown) else 'absent'


def _diagnostic_event(state: ResumeState, actions: list[WriterAction]) -> dict:
    """Return only run-local IDs and enum values; never include user/model text."""
    technologies = state['job_plan'].core_technologies
    anchors = state['anchors']
    def safe_actions(items: list[WriterAction]) -> list[dict]:
        selected = []
        for action in items:
            entry = {'operation': action.operation, 'disposition': action.disposition}
            if action.role_index is not None and action.reference_id:
                entry['role_id'] = f'role-{action.role_index}'
                entry['reference_id'] = action.reference_id
            entry['technology_ids'] = [f'tech-{index}' for index, tech in enumerate(technologies, 1)
                                       if tech.name in action.technologies]
            selected.append(entry)
        return selected
    return {
        'revision': state['revision_count'],
        'technologies': [
            {
                'id': f'tech-{index}',
                'requirement_ids': [f'req-{req_no}'
                                    for req_no, req in enumerate(state['job_plan'].requirements, 1)
                                    if tech.appears_in(req.requirement)],
                'reference_ids': [f'role-{role_no}-reference-{ref_no}'
                                  for role_no, role in enumerate(anchors.employment, 1)
                                  for ref_no, ref in enumerate(role.reference_bullets, 1)
                                  if tech.appears_in(ref.quote)],
                'previous_placement': _placement(tech, state['previous_resume']),
                'placement': _placement(tech, state['resume']),
            }
            for index, tech in enumerate(technologies, 1)
        ],
        'applied_actions': safe_actions([action for action in state.get('actions', [])
                                         if action.disposition == 'rewrite']),
        'next_actions': safe_actions(actions),
    }


def _writer_actions(review: JDReview, gaps: list[str], previous: list[WriterAction],
                    plan: JobPlan) -> list[WriterAction]:
    prior = {(a.operation, a.target): a.weight for a in previous}
    actions = []
    missing = [tech for tech in plan.core_technologies
               if any(gap.startswith(f'{tech.name}:') for gap in gaps)]
    for tech in missing:
        actions.append(WriterAction(operation='address_core_stack',
                                    target=f'Show a concrete work example for {tech.name}.',
                                    weight=8, technologies=[tech.name]))
    for op, targets, base in (
        ('remove_passage', review.off_target_passages, 4),
        ('address_requirement', [r.requirement for r in review.requirements
                                 if r.priority == 'required' and r.coverage != 'covered'], 4),
        ('revise_text', review.revision_instructions, 2),
    ):
        for target in dict.fromkeys(targets):
            if target.strip():
                weight = prior[(op, target)] * 2 if (op, target) in prior else base
                actions.append(WriterAction(operation=op, target=target, weight=weight))
    return sorted(actions, key=lambda a: -a.weight)[:3]


def build_jd_resume_graph(model):
    extractor = model.with_structured_output(ResumeAnchors, method='json_schema', strict=True)
    writer = model.with_structured_output(ProposedContent, method='json_schema', strict=True)
    reviewer = model.with_structured_output(JDReview, method='json_schema', strict=True)

    analyzer = model.with_structured_output(JobPlan, method='json_schema', strict=True)
    critic = model.with_structured_output(StoryCritique, method='json_schema', strict=True)

    async def prepare(state: ResumeState):
        source, job = _split_request(_human_conversation_text(state['messages']))
        plan = await analyzer.ainvoke([
            SystemMessage(content='Analyze only the job description. Identify the target role and seniority '
                          'in target_role using the job posting title when given. Preserve the title and '
                          'level, and distinguish individual contributor from people management roles; '
                          'do not assume a lead is a manager. If no title is stated, infer a concise role '
                          'from the duties without inventing seniority or management responsibilities. '
                          'List distinct atomic resume-relevant hiring requirements including mandatory tools, experience '
                          'duration, core responsibilities and preferred skills. Preserve the exact names '
                          'and distinguish required from preferred. In core_technologies identify each explicitly '
                          'required role-defining language or framework separately (e.g. C# and .NET, not C#/.NET). '
                          'Use only genuine spelling aliases, never alternative tools or optional technologies. '
                          'Return an empty list if there is no defining technology. Exclude benefits and recruiter boilerplate. '
                          'Location, onsite/remote/hybrid work mode, relocation, commute, visa and work '
                          'authorization are application conditions, not resume qualifications: do not put '
                          'them in requirements or the role story. '
                          'Describe the role story: what the employer needs delivered, the few requirements '
                          'that define success, and one observable test an experience example should meet. '
                          'Describe hiring needs, not an invented candidate history.'),
            HumanMessage(content=job),
        ])
        plan.requirements = [item for item in plan.requirements
                             if not _is_application_constraint(item.requirement)]
        plan.story.defining_requirements = [item for item in plan.story.defining_requirements
                                             if not _is_application_constraint(item)]
        if not plan.requirements:
            raise WorkflowValidationError(ValidationIssue.REQUIREMENTS)
        anchors = await extractor.ainvoke([
            SystemMessage(content='Extract only the candidate name, all contact details, every workplace, '
                          'its historical job title, location and exact employment dates/duration, and all education details. '
                          'Copy each field as one contiguous excerpt from the resume. Preserve case, '
                          'date formats, separators and contact spelling. Keep separate education or '
                          'contact excerpts as separate list items rather than joining or rephrasing '
                          'them. List employment newest first. Use an empty '
                          'string/list for unavailable information. For optional role references, select only '
                          'source excerpts that directly demonstrate a listed hiring requirement. Copy the '
                          'shortest meaningful verbatim quote and its exact checklist label. Do not include '
                          'unrelated tools or projects just because they appear frequently. Return [] if none.'),
            HumanMessage(content=f'HIRING CHECKLIST:\n{plan.model_dump_json()}'),
            HumanMessage(content=source),
        ])
        _validate_anchors(source, anchors)
        _validate_anchor_inventory(source, anchors)
        labels = {item.requirement.strip().casefold() for item in plan.requirements}
        # A quote elsewhere in the document is not evidence that this employer owns it.
        for role, role_text in zip(anchors.employment, _role_source_texts(source, anchors), strict=True):
            role.reference_bullets = [ref for ref in role.reference_bullets
                                      if ref.requirement.strip().casefold() in labels and ref.quote.strip()
                                      and ' '.join(ref.quote.split()) in role_text]
        return {'anchors': anchors, 'job_plan': plan, 'job_description': job,
                'revision_count': 0, 'review': {}, 'resume': '', 'actions': [], 'previous_resume': '',
                'diagnostic_events': []}

    async def critique_story(state: ResumeState):
        result = await critic.ainvoke([
            SystemMessage(content='Independently critique the proposed role story against the JD before writing. '
                          'Return a corrected writing brief: rank role-defining needs first (P0), then core '
                          'duties (P1), then preferences (P2). Put only P0 needs in defining_requirements. '
                          'Keep the acceptance test concrete: what work, in what context, with what outcome? '
                          'Do not promote location, work mode, relocation, visa or authorization conditions '
                          'into engineering requirements or the acceptance test. '
                          'Flag up to three pitfalls such as substituting adjacent tools, inflating seniority, '
                          'or listing skills without delivery. Do not write resume text or infer candidate facts.'),
            HumanMessage(content=f"TARGET ROLE (from the job description): {state['job_plan'].target_role}\n"
                         f"JOB DESCRIPTION:\n{state['job_description']}\nPROPOSED PLAN:\n{state['job_plan'].model_dump_json()}"),
        ])
        return {'critique': result}

    async def generate(state: ResumeState):
        anchors = state['anchors']
        job = state['job_description']
        role_count = len(anchors.employment)
        references = [[ref.model_dump() for ref in role.reference_bullets] for role in anchors.employment]
        role_context = [{'workplace': role.workplace, 'period': role.period, 'location': role.location,
                         'historical_title': role.title}
                        for role in anchors.employment]
        messages = [
            SystemMessage(content='Write a proposed resume for the supplied job description, not an '
                          'assessment of candidate experience. Generate a concise professional summary, '
                          'grouped skills, and a proposed title with up to 10 distinct, single-line STAR '
                          'bullets for each role, newest first. Lead with the most important JD requirements. '
                          'The Professional Summary must be a technical value proposition: engineering '
                          'scope, relevant systems and technologies, delivery ownership and outcomes. '
                          'Do not put city/state, location preferences, onsite/remote/hybrid work mode, '
                          'relocation, commute, visa or work authorization, or availability in the summary. '
                          'Technical Skills must be concise, professional technology lists: use distinct '
                          'labels such as Languages, Backend & APIs, Databases, Cloud & DevOps, and Tools '
                          'only when relevant, with each group formatted "Category: technology, technology". '
                          'Use no more than eight concrete items per group; split dense groups by technical '
                          'category. Do not put sentences, self-ratings, soft skills, location, work mode, '
                          'relocation or eligibility details in Technical Skills. These rules apply to every '
                          'draft and rewrite; keep historical employment locations in their role headers. '
                          'Address the core technologies in concrete delivery examples, not just '
                          'in Skills. A different language used for a similar API is not equivalent. '
                          'The reference lists correspond to roles in order. Use relevant detail from each '
                          'as optional context, not a checklist or limit. You may add technologies, '
                          'skills and accomplishments to best match the job description. '
                          'Match each role block to the corresponding ordered employment context. '
                          'Historical job titles are source anchors; propose a title only where the source '
                          'has none. The target job is the role being applied for, not a historical job title. '
                          'Calibrate technical scope and behavioral examples to the target level and each '
                          'historical role, showing believable progression rather than assigning the same '
                          'seniority to every role. For early roles emphasize implementation, testing and '
                          'collaborative delivery; for mid-level roles show independent feature or service '
                          'ownership; for senior and staff roles show design decisions, trade-offs, delivery, '
                          'production operations and technical influence; for principal or architect roles '
                          'show multi-system direction, standards, migrations and cross-team impact when '
                          'appropriate. Do not turn individual-contributor leadership into people management. '
                          'Across the most relevant role blocks, build at least one coherent end-to-end '
                          'production example: the user or business need, architecture and key technical '
                          'choice, personally owned delivery and operational follow-through, then concrete '
                          'scale or a measurable result. Replace generic responsibility statements with '
                          'specific engineering decisions, actions and outcomes. Demonstrate each relevant '
                          'JD-required layer in work examples rather than relying on a Skills mention; '
                          'include a shipped user-facing interface only when the role and history call for '
                          'one, not as a universal full-stack requirement. Show behavioral strengths such '
                          'as collaboration, mentoring, design alignment, incident response and cross-team '
                          'technical leadership through observable experience actions appropriate to the '
                          'role level, not soft-skill labels in Technical Skills. '
                          f'Aim for {CLASSIC_ATS.max_pages} US Letter pages. Distribute '
                          'distinct accomplishments across the entire work history rather than expanding '
                          'only the newest job. For a few roles, aim for 8–10 bullets on recent or highly '
                          'relevant roles and 5–8 on earlier roles. With many roles, shorten each block '
                          'to stay near the page target. Use fewer bullets rather than repeating work. '
                          'Make each bullet describe the situation/task, action and concrete result '
                          'in one readable sentence. Plain text only. '
                          'Do not generate contact details, employers, dates or education.'),
            HumanMessage(content=f'Number of role blocks required: {role_count}\n'
                         f'TARGET ROLE (from the job description): {state["job_plan"].target_role}\n'
                         f'ORDERED EMPLOYMENT CONTEXT: {json.dumps(role_context, ensure_ascii=False)}\n'
                         f'OPTIONAL ROLE REFERENCES: {json.dumps(references, ensure_ascii=False)}\n'
                         f'JD CHECKLIST:\n{state["job_plan"].model_dump_json(exclude={"story"})}\n'
                         f'USE THIS CRITIQUED STORY AND ACCEPTANCE TEST:\n{state["critique"].model_dump_json()}\n'
                         f'JOB DESCRIPTION:\n{job}'),
        ]
        if state['review']:
            actions = [action.model_dump() for action in state['actions'] if action.disposition == 'rewrite']
            messages.append(HumanMessage(content=f"As the Writer, apply these actions in priority order. "
                f"Keep unrelated content unchanged. You may add relevant experience and technologies. "
                f"Preserve level-appropriate progression and turn broad review feedback into concrete "
                f"technical decisions, delivery, operations, outcomes and observable collaboration or "
                f"leadership in the relevant experience bullets; do not force an interface or leadership "
                f"claim into a role where it does not fit.\n"
                f"PREVIOUS RESUME:\n{state['resume']}\nWRITER ACTIONS:\n{json.dumps(actions)}"))
        for attempt in range(2):
            content = await writer.ainvoke(messages)
            invalid = [i for i, role in enumerate(content.roles, 1)
                       if len(role.bullets) > 10
                       or any(not b.strip() or len(b.strip().splitlines()) != 1 for b in role.bullets)
                       or len({' '.join(b.casefold().split()) for b in role.bullets}) != len(role.bullets)]
            presentation_issues = _presentation_issues(content)
            if len(content.roles) == role_count and not invalid and not presentation_issues:
                break
            problem = (f'Expected {role_count} roles, received {len(content.roles)}. '
                       f'Each role allows up to 10 distinct nonempty single-line bullets. Invalid roles: {invalid}. '
                       'The summary must contain technical value only, without job-search logistics. '
                       'Each skills group must be a short, unique technical category followed by a '
                       'comma-separated list of concrete technologies; no prose, soft skills, or logistics. '
                       f'Sections to correct: {presentation_issues}.')
            if attempt:
                issue = ValidationIssue.PRESENTATION if presentation_issues else ValidationIssue.ROLE_FORMAT
                raise WorkflowValidationError(issue)
            messages.append(HumanMessage(content=f'Regenerate the complete resume. {problem}'))
        lines = [f'# {anchors.name}', ' | '.join(anchors.contacts),
                 '## PROFESSIONAL SUMMARY', content.summary, '## TECHNICAL SKILLS',
                 *(f'- {group}' for group in content.skill_groups)]
        if role_count:
            lines.append('## PROFESSIONAL EXPERIENCE')
        for employer, role in zip(anchors.employment, content.roles, strict=True):
            lines.extend(['### ' + ' | '.join(filter(None, [employer.workplace, employer.period])),
                          '*' + ' | '.join(filter(None, [employer.title or role.title, employer.location])) + '*',
                          *(f'- {bullet}' for bullet in role.bullets)])
        if anchors.education:
            lines.extend(['## EDUCATION', *anchors.education])
        return {'previous_resume': state['resume'], 'resume': '\n'.join(lines),
                'revision_count': state['revision_count'] + int(bool(state['review']))}

    async def review_resume(state: ResumeState):
        markdown = state['resume']
        review = await reviewer.ainvoke([
            SystemMessage(content='You are Tech God, an independent technical resume reviewer. Compare '
                          'the final resume against the planned resume-relevant requirements, using the '
                          'full job description only as context. Assess each planned requirement once, '
                          'including seniority, experience duration, mandatory technologies, core duties '
                          'and preferred qualifications. Ignore recruiter, benefits and EEO boilerplate. '
                          'Do not score location, work mode, relocation, visa or authorization conditions '
                          'or request that the writer add them to the resume. '
                          'For each, judge coverage and explain it using the actual resume section or omission. '
                          'A related tool is not an exact match; a skills mention alone does not demonstrate '
                          'delivery. Do not infer years in a technology from total employment duration. '
                          'Score overall technical quality and role alignment from 0–100. Pass only at 85+ '
                          'with no material issues. In off_target_passages quote exact passages from the '
                          'summary, skills or accomplishments that distract from this role and should be '
                          'removed or refocused. Application logistics such as location preferences, '
                          'work mode, relocation, visa and authorization do not belong in the summary or '
                          'Technical Skills even when the JD mentions them. Technical Skills should be '
                          'short categorized technology lists, not narrative, self-ratings or soft skills. '
                          'Never flag immutable identity fields or historical role locations. Return [] if none. '
                          'Give at most three short, actionable edits. For each checklist reason use one '
                          'brief phrase, not a narrative. This is a review '
                          'of the document, not proof of actual qualifications or an ATS prediction.'),
            HumanMessage(content=f"TARGET ROLE (from the job description): {state['job_plan'].target_role}\n"
                         f"JOB DESCRIPTION:\n{state['job_description']}\n\nScore each planned requirement "
                         f"once using its exact label and priority:\n{state['job_plan'].model_dump_json(exclude={'story'})}"
                         f"\nJudge role fit against this same critiqued brief. Return revise if the central "
                         f"acceptance test is not met, even with high checklist coverage:\n{state['critique'].model_dump_json()}"
                         f"\n\nFINAL RESUME:\n{markdown}"),
        ])
        # Keep the original scoring denominator even if the reviewer skips or duplicates an item.
        assessed = {item.requirement.casefold().strip(): item for item in review.requirements}
        checks = []
        for item in state['job_plan'].requirements:
            check = assessed.get(item.requirement.casefold().strip())
            checks.append(RequirementCheck(**item.model_dump(), coverage=check.coverage if check else 'missing',
                                           reason=check.reason if check else 'Not assessed by the reviewer.'))
        review.requirements = checks
        review.revision_instructions = list(dict.fromkeys(review.revision_instructions))[:3]
        previous_flags = state['review'].get('off_target_passages', [])
        review.off_target_passages = list(dict.fromkeys(
            p for p in [*previous_flags, *review.off_target_passages] if p.strip() and p in markdown
        ))
        core_gaps = _core_stack_gaps(state['job_plan'].core_technologies, markdown)
        if core_gaps or review.off_target_passages or review.score < 85 or any(item.priority == 'required' and item.coverage == 'missing'
                                    for item in review.requirements):
            review.verdict = 'revise'
        actions = _writer_actions(review, core_gaps, state['actions'], state['job_plan'])
        result = {'review': review.model_dump(mode='json'), 'core_stack_gaps': core_gaps,
                  'actions': actions}
        if state.get('diagnostics_enabled', False):
            result['diagnostic_events'] = [*state.get('diagnostic_events', []),
                                           _diagnostic_event(state, actions)]
        return result

    def stop_reason_for(state: ResumeState) -> str | None:
        if state['review']['verdict'] == 'pass':
            return 'passed'
        if state['review']['score'] > 92:
            return 'score_threshold_reached'
        if state['revision_count'] >= 4:
            return 'revision_limit'
        if not any(action.disposition == 'rewrite' for action in state['actions']):
            return 'review_stalled'
        return None

    def after_review(state: ResumeState) -> Literal['generate_jd_resume', 'finalize']:
        return 'finalize' if stop_reason_for(state) else 'generate_jd_resume'

    def finalize(state: ResumeState):
        review = JDReview.model_validate(state['review'])
        stop_reason = stop_reason_for(state)
        status = {'passed': 'jd_resume_for_confirmation', 'revision_limit': 'revision_limit_reached'}.get(stop_reason, stop_reason)
        result = JDResumeResult(target_role=state['job_plan'].target_role,
                                resume_markdown=state['resume'], review=review, core_stack_gaps=state['core_stack_gaps'],
                                job_match_percent=review.match_percent(), revision_count=state['revision_count'],
                                previous_resume=state['previous_resume'] or None,
                                diagnostics={'events': state.get('diagnostic_events', []), 'stop_reason': stop_reason}
                                if state.get('diagnostics_enabled', False) else None,
                                status=status)
        return {'messages': [AIMessage(content=result.model_dump_json())]}

    graph = StateGraph(ResumeState)
    graph.add_node('analyze_job', prepare)
    graph.add_node('generate_jd_resume', generate)
    graph.add_node('finalize', finalize)
    graph.add_edge(START, 'analyze_job')
    graph.add_node('critique_job_story', critique_story)
    graph.add_edge('analyze_job', 'critique_job_story')
    graph.add_edge('critique_job_story', 'generate_jd_resume')
    graph.add_node('tech_god_review', review_resume)
    graph.add_edge('generate_jd_resume', 'tech_god_review')
    graph.add_conditional_edges('tech_god_review', after_review)
    graph.add_edge('finalize', END)
    return graph.compile()
