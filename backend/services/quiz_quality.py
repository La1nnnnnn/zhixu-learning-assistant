"""Prepare only newly generated choices; persisted questions are never reordered."""
import copy
import random
import re
import unicodedata

LETTERS = 'ABCD'
# A known compound question mixed file nesting with a second necessity claim.
# This is a narrow safeguard, not a general natural-language truth checker.
_FILE_NESTING = re.compile(
    r'[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*\.(?:md|txt|json|ya?ml|toml|ini|csv|py|js)'
    r'[`\'"）)]?\s*(?:文件\s*)?(?:内部|里面|中|内)\s*(?:的\s*)?'
    r'(?:[A-Za-z0-9_-]+\s*)?(?:子目录|目录)', re.I
)
_NECESSITY = re.compile(r'必须|必需|可选|无需|无须|不必|不需要')


def validate_boolean_focus(content):
    text = unicodedata.normalize('NFKC', content)
    if _FILE_NESTING.search(text) and _NECESSITY.search(text):
        raise ValueError('判断题同时考查文件/目录层级与必需/可选条件，请只保留一个判断点后重试')


# Match answer references in an option context, not letters in B端/C端/C语言.
_LABEL = r'[ABCDＡＢＣＤ]'
_PREFIX_REFERENCE = re.compile(
    r'(?:选项|选(?:择)?(?:了)?|排除|(?:正确)?答案(?:为|是)?[：:]?)\s*('
    + _LABEL + r')(?=\s*(?:选项|项|[，,。.;；：:、/或和与及]|$))'
)
_SUFFIX_REFERENCE = re.compile(
    r'(?<![A-Za-z0-9_])(' + _LABEL + r')(?=\s*(?:选项|项|(?:是|为)?(?:正确|错误)(?:选项|答案|[，,。.;；\s]|$)))'
)
_LIST_REFERENCE = re.compile(
    r'(?<![A-Za-z0-9_])' + _LABEL + r'(?:\s*[/、,，或和与及]\s*' + _LABEL + r')+'
    r'(?![A-Za-z0-9_])(?=\s*(?:[都均皆]|[两二三四234](?:个)?项|选项|项|正确|错误|[，,。.;；：:]|$))'
)
_TECH_TERMS = re.compile(
    r'(?<![A-Za-z0-9_])(?i:A\s*/\s*B\s*(?:测试|试验|实验|testing(?![A-Za-z])|tests?(?![A-Za-z])))'
    r'|(?<![A-Za-z0-9_])(?:C\+\+|C#|A\*)'
)
_BARE_LABEL = re.compile(r'(?<![\w])' + _LABEL + r'(?![\w])')
_ONLY_ANSWER = re.compile(
    r'^\s*(?:选(?:择)?|选项|(?:正确)?答案(?:为|是)?[：:]?)?\s*([ABCDＡＢＣＤ])'
    r'(?:选项|项)?[。.!！]?\s*$'
)
_POSITION_DEPENDENT = re.compile(
    r'(?:以上|上述|前述)(?:的)?(?:各|所有)?(?:选项)?(?:都|均|皆|全)'
    r'|(?:所有|全部|其余|其他)(?:的)?(?:各)?选项'
    r'|(?:前|后)[一二两三四1234](?:个)?项'
)


def _reference_positions(text):
    protected = {i for match in _TECH_TERMS.finditer(text) for i in range(*match.span())}
    positions = set()
    for pattern in [_PREFIX_REFERENCE, _SUFFIX_REFERENCE]:
        positions.update(match.start(1) for match in pattern.finditer(text))
    for match in _LIST_REFERENCE.finditer(text):
        positions.update(i for i in range(*match.span()) if text[i] in 'ABCDＡＢＣＤ')
    return positions - protected


def _ambiguous_positions(text):
    protected = {i for match in _TECH_TERMS.finditer(text) for i in range(*match.span())}
    return {match.start() for match in _BARE_LABEL.finditer(text)} - protected - _reference_positions(text)


def _has_label(text):
    return bool(_reference_positions(text) or _ambiguous_positions(text))


def _remap_rubric(text, mapping, options, correct):
    only = _ONLY_ANSWER.fullmatch(text)
    if only:
        letter = unicodedata.normalize('NFKC', only[1])
        if letter != correct:
            raise ValueError('单选题评分要点与参考答案不一致，请重新出题')
        return '正确内容：' + options[correct]

    if _ambiguous_positions(text):
        raise ValueError('单选题评分要点含不明确的字母引用，请改用实际概念后重新出题')
    positions = _reference_positions(text)
    return ''.join(mapping[unicodedata.normalize('NFKC', character)] if i in positions else character
                   for i, character in enumerate(text))


def reorder_single_choices(questions, rng=None):
    """Balance answer positions and shuffle distractors before a new exam is saved.

    Explicit option-letter references in a stem/option and relative-position
    options cannot safely move. Reject them rather than silently change meaning.
    Rubric references move together; technical words such as API/RAG/A/B测试 stay.
    """
    rng = rng or random.SystemRandom()
    prepared = copy.deepcopy(questions)
    singles = [q for q in prepared if q['question_type'] == 'single']
    positions = list(LETTERS) * (len(singles) // len(LETTERS))
    positions += rng.sample(list(LETTERS), len(singles) % len(LETTERS))
    rng.shuffle(positions)
    for question, target in zip(singles, positions):
        options, correct = question['options'], question['reference_answer']
        if _has_label(question['content']) or any(_has_label(text) for text in options.values()):
            raise ValueError('单选题题干或选项依赖字母位置，请改用独立内容后重新出题')
        if any(_POSITION_DEPENDENT.search(text) for text in options.values()):
            raise ValueError('单选题含“以上皆是”等位置依赖选项，请重新出题')
        distractors = [letter for letter in LETTERS if letter != correct]
        rng.shuffle(distractors)
        new_to_old = {target: correct, **dict(zip((x for x in LETTERS if x != target), distractors))}
        old_to_new = {old: new for new, old in new_to_old.items()}
        question['rubric'] = [_remap_rubric(text, old_to_new, options, correct) for text in question['rubric']]
        question['options'] = {letter: options[new_to_old[letter]] for letter in LETTERS}
        question['reference_answer'] = target
    return prepared
