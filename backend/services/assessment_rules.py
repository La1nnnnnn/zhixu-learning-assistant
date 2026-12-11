"""Versioned scoring rules; completed historical results keep their original policy."""
OPTIONAL_POLICY='optional-short-v2'

def optional_short(question,assessment):
    return assessment.get('grading_policy')==OPTIONAL_POLICY and question['question_type']=='short'
