"""DOCX native-text units with heading boundaries and stable source locations."""
from functools import lru_cache
import json
from pathlib import Path
import re

VERSION = 'docx-structure-v1'


def styled_heading_level(paragraph):
    match = re.fullmatch(r'(?:Heading\s*|标题\s*)([1-9])', paragraph.style.name, re.I)
    if match:
        return int(match[1])


def outline_level(paragraph):
    levels = paragraph._p.xpath('./w:pPr/w:outlineLvl/@w:val')
    if levels and levels[0].isdigit() and int(levels[0]) < 9:
        return int(levels[0])
    return None


def native_paragraph(paragraph):
    from docx.oxml.ns import qn
    text = paragraph.text.strip()
    boxes = []
    for box in paragraph._p.xpath('.//w:txbxContent'):
        # DrawingML Choice and VML Fallback can contain the same visible text.
        value = '\n'.join(''.join(node.text or '' for node in p.iter(qn('w:t'))).strip() for p in box.findall(qn('w:p'))).strip()
        if value and value not in boxes and value not in text:
            boxes.append(value)
    if boxes:
        text += ('\n' if text else '') + '\n'.join('文本框文字：' + value for value in boxes)
    return text, len(boxes)


def read_docx(path):
    from docx import Document
    from docx.text.paragraph import Paragraph
    document = Document(path)
    parts, units, stack, styled_stack = [], [], [], []
    paragraphs = tables = textboxes = 0
    for block in document.iter_inner_content():
        if isinstance(block, Paragraph):
            paragraphs += 1
            location = f'段落 {paragraphs}'
            text, count = native_paragraph(block)
            textboxes += count
            level = styled_heading_level(block) if text else None
            if level is not None:
                # Discard custom-outline children when a new explicit heading starts.
                styled_stack = [heading for heading in styled_stack if heading['level'] < level]
                styled_stack.append({'level': level, 'title': block.text.strip(), 'location': location})
                stack = list(styled_stack)
            else:
                raw = outline_level(block) if text else None
                # Custom numbering is local to the styled section, not a replacement for its ancestors.
                level = (styled_stack[-1]['level'] if styled_stack else 0) + raw + 1 if raw is not None else None
            if level is not None and not styled_heading_level(block):
                stack = [heading for heading in stack if heading['level'] < level]
                stack.append({'level': level, 'title': block.text.strip(), 'location': location})
        else:
            tables += 1
            location = f'表格 {tables}'
            text = '\n'.join(' | '.join(cell.text for cell in row.cells) for row in block.rows).strip()
            level = None
        units.append({'location': location, 'order': len(units), 'heading_level': level,
                      'heading_path': ' / '.join(heading['title'] for heading in stack),
                      'section': stack[-1]['location'] if stack else None})
        if text:
            parts.append({'text': text, 'location': location, 'kind': 'native'})
    report = {'version': 'docx-text-v3', 'structure': {'version': VERSION, 'units': units},
              'paragraph_count': paragraphs, 'table_count': tables, 'textbox_count': textboxes, 'notes': []}
    warnings = []
    if document.inline_shapes:
        warnings.append('DOCX 内嵌图片尚未索引')
    if textboxes:
        report['notes'].append('已提取原生文本框文字；文本框按所在段落关联，流程图箭头和分支关系未重建。')
    return parts, report, warnings


@lru_cache(maxsize=32)
def _legacy_structure(path, modified, size):
    # Existing paragraph IDs remain valid, so old imports also gain context before reparse.
    return read_docx(Path(path))[1]['structure']


def structure_for(row):
    try:
        report = json.loads(row.get('parse_report') or '{}')
        structure = report.get('structure', {})
        if structure.get('version') == VERSION:
            return structure
        path = Path(row['path'])
        if path.suffix.lower() != '.docx':
            return None
        stat = path.stat()
        return _legacy_structure(str(path), stat.st_mtime_ns, stat.st_size)
    except Exception:
        # Failure of optional structural metadata must not hide already-indexed text.
        return None
