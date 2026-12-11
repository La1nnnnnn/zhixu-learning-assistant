from pathlib import Path
DIRECTORY=Path(__file__).resolve().parent/'prompts'
def load_prompt(role):
    if role not in ['assistant','quiz','grading','report']:raise ValueError('未知模型角色')
    return (DIRECTORY/(role+'.md')).read_text(encoding='utf-8')
