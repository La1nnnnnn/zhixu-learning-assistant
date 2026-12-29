"""Persisted reports from immutable, program-calculated period statistics."""
import json,threading,uuid,hashlib
from backend.services.progress_service import FORMULA
from datetime import datetime,date,time,timedelta,timezone
from storage import db,one,now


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
        if start_day.isoformat()!=payload.get('start_date') or end_day.isoformat()!=payload.get('end_date'):
            raise ValueError('请使用 YYYY-MM-DD 日期')
        if end_day<start_day:raise ValueError('结束日期不能早于开始日期')
        if end_day>current.date():raise ValueError('不能统计尚未发生的日期')
        start=datetime.combine(start_day,time.min,SHANGHAI)
        end=min(current,datetime.combine(end_day+timedelta(days=1),time.min,SHANGHAI))
    else:raise ValueError('报告范围须为本周或自定义日期')
    try:return start.astimezone(timezone.utc).isoformat(),end.astimezone(timezone.utc).isoformat()
    except OverflowError:raise ValueError('请选择有效的日期范围') from None

def snapshot(start,end):
    # Count successful operations, never attempts or administrative work.
    with db() as c:
        c.execute('BEGIN')
        def count(source,field):
            return c.execute(f"""SELECT count(*) FROM {source} WHERE julianday({field})>=julianday(?)
                              AND julianday({field})<julianday(?)""",(start,end)).fetchone()[0]
        questions=count('answered_messages_v3','answered_at')
        checks=count("(SELECT created_at FROM study_sessions WHERE event_type='source_check')",'created_at')
        submitted=count("(SELECT submitted_at FROM assessments WHERE submitted_at IS NOT NULL AND status!='completed')",'submitted_at')
        history=c.execute("SELECT 1 FROM assessments WHERE status='completed' AND score IS NOT NULL LIMIT 1").fetchone() is not None
        excluded=count("(SELECT submitted_at FROM assessments WHERE status='completed')",'submitted_at')
        papers=dict(c.execute("""SELECT count(*) AS assessments,round(avg(score),2) AS average_score,
            max(score) AS highest_score FROM valid_results_v3 WHERE julianday(submitted_at)>=julianday(?)
            AND julianday(submitted_at)<julianday(?)""",(start,end)).fetchone())
        rows=c.execute("""SELECT q.earned_score,q.max_score,q.is_skipped,q.assessment_id,k.id AS topic_id,k.topic
          FROM assessment_questions q JOIN valid_results_v3 a ON a.id=q.assessment_id
          LEFT JOIN knowledge_points k ON k.id=q.knowledge_point_id
          WHERE julianday(a.submitted_at)>=julianday(?) AND julianday(a.submitted_at)<julianday(?)
          ORDER BY a.id,q.ordinal""",(start,end)).fetchall()
    points={}
    scored=[r for r in rows if not r['is_skipped']]
    for r in scored:
        p=points.setdefault(r['topic_id'],dict(topic=r['topic'] or '未归类知识点',question_count=0,
                              earned_score=0,max_score=0,papers=set()))
        p['question_count']+=1
        p['papers'].add(r['assessment_id'])
        p['earned_score']+=r['earned_score']
        p['max_score']+=r['max_score']
    for p in points.values():
        p['assessment_count']=len(p.pop('papers'))
        p['score_rate']=round(p['earned_score']/p['max_score']*100,2)
    topics=sorted(points.values(),key=lambda p:(p['score_rate'],p['topic']))
    return dict(formula_version=FORMULA,timezone='Asia/Shanghai',period_start=start,period_end=end,
      captured_at=now(),questions=questions,answered=questions,source_checks=checks,submitted_only=submitted,
      has_history=history,excluded=excluded-papers['assessments'],**papers,
      graded_questions=len(scored),skipped_questions=len(rows)-len(scored),
      correct=sum(r['earned_score']==r['max_score'] for r in scored),
      partial=sum(0<r['earned_score']<r['max_score'] for r in scored),
      incorrect=sum(r['earned_score']==0 for r in scored),
      topics=topics,weak_points=[p for p in topics if p['earned_score']<p['max_score']])

def fingerprint(stats):
    return hashlib.sha256(dump(stats).encode()).hexdigest()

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
        stats=snapshot(start,end)
        if not any(stats[k] for k in ('questions','source_checks','assessments','submitted_only')):
            raise ValueError('该时段暂无学习记录' if not stats['excluded'] else '本期仅有旧规则或依据不足的成绩，请查看测评历史')
        id=uuid.uuid4().hex
        with db() as c:c.execute('''INSERT INTO weekly_reports
          (id,status,period_start,period_end,stats_snapshot,created_at,request_id,request_signature,formula_version,snapshot_digest)
          VALUES(?,?,?,?,?,?,?,?,?,?)''',(id,'generating',start,end,dump(stats),now(),request_id,signature,FORMULA,fingerprint(stats)))
        launch(build,id)
        return id

def md_text(value):return str(value).replace('|','\\|').replace('\n',' ').replace('\r',' ')

