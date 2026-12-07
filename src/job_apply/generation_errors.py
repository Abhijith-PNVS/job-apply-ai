"""Safe-to-display validation categories; never include model output or user input."""

from enum import Enum


class ValidationIssue(Enum):
    REQUIREMENTS = 'No hiring requirements were identified. Check that the job description contains the role and qualifications.'
    NAME = 'The extracted candidate name did not match the uploaded text.'
    CONTACT = 'An extracted contact detail did not match the uploaded text.'
    EDUCATION = 'An extracted education entry did not match the uploaded text.'
    WORKPLACE = 'An extracted workplace name did not match the uploaded text.'
    TITLE = 'An extracted historical job title did not match the uploaded text.'
    PERIOD = 'An extracted employment period did not match the uploaded text.'
    LOCATION = 'An extracted employment location did not match the uploaded text.'
    ROLE_FORMAT = 'The writer could not format the expected employment blocks and bullets after its format retry.'
    PRESENTATION = 'The writer could not produce a technical summary and professional skills layout after its format retry.'
    REVIEW = 'The technical review did not return a scorable requirement list.'


class WorkflowValidationError(ValueError):
    def __init__(self, issue: ValidationIssue):
        self.issue = issue
        super().__init__(issue.value)
