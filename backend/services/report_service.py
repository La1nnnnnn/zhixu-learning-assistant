"""Persisted reports from immutable, program-calculated period statistics."""
import json,threading,uuid
from datetime import datetime,date,time,timedelta,timezone
from storage import db,one,now
from llm import structured_call

SHANGHAI=timezone(timedelta(hours=8))
lock=threading.RLock()

def dump(value):return json.dumps(value,ensure_ascii=False)
def launch(function,id):threading.Thread(target=function,args=(id,),daemon=True).start()

def recover():
    with db() as c:c.execute("UPDATE weekly_reports SET status='error',error='服务重启中断，请重试本次报告' WHERE status='generating'")

def period_bounds(payload,current=None):
    current=(current or datetime.now(timezone.utc)).astimezone(SHANGHAI)
    period=payload.get('period','week')
    if period=='week':
        start=datetime.combine(current.date()-timedelta(days=current.weekday()),time.min,SHANGHAI)
        end=current
    elif period=='custom':
        try:
            start_day=date.fromisoformat(payload.get('start_date',''))
            end_day=date.fromisoformat(payload.get('end_date',''))
        except (ValueError,TypeError):raise ValueError('请选择有效的开始和结束日期（YYYY-MM-DD）') from None
        if end_day<start_day:raise ValueError('结束日期不能早于开始日期')
        if end_day>current.date():raise ValueError('不能统计尚未发生的日期')
        if (end_day-start_day).days>=366:raise ValueError('单次报告范围最多366天')
        start=datetime.combine(start_day,time.min,SHANGHAI)
        end=datetime.combine(end_day+timedelta(days=1),time.min,SHANGHAI)
    else:raise ValueError('报告范围须为本周或自定义日期')
    return start.astimezone(timezone.utc).isoformat(),end.astimezone(timezone.utc).isoformat()

def snapshot(start,end):
    # One read transaction: questions, scores and topics see the same DB version.
    with db() as c:
        c.execute('BEGIN')
        counts=dict(c.execute('''SELECT count(*) AS questions,
          count(CASE WHEN EXISTS(SELECT 1 FROM messages a WHERE a.conversation_id=m.conversation_id
            AND a.request_id=m.request_id AND a.role='assistant' AND a.status='done'
            AND julianday(a.created_at)<julianday(?)) THEN 1 END) AS answered
          FROM messages m WHERE m.role='user' AND julianday(m.created_at)>=julianday(?)
          AND julianday(m.created_at)<julianday(?)''',(end,start,end)).fetchone())
        assessments=dict(c.execute('''SELECT count(*) AS assessments,round(avg(score),2) AS average_score,
          max(score) AS highest_score FROM assessments WHERE status='completed'
          AND julianday(submitted_at)>=julianday(?) AND julianday(submitted_at)<julianday(?)''',(start,end)).fetchone())
        skipped=c.execute('''SELECT count(*) FROM assessment_questions q JOIN assessments a ON a.id=q.assessment_id
          WHERE a.status='completed' AND q.is_skipped=1 AND julianday(a.submitted_at)>=julianday(?)
          AND julianday(a.submitted_at)<julianday(?)''',(start,end)).fetchone()[0]
        rows=[dict(r) for r in c.execute('''SELECT q.earned_score,k.id AS topic_id,k.topic
          FROM assessment_questions q JOIN assessments a ON a.id=q.assessment_id
          LEFT JOIN knowledge_points k ON k.id=q.knowledge_point_id
          WHERE a.status='completed' AND q.earned_score IS NOT NULL AND julianday(a.submitted_at)>=julianday(?)
          AND julianday(a.submitted_at)<julianday(?)''',(start,end))]
    points={}
    for row in rows:
        key=row['topic_id'] or 'unknown'
        point=points.setdefault(key,{'topic':row['topic'] or '未归类知识点','question_count':0,'earned_score':0})
        point['question_count']+=1;point['earned_score']+=row['earned_score'] or 0
    for point in points.values():point['score_rate']=round(point['earned_score']/point['question_count']*100,2)
    topics=sorted(points.values(),key=lambda p:(p['score_rate'],p['topic']))
    return {'formula_version':'period-v2-optional-short','timezone':'Asia/Shanghai','period_start':start,'period_end':end,
      'captured_at':now(),**counts,**assessments,'graded_questions':len(rows),'skipped_questions':skipped,
      'correct':sum(r['earned_score']==1 for r in rows),
      'partial':sum(r['earned_score'] is not None and 0<r['earned_score']<1 for r in rows),
      'incorrect':sum(r['earned_score']==0 for r in rows),
      'topics':topics,'weak_points':[p for p in topics if p['score_rate']<80]}