def format_content(stats,narrative):
    local=lambda key:datetime.fromisoformat(stats[key]).astimezone(SHANGHAI).strftime('%Y-%m-%d %H:%M:%S')
    missing='本期暂无有效测评' if stats.get('has_history') else '暂未测评'
    score=lambda key:missing if stats[key] is None else f"{stats[key]:g} 分"
    content=[f"# 知序学习周报\n\n统计范围：{local('period_start')} 至 {local('period_end')}（不含终点，Asia/Shanghai）",
      f"数据截取：{local('captured_at')}。本报告保留生成时的历史快照。",
      '## 学习数据\n\n| 指标 | 数值 |\n| --- | --- |',
      *[f'| {label} | {value} |' for label,value in [
        ('成功问答',stats['answered']),('核对原文',stats.get('source_checks',0)),('已交卷未出成绩',stats.get('submitted_only',0)),('旧规则或依据不足（未计入）',stats.get('excluded',0)),('已完成测评',stats['assessments']),
        ('测评平均分',score('average_score')),('测评最高分',score('highest_score')),
        ('已评题数',stats['graded_questions']),('选做未作答（不计分）',stats.get('skipped_questions',0)),('正确 / 部分正确 / 错误',f"{stats['correct']} / {stats['partial']} / {stats['incorrect']}")]],
      '\n问答按成功回答时间计，测评按交卷时间计。平均分为有效试卷百分制分数的算术平均。跳过的选做题不计分。',
      '## 知识点与待巩固项']
    if stats['topics']:
        content+=['| 知识点 | 题数 | 测评次数 | 得分 / 满分 | 本期得分率 | 失分 |\n| --- | --- | --- | --- | --- | --- |']
        content += [f"| {md_text(p['topic'])} | {p['question_count']} | {p['assessment_count']} | {p['earned_score']:g} / {p['max_score']:g} | {p['score_rate']:g}% | {p['max_score']-p['earned_score']:g} |" for p in stats['topics']]
    else:content+=['尚无本期测评知识点数据；未测评不等于零分。']
    content+=['\n得分率按同一知识点的得分合计除以对应满分合计计算。仅呈现本期样本。',
      '## 学习观察\n\n'+narrative['observations'],'## 下一步建议\n\n'+narrative['recommendations'],
      '---\n本报告由知序在本机根据统计快照生成，未调用在线服务。未统计学习时长、课程完成率或进步幅度。历史快照可能保留后来删除的资料所关联的知识点名称。']
    return '\n\n'.join(content).replace('|\n\n|','|\n|')+'\n'

def build(id):
    row=one('SELECT * FROM weekly_reports WHERE id=?',(id,))
    if not row or row['status']!='generating':return
    try:
        stats=json.loads(row['stats_snapshot'])
        if row['formula_version']!=FORMULA:
            raise ValueError('旧规则未完成的报告无法使用新统计重试，请重新选定日期')
        if (row['snapshot_digest']!=fingerprint(stats) or stats['period_start']!=row['period_start']
                or stats['period_end']!=row['period_end'] or stats['formula_version']!=FORMULA
                or stats['graded_questions']!=stats['correct']+stats['partial']+stats['incorrect']
                or stats['graded_questions']!=sum(p['question_count'] for p in stats['topics'])):
            raise ValueError('统计快照不一致，未生成报告')
        if not stats['graded_questions']:
            missing='本期暂无有效测评' if stats['has_history'] else '暂未测评'
            narrative={'observations':f"成功问答 {stats['answered']} 次，核对原文 {stats['source_checks']} 次，已交卷未出成绩 {stats['submitted_only']} 次。{missing}。",
                       'recommendations':'本期仅回顾活动，暂无有效成绩支持复习建议。'}
        else:
            missed=stats['incorrect']+stats['partial']
            tip='隔几天再做一次不看提示的练习，核对能否独立回忆。'
            if missed and stats['weak_points']:
                loss=stats['weak_points'][0]
                topic=md_text(loss['topic'])
                tip=f"「{topic}」失分 {loss['max_score']-loss['earned_score']:g} 分。先复习原题，写下失分原因，再独立完成一道同类题。"
            narrative={'observations':f"本期有 {stats['assessments']} 次有效测评，共 {stats['graded_questions']} 道计分题，其中 {missed} 道未得满分。",
                       'recommendations':tip}
        content=format_content(stats,narrative)
        with db() as c:
            changed=c.execute("""UPDATE weekly_reports SET status='completed',content=?,completed_at=?,error=NULL
                WHERE id=? AND status='generating' AND stats_snapshot=? AND snapshot_digest=?""",
                (content,now(),id,row['stats_snapshot'],row['snapshot_digest'])).rowcount
            if not changed:raise ValueError('统计快照已变化，未生成报告')
    except Exception as e:
        error=str(e) if isinstance(e,ValueError) else '周报生成失败，请稍后重试'
        with db() as c:c.execute("UPDATE weekly_reports SET status='error',error=? WHERE id=? AND status='generating'",(error,id))

def retry_report(id):
    with lock:
        with db() as c:
            changed=c.execute("UPDATE weekly_reports SET status='generating',error=NULL WHERE id=? AND status='error'",(id,)).rowcount
        if changed:launch(build,id)
