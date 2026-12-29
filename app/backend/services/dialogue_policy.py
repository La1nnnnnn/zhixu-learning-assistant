import re
def is_style_feedback(text):
    return any(x in text for x in ['直接告诉我','直接告诉你','直接给我','不要列举编号','不是根据资料直接列举编号','别列编号','不要编号','不要用编号'])
def is_source_question(text):
    return bool(re.search(r'\bS\d',text,re.I)) and any(x in text for x in ['是什么','什么意思','对应','来源','哪'])
def latest_learning_question(history):
    return next((x['content'] for x in reversed(history) if x['role']=='user' and not is_style_feedback(x['content']) and not is_source_question(x['content'])),'')
def merge_fragments(texts):
    result=''
    for text in texts:
        overlap=next((n for n in range(min(120,len(result),len(text)),0,-1) if result.endswith(text[:n])),0)
        result+=text[overlap:] if overlap else ('\n' if result else '')+text
    return result
