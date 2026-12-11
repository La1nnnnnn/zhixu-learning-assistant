"""Structural context and bounded multi-question dense retrieval; no lexical index."""
import re
import time

from backend.services.dialogue_policy import merge_fragments
from document_structure import structure_for
from source_structure import source_scopes
from storage import allrows


def query_parts(question):
    text = question.strip()
    text = re.sub(r'^(?:你好[，,！!\s]*|(?:我想|我想要|想)?(?:请问|问一下|咨询一下)|我想问一下|麻烦(?:你)?|请(?:你)?(?:帮我)?(?:查一下|查询一下|找一下|看一下))\s*', '', text)
    pieces = [piece.strip(' ，,。；;\n') for piece in re.split(r'[？?；;]+', text) if piece.strip(' ，,。；;\n')]
    if len(pieces) < 2 or any(re.match(r'^(它|这个|上述|那|和|与|为什么|继续|举个)', piece) for piece in pieces[1:]):
        return [text or question.strip()]
    pieces=list(dict.fromkeys(pieces))
    return pieces if len(pieces)<=3 else pieces[:2]+['？'.join(pieces[2:])]


def excerpt(text, anchor, limit):
    if len(text) <= limit:
        return text, False
    position = text.find(anchor.strip())
    start = max(0, position - limit // 4) if position >= 0 else 0
    end = min(len(text), start + limit)
    return ('（前文省略）\n' if start else '') + text[start:end] + ('\n（后文省略）' if end < len(text) else ''), True


class ContextBuilder:
    def __init__(self, documents):
        self.documents = documents
        self.cache = {}

    def document(self, document_id):
        if document_id not in self.cache:
            row = self.documents[document_id]
            structure = structure_for(row) if row['name'].lower().endswith('.docx') else None
            chunks = allrows('SELECT id,text,location,kind FROM chunks WHERE document_id=?', (document_id,))
            chunks.sort(key=lambda chunk: int(chunk['id'].rsplit('-', 1)[1]) if chunk['id'].rsplit('-', 1)[-1].isdigit() else 0)
            texts = {}
            for chunk in chunks:
                texts.setdefault(chunk['location'], []).append(chunk['text'])
            texts = {location: merge_fragments(values) for location, values in texts.items()}
            if not structure and row['name'].lower().endswith(('.md', '.pptx')):
                structure = {'format': 'source-scopes-v1', 'scopes': source_scopes(row, texts)}
            self.cache[document_id] = structure, texts
        return self.cache[document_id]

    def section(self, document_id, location):
        structure, texts = self.document(document_id)
        if location not in texts:
            raise ValueError('该原文位置不存在或资料已经重新解析，请重新检索')
        if structure and structure.get('format') == 'source-scopes-v1':
            scope = structure['scopes'].get(location)
            if scope:
                members = [value for value in scope['locations'] if value in texts]
                body = '\n\n'.join('【' + value + '】\n' + texts[value] for value in members)
                return {'text': body, 'location': members[0] if len(members) == 1 else members[0] + '—' + members[-1],
                        'heading_path': scope['heading_path'], 'key': scope['key'], 'section_available': True}
            structure = None
        if not structure:
            return {'text': texts[location], 'location': location, 'heading_path': '', 'key': location, 'section_available': True}
        units = structure['units']
        position = next((i for i, unit in enumerate(units) if unit['location'] == location), None)
        if position is None:
            return {'text': texts[location], 'location': location, 'heading_path': '', 'key': location, 'section_available': True}
        current = units[position]
        anchor = next((i for i, unit in enumerate(units) if unit['location'] == current.get('section')), None)
        if anchor is not None:
            level = units[anchor]['heading_level']
            end = next((i for i in range(anchor + 1, len(units)) if units[i]['heading_level'] and units[i]['heading_level'] <= level), len(units))
            selected = units[anchor:end]
        else:
            # Unstyled documents still get nearby paragraphs, never another document.
            selected = units[max(0, position - 1): min(len(units), position + 3)]
        content = [(unit['location'], texts[unit['location']]) for unit in selected if unit['location'] in texts]
        if not content:
            content=[(location,texts[location])]
        heading = current.get('heading_path', '')
        body = '\n\n'.join('【' + source + '】\n' + value for source, value in content)
        if heading:
            body = '章节：' + heading + '\n\n' + body
        label = content[0][0] if len(content) == 1 else content[0][0] + '—' + content[-1][0]
        return {'text': body, 'location': label, 'heading_path': heading,
                'key': selected[0]['location'], 'section_available': True}

    def candidate(self, row):
        result = dict(row)
        document_id, location = row['metadata']['document_id'], row['metadata']['location']
        if not self.documents[document_id]['name'].lower().endswith(('.docx', '.md', '.pptx')):
            result['_key'] = (document_id, location)
            return result
        section = self.section(document_id, location)
        result['_section'] = section
        result['_hit_text'] = row['text']
        body, clipped = excerpt(section['text'], row['text'], 1500)
        if clipped and section['heading_path'] and section['heading_path'] not in body:
            body = '章节：' + section['heading_path'] + '\n' + body
        result['text'] = body
        result['_key'] = (document_id, section['key'], row['id'] if len(section['text']) > 10000 and self.documents[document_id]['name'].lower().endswith('.docx') else '')
        return result

    def source(self, row):
        import json
        document_id, location = row['metadata']['document_id'], row['metadata']['location']
        section = row.get('_section') or self.section(document_id, location)
        text, truncated = excerpt(section['text'], row.get('_hit_text', row['text']), 10000)
        source = {'chunk_id': row['id'], 'document_id': document_id,
                  'filename': self.documents[document_id]['name'], 'location': location,
                  'kind': row['metadata']['kind'], 'text': text, 'truncated': truncated,
                  'similarity': round(1 - row['distance'], 4)}
        if section['section_available']:
            source.update(context_location=section['location'], section_title=section['heading_path'], section_available=True)
        try:
            notes=json.loads(self.documents[document_id].get('parse_report') or '{}').get('notes',[])
            if notes:source['parse_notes']=notes
        except (TypeError,ValueError):pass
        if 'rerank_score' in row:
            source['rerank_score'] = row['rerank_score']
        return source


def retrieve_dense(collection, encoder, reranker, question, documents, where, use_rerank=None):
    parts = query_parts(question)
    builder = ContextBuilder(documents)
    vectors = encoder.encode(parts, query=True)
    found = collection.query(query_embeddings=vectors, n_results=min(40, collection.count()), where=where,
                             include=['documents', 'metadatas', 'distances'])
    ordered_lists, diagnostics = [], []
    per_question = max(1, 30 // len(parts))
    deadline = time.monotonic() + 15
    for index, part in enumerate(parts):
        candidates, seen = [], set()
        for id, text, metadata, distance in zip(found['ids'][index], found['documents'][index], found['metadatas'][index], found['distances'][index]):
            candidate = builder.candidate({'id': id, 'text': text, 'metadata': metadata, 'distance': distance})
            if candidate['_key'] in seen and (len(parts)>1 or candidate.get('_section')):
                continue
            seen.add(candidate['_key']); candidates.append(candidate)
        # Split questions share the original 30-pair budget; each gets its own ranking.
        if len(parts) > 1:
            candidates = candidates[:per_question]
        ordered, diagnostic = reranker.rank(part, candidates, use_rerank, budget_seconds=max(0, deadline - time.monotonic()))
        diagnostics.append(diagnostic); ordered_lists.append(ordered)
    selected, seen = [], set()
    for offset in range(max((len(rows) for rows in ordered_lists), default=0)):
        for rows in ordered_lists:
            if offset >= len(rows) or rows[offset]['_key'] in seen:
                continue
            row = rows[offset]; seen.add(row['_key'])
            source = builder.source(row); source['source_id'] = f'S{len(selected) + 1}'
            selected.append(source)
            if len(selected) == 5:
                break
        if len(selected) == 5:
            break
    diagnostic = dict(diagnostics[0]) if diagnostics else {'used': False, 'reason': 'empty', 'candidate_count': 0, 'elapsed_ms': 0, 'hybrid_enabled': False}
    diagnostic.update(query_count=len(parts), queries=parts, context_strategy='structural-v1',
                      candidate_count=sum(item['candidate_count'] for item in diagnostics),
                      elapsed_ms=round(sum(item['elapsed_ms'] for item in diagnostics), 2),
                      used=any(item['used'] for item in diagnostics),
                      query_results=[{'used': item['used'], 'reason': item['reason']} for item in diagnostics])
    return selected, diagnostic