def generate_report(payload):
    if not isinstance(payload,dict):raise ValueError('请求须为JSON对象')
    request_id=payload.get('request_id')
    if not isinstance(request_id,str) or not 1<=len(request_id)<=128:raise ValueError('缺少有效的请求编号')
    start,end=period_bounds(payload)
    signature=dump({k:payload.get(k) for k in ['period','start_date','end_date']})
    with lock:
        existing=one('SELECT * FROM weekly_reports WHERE request_id=?',(request_id,))
        if existing:
            if existing['request_signature']!=signature:raise ValueError('请求编号已用于另一范围，请重新生成')
            return existing['id']
        stats=snapshot(start,end);id=uuid.uuid4().hex
        with db() as c:c.execute('''INSERT INTO weekly_reports
          (id,status,period_start,period_end,stats_snapshot,created_at,request_id,request_signature)
          VALUES(?,?,?,?,?,?,?,?)''',(id,'generating',start,end,dump(stats),now(),request_id,signature))
        launch(build,id)
        return id

def md_text(value):return str(value).replace('|','\\|').replace('\n',' ').replace('\r',' ')

def format_content(stats,narrative):
    local=lambda key:datetime.fromisoformat(stats[key]).astimezone(SHANGHAI).strftime('%Y-%m-%d %H:%M:%S')
    score=lambda key:'暂无测评' if stats[key] is None else f"{stats[key]:g} 分"
    content=[f"# AI PM 学习复盘\n\n统计范围：{local('period_start')} 至 {local('period_end')}（不含终点，Asia/Shanghai）",
      f"数据截取：{local('captured_at')}。本报告保留生成时的历史快照。",
      '## 学习数据\n\n| 指标 | 数值 |\n| --- | --- |',
      *[f'| {label} | {value} |' for label,value in [
        ('提问次数',stats['questions']),('已获回答',stats['answered']),('已完成测评',stats['assessments']),
        ('测评平均分',score('average_score')),('测评最高分',score('highest_score')),
        ('已评题数',stats['graded_questions']),('选做未作答（不计分）',stats.get('skipped_questions',0)),('正确 / 部分正确 / 错误',f"{stats['correct']} / {stats['partial']} / {stats['incorrect']}")]],
      '\n口径：提问按发起时间计数，重试不重复；回答限本次截取时已成功的对应问答。测评按交卷时间统计且仅含已评分完成的试卷；平均分为试卷等权平均。选做未作答不计入已评题数、错题或知识点得分率。',
      '## 知识点与待巩固项']
    if stats['topics']:
        content+=['| 知识点 | 本期题数 | 本期得分率 | 状态 |\n| --- | --- | --- | --- |']
        content += [f"| {md_text(p['topic'])} | {p['question_count']} | {p['score_rate']:g}% | {'待巩固' if p['score_rate']<80 else '本期表现较好'} |" for p in stats['topics']]
    else:content+=['尚无本期测评知识点数据；未测评不等于零分。']
    content+=['\n得分率为本期题目实际得分 / 本期题数；低于80%列为待巩固项，不代表课程整体掌握度。',
      '## 学习观察\n\n'+narrative['observations'],'## 下一步建议\n\n'+narrative['recommendations'],
      '---\n数值由程序汇总；观察与建议由AI辅助撰写（无数据报告除外），请结合原始答题核对。未统计学习时长、课程完成率或进步幅度。历史快照可能保留后来删除的资料所关联的知识点名称。']
    return '\n\n'.join(content).replace('|\n\n|','|\n|')+'\n'

def build(id):
    row=one('SELECT * FROM weekly_reports WHERE id=?',(id,))
    if not row or row['status']!='generating':return
    try:
        stats=json.loads(row['stats_snapshot'])
        if not stats['questions'] and not stats['assessments']:
            narrative={'observations':'该时间范围尚无学习问答或已完成测评记录。','recommendations':'选择一份资料提出问题，再完成一次测评，为下一次复盘积累依据。'}
        else:
            # No document text, questions, answers or API secrets leave this service.
            model_stats={k:v for k,v in stats.items() if k not in ['topics','weak_points']}
            model_stats['topics']=stats['topics'][:50]
            model_stats['topics_omitted']=max(0,len(stats['topics'])-50)
            narrative=structured_call('report',model_stats)
            if not isinstance(narrative,dict) or any(not isinstance(narrative.get(k),str) or not 1<=len(narrative[k].strip())<=12000 for k in ['observations','recommendations']):
                raise ValueError('周报正文格式无效，请重试')
        content=format_content(stats,narrative)
        with db() as c:c.execute("UPDATE weekly_reports SET status='completed',content=?,completed_at=?,error=NULL WHERE id=? AND status='generating'",(content,now(),id))
    except Exception as e:
        error=str(e) if isinstance(e,ValueError) else '周报生成失败，请稍后重试'
        with db() as c:c.execute("UPDATE weekly_reports SET status='error',error=? WHERE id=? AND status='generating'",(error,id))

def retry_report(id):
    with lock:
        with db() as c:
            changed=c.execute("UPDATE weekly_reports SET status='generating',error=NULL WHERE id=? AND status='error'",(id,)).rowcount
        if changed:launch(build,id)
