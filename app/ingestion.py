import json,re,subprocess,threading,time,zipfile
from pathlib import Path
from PIL import Image
from config import DATA,ROOT
from storage import allrows,one,db,update_doc,now
from embedding import encoder
from vector_store import RECOVERY_STAGE,mark_index_error
NS={'a':'http://schemas.openxmlformats.org/drawingml/2006/main','p':'http://schemas.openxmlformats.org/presentationml/2006/main','r':'http://schemas.openxmlformats.org/officeDocument/2006/relationships'}
def parse(path,job):
    ext=path.suffix.lower();parts=[];images=[];warnings=[];report={};page_reports={}
    def add(text,location,kind='native'):
        if text.strip():parts.append({'text':text.strip(),'location':location,'kind':kind})
    def track_page(number,location):
        page_reports[location]={'page':number,'location':location,'native_chars':0,'ocr_chars':0,'image_count':0,
            'ocr_images':0,'ocr_text_images':0,'images_without_text':0,'small_images_skipped':0}
    def picture(blob,location):
        page=page_reports.get(location)
        if page:page['image_count']+=1
        target=job/f'ocr-{len(images)}.png'
        try:
            import io
            if len(images)>=150:raise ValueError('单份文档图片超过150张，请拆分上传')
            with Image.open(io.BytesIO(blob)) as im:
                if im.width*im.height>40_000_000:raise ValueError('图片像素超限')
                if ext in ('.png','.jpg','.jpeg'):im.load()
                if (im.width<200 or im.height<120) and ext not in ('.png','.jpg','.jpeg'):
                    if page:page['small_images_skipped']+=1
                    return
                im=im.convert('RGB');im.thumbnail((2600,2600));im.save(target)
            images.append({'file':target.name,'location':location})
            if page:page['ocr_images']+=1
        except Exception as e:
            if ext in ('.png','.jpg','.jpeg'):raise ValueError('图片损坏或无法打开，请核对后重新上传') from e
            warnings.append(f'{location} 图片未解析：{type(e).__name__}')
    if ext in ['.md','.txt']:
        raw=path.read_bytes()
        try:text=raw.decode('utf-8-sig')
        except UnicodeDecodeError:text=raw.decode('gb18030')
        if ext=='.md':
            headings=[];body=[];fenced=False
            def flush():
                content='\n'.join(body).strip()
                if re.sub(r'[\s\-_*]','',content):
                    title=' / '.join(x[1] for x in headings)
                    add((title+'\n'+content).strip(),title[-240:] or '正文')
            for line in text.splitlines():
                if line.lstrip().startswith(('```','~~~')):fenced=not fenced
                match=re.match(r'^(#{1,6})\s+(.+)',line) if not fenced else None
                if match:
                    flush();body=[]
                    level=len(match[1]);headings=[x for x in headings if x[0]<level]
                    headings.append((level,match[2].strip()))
                else:body.append(line)
            flush()
            if re.search(r'!\[.*?\]\(',text):warnings.append('Markdown 图片附件尚未导入；未自动读取本地路径或抓取远程图片')
        else:add(text,'全文')
    elif ext=='.pptx':
        from pptx import Presentation
        from pptx.enum.shapes import MSO_SHAPE_TYPE
        deck=Presentation(path)
        if len(deck.slides)>300:raise ValueError('幻灯片超过300页，请拆分上传')
        report={'version':'pptx-text-v2','page_count':len(deck.slides),'notes':[],'captured_at':now()}
        def visit(shapes,page):
            lines=[]
            for shape in shapes:
                if shape.shape_type==MSO_SHAPE_TYPE.GROUP:lines.extend(visit(shape.shapes,page))
                if shape.has_text_frame:lines.append(shape.text)
                if shape.has_table:
                    lines.extend(' | '.join(cell.text for cell in row.cells) for row in shape.table.rows)
                if shape.shape_type==MSO_SHAPE_TYPE.PICTURE:picture(shape.image.blob,f'幻灯片 {page}')
            return lines
        for i,slide in enumerate(deck.slides,1):
            location=f'幻灯片 {i}'
            track_page(i,location)
            text='\n'.join(visit(slide.shapes,i))
            page_reports[location]['native_chars']=len(text.strip())
            # A chapter title is still course content; retain it with its actual slide number.
            add(text,location)
    elif ext=='.pdf':
        import pymupdf
        with pymupdf.open(path) as pdf:
            if pdf.needs_pass:raise ValueError('PDF 已加密，请先解密')
            if len(pdf)>300:raise ValueError('PDF 超过300页，请拆分上传')
            report={'version':'pdf-text-v2','page_count':len(pdf),'notes':[],'captured_at':now()}
            for i,page in enumerate(pdf,1):
                text=page.get_text()
                location=f'PDF 第 {i} 页'
                track_page(i,location)
                page_reports[location]['native_chars']=len(text.strip())
                add(text,location)
                if len(text.strip())<60:
                    scale=min(1.5,2600/max(page.rect.width,page.rect.height,1))
                    picture(page.get_pixmap(matrix=pymupdf.Matrix(scale,scale)).tobytes('png'),location)
                elif page.get_images():warnings.append(f'PDF 第 {i} 页含图片，首版仅索引原生文字；图片内容可能缺失')
    elif ext=='.docx':
        from document_structure import read_docx
        extracted,report,notes=read_docx(path)
        parts.extend(extracted);warnings.extend(notes)
    elif ext in ['.png','.jpg','.jpeg']:picture(path.read_bytes(),'图片')
    else:raise ValueError('不支持的格式')
    if images:
        try:
            manifest=job/'ocr-input.json';manifest.write_text(json.dumps(images,ensure_ascii=False),encoding='utf-8')
            result=subprocess.run(['powershell.exe','-NoProfile','-ExecutionPolicy','Bypass','-File',str(ROOT/'windows_ocr.ps1'),'-InputDirectory',str(job),'-ManifestPath',str(manifest)],capture_output=True,timeout=240,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            output=job/'ocr-results.json'
            if result.returncode or not output.exists():
                diagnostic=b'\n'.join(value for value in [getattr(result,'stdout',b''),getattr(result,'stderr',b'')] if value)
                (job/'ocr-run.log').write_bytes(diagnostic)
                raise ValueError('本地OCR执行失败；原生文字仍保留，诊断已保存到本机处理日志')
            recognized=json.loads(output.read_text(encoding='utf-8-sig'));mapping={x['file']:x['location'] for x in images}
            for item in recognized:
                if item.get('file') not in mapping:continue
                location=mapping[item['file']];page=page_reports.get(location)
                if item['status']=='ok':
                    text='\n'.join(re.sub(r'(?<=[\u3400-\u9fff])\s+(?=[\u3400-\u9fff])','',line['text']) for line in item['lines'])
                    add(text,location,'ocr')
                    if page:
                        page['ocr_chars']+=len(text.strip())
                        page['ocr_text_images' if text.strip() else 'images_without_text']+=1
                    elif not text.strip():warnings.append(location+' 的图片未检出文字')
                else:warnings.append(location+' 的图片 OCR 失败')
            missing=set(mapping)-{item.get('file') for item in recognized}
            for file in sorted(missing):warnings.append(mapping[file]+' 的图片 OCR 未返回结果')
        except Exception:warnings.append('本机图片识别不可用，请检查 OCR 语言包或权限。未转发至云端。')
        limitation='本地OCR仅提取图片文字；表格结构、流程图箭头与视觉含义未重建，不能视为完整理解图像。'
        if report:report['notes'].append(limitation)
        else:warnings.append(limitation)
    if report:
        for page in page_reports.values():
            page['has_text']=bool(page['native_chars'] or page['ocr_chars'])
            if not page['has_text']:warnings.append(page['location']+' 未提取到可检索文字，请核对是否为空白页或纯图片页')
            elif page['images_without_text']:report['notes'].append(f"{page['location']}：{page['images_without_text']}张图片未检出文字，但本页已提取到其他文字；图片无文字不等于整页解析失败。")
        pages=list(page_reports.values());report['pages']=pages
        report.update(text_page_count=sum(p['has_text'] for p in pages),native_page_count=sum(bool(p['native_chars']) for p in pages),
            ocr_page_count=sum(bool(p['ocr_chars']) for p in pages),
            **{field:sum(p[field] for p in pages) for field in ['image_count','ocr_images','ocr_text_images','images_without_text','small_images_skipped']})
    (job/'parse-report.json').write_text(json.dumps(report,ensure_ascii=False),encoding='utf-8')
    if not parts:warnings.append('没有可用文字。可查看原件或补充文字版，不用于检索和出题。')
    return parts,list(dict.fromkeys(warnings))

class Worker:
    def __init__(self,collection):self.collection=collection;self.stop=threading.Event();self.thread=None
    def process(self,row):
        id=row['id'];job=DATA/'jobs'/id;job.mkdir(exist_ok=True)
        try:
            try:parser_version=json.loads(row.get('parse_report') or '{}').get('version')
            except (TypeError,ValueError):parser_version=None
            expected={'.docx':'docx-text-v3','.pdf':'pdf-text-v2'}.get(Path(row['path']).suffix.lower())
            reuse_allowed=not expected or parser_version==expected
            cached=allrows('SELECT id,text,location,kind FROM chunks WHERE document_id=?',(id,)) if reuse_allowed and row['stage']==RECOVERY_STAGE and row.get('model_version')==encoder.version() else []
            if cached:
                chunks=cached;warnings=json.loads(row.get('warnings') or '[]');report=json.loads(row.get('parse_report') or '{}')
                update_doc(id,status='embedding',stage='从已有文字恢复本地索引',error=None)
            else:
                update_doc(id,status='parsing',stage='提取文字与本地图片识别',error=None)
                parts,warnings=parse(Path(row['path']),job)
                report=json.loads((job/'parse-report.json').read_text(encoding='utf-8'))
                chunks=[]
                for part in parts:
                    for text in encoder.split(part['text']):chunks.append({**part,'text':text,'id':f'{id}-{len(chunks)}'})
            if not chunks:
                # Reparse may replace previously indexed text with a view-only result.
                with db() as c:
                    c.execute('DELETE FROM chunks WHERE document_id=?',(id,))
                    c.execute("""UPDATE documents SET status='view_only',stage='仅查看 · 无可检索文字',
                        chunk_count=0,model_version=NULL,parse_report=?,warnings=?,error=NULL WHERE id=?""",
                        (json.dumps(report,ensure_ascii=False),json.dumps(warnings,ensure_ascii=False),id))
                return
            report['read_locations']=list(dict.fromkeys(p['location'] for p in chunks))
            update_doc(id,status='embedding',stage='本地向量化',warnings=json.dumps(warnings,ensure_ascii=False))
            vectors=encoder.encode([p['text'] for p in chunks])
            update_doc(id,status='indexing',stage='写入 ChromaDB')
            self.collection.delete(where={'document_id':id})
            for start in range(0,len(chunks),100):
                batch=chunks[start:start+100]
                self.collection.upsert(ids=[p['id'] for p in batch],embeddings=vectors[start:start+100],documents=[p['text'] for p in batch],metadatas=[{'document_id':id,'location':p['location'],'kind':p['kind']} for p in batch])
            with db() as c:
                c.execute('DELETE FROM chunks WHERE document_id=?',(id,))
                c.executemany('INSERT INTO chunks VALUES(?,?,?,?,?)',[(p['id'],id,p['text'],p['location'],p['kind']) for p in chunks])
                c.execute('UPDATE documents SET status=?,stage=?,chunk_count=?,model_version=?,parse_report=?,error=NULL WHERE id=?',('partial' if warnings else 'ready','可用于检索',len(chunks),encoder.version(),json.dumps(report,ensure_ascii=False),id))
        except Exception as e:
            index_failure=mark_index_error(e)
            update_doc(id,status='error',stage='索引异常' if index_failure else '处理失败',error='本地索引无法读取，原文件已保留；重新启动后将自动修复索引' if index_failure else str(e)[:400])
    def loop(self):
        while not self.stop.is_set():
            row=one("SELECT * FROM documents WHERE status='queued' ORDER BY created_at LIMIT 1")
            if row:self.process(row)
            else:self.stop.wait(.5)
    def start(self):
        with db() as c:
            c.execute("UPDATE documents SET status='queued',stage='重启后恢复处理' WHERE status IN ('parsing','embedding','indexing')")
            c.execute("UPDATE documents SET status='delete_failed',stage='删除中断，请重试删除',error='上次删除未完成' WHERE status='deleting'")
            if encoder.ready():c.execute("UPDATE documents SET status='queued',stage='模型版本改变，重建索引' WHERE status IN ('ready','partial') AND model_version != ?",(encoder.version(),))
            if encoder.ready():
                for row in c.execute("SELECT id,name,parse_report FROM documents WHERE status IN ('ready','partial')").fetchall():
                    if not row['name'].lower().endswith('.docx'):continue
                    try:version=json.loads(row['parse_report'] or '{}').get('version')
                    except (TypeError,ValueError):version=None
                    if version!='docx-text-v3':c.execute("UPDATE documents SET status='queued',stage='升级解析：补全章节与原生文本框' WHERE id=?",(row['id'],))
        self.thread=threading.Thread(target=self.loop,daemon=True);self.thread.start()
