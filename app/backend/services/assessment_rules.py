"""Versioned scoring rules; completed historical results keep their original policy."""
DEFAULT_QUESTION_COUNT=5
OPTIONAL_POLICY='optional-short-v2'

def optional_short(question,assessment):
    return assessment.get('grading_policy')==OPTIONAL_POLICY and question['question_type']=='short'
