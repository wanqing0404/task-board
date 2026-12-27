import base64,csv,io,json,re,zipfile,xml.etree.ElementTree as E
from datetime import datetime,timedelta
from uuid import uuid4
NS={'s':'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}
def read_rows(data,name):
 if name.lower().endswith('.csv'):
  for encoding in ['utf-8-sig','gb18030']:
   try:return [('CSV',list(csv.reader(io.StringIO(data.decode(encoding)))))]
   except UnicodeError:continue
  raise ValueError('CSV 编码无法识别，请另存为 UTF-8 CSV')
 if not name.lower().endswith('.xlsx'):raise ValueError('请上传 .xlsx 或 .csv 文件；旧版 .xls 请先另存为 .xlsx')
 with zipfile.ZipFile(io.BytesIO(data)) as z:
  if sum(i.file_size for i in z.infolist())>20000000:raise ValueError('表格解压后过大，请精简后上传')
  strings=[]
  if 'xl/sharedStrings.xml' in z.namelist():strings=[''.join(t.itertext()) for t in E.fromstring(z.read('xl/sharedStrings.xml')).findall('s:si',NS)]
  if len(strings)>100000:raise ValueError('表格内容过多')
  out=[]
  sheets=E.fromstring(z.read('xl/workbook.xml')).findall('s:sheets/s:sheet',NS)
  relationships={v.get('Id'):v.get('Target') for v in E.fromstring(z.read('xl/_rels/workbook.xml.rels'))}
  for sheet in sheets[:20]:
   rid=sheet.get('{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id');target=relationships.get(rid,'');target=target.lstrip('/') if target.startswith('/') else 'xl/'+target
   if '..' in target:continue
   rows=[]
   for row in E.fromstring(z.read(target)).findall('s:sheetData/s:row',NS):
    cells={}
    for cell in row.findall('s:c',NS):
     col=re.sub('[0-9]','',cell.get('r','A1'));index=0
     for c in col:index=index*26+ord(c)-64
     v=cell.find('s:v',NS);value=v.text or '' if v is not None else ''
     if cell.get('t')=='s':value=strings[int(value)]
     elif cell.get('t')=='inlineStr':value=''.join(cell.find('s:is',NS).itertext())
     if index<=100:cells[index-1]=value
    if cells:rows.append([cells.get(i,'') for i in range(max(cells)+1)])
    if len(rows)>5000:raise ValueError('表格行数过多，最多读取5000行')
   out.append((sheet.get('name','工作表'),rows))
  return out
ALIASES={'title':['任务/动作','任务名称','任务','工作内容','任务内容'],'role':['岗位','职能'],'owner':['负责人','责任人'],'approver':['确认人','审核人'],'day':['日程','筹备日程','第几天'],'offset':['倒推节点','直播前天数','提前天数'],'date':['任务日期','截止日期','计划日期'],'status':['状态','任务状态'],'priority':['优先级'],'note':['进度/阻塞备注','进度 / 阻塞备注','备注','任务说明']}
def parse_excel(payload):
 try:data=base64.b64decode(payload.get('data',''),validate=True)
 except Exception:raise ValueError('上传文件内容无效')
 if not data or len(data)>5000000:raise ValueError('请上传不超过5MB的表格')
 if payload.get('taskKind') in ('daily','event','project'):return task_rows(data,payload)
 live=datetime.fromisoformat(payload['live']);cycle=int(payload['cycle']);warnings=[];result=[];chosen=''
 for sheet,rows in read_rows(data,payload.get('name','')):
  mapping=None
  for i,row in enumerate(rows[:30]):
   headers=[str(v).strip().replace('\n','') for v in row];found={key:next((j for j,v in enumerate(headers) if v in names),None) for key,names in ALIASES.items()}
   if found['title'] is not None:mapping=found;start=i+1;chosen=sheet;break
  if mapping is None:continue
  def get(row,key):j=mapping.get(key);return str(row[j]).strip() if j is not None and j<len(row) else ''
  records=[]
  for n,row in enumerate(rows[start:],start+1):
   title=get(row,'title')
   if not title:continue
   if len(title)>80:raise ValueError('第%d行任务名称超过80字，请精简'%n)
   day=get(row,'day');off=get(row,'offset');date=get(row,'date');node=None
   if day:
    m=re.fullmatch(r'第?\s*(\d+)\s*天?',day)
    if m:node=('day',int(m.group(1)))
   if off:
    m=re.search(r'\d+',off)
    if m:node=('offset',int(m.group()))
    elif off in ['直播当天','当天','T']:node=('offset',0)
   if date:
    try:
     if re.fullmatch(r'\d+(\.\d+)?',date):d=datetime(1899,12,30)+timedelta(days=float(date))
     else:d=datetime.fromisoformat(date.replace('/','-'))
     node=('offset',(live.date()-d.date()).days)
    except ValueError:warnings.append('第%d行日期未识别，沿用日程或默认首日'%n)
   if node and node[0]=='day':
    if not 1<=node[1]<=365:raise ValueError('第%d行日程超出1—365天'%n)
    cycle=max(cycle,node[1])
   if node and node[0]=='offset':
    if not 0<=node[1]<365:raise ValueError('第%d行日期必须在直播当天或之前365天内'%n)
    cycle=max(cycle,node[1]+1)
   records.append((n,row,title,node))
  statuses={'待开始':0,'未开始':0,'待办':0,'待办事项':0,'进行中':1,'待确认':2,'审核中':2,'已完成':3,'完成':3}
  for n,row,title,node in records:
   offset=cycle-node[1] if node and node[0]=='day' else node[1] if node else cycle-1
   if node is None:warnings.append('第%d行未填写日程，暂排在筹备首日'%n)
   role=get(row,'role') or '运营'
   if role not in ['运营','设计']:warnings.append('第%d行岗位“%s”暂按运营导入'%(n,role));role='运营'
   status=get(row,'status')
   if status and status not in statuses:warnings.append('第%d行状态“%s”暂按待开始导入'%(n,status))
   result.append(dict(id=str(uuid4()),title=title,role=role,owner=get(row,'owner'),approver=get(row,'approver'),offset=offset,status=statuses.get(status,0),priority=get(row,'priority'),note=get(row,'note')))
  if result:break
 if not result:raise ValueError('未找到任务。请在表格中包含“任务/动作”或“任务名称”列')
 if len(result)>500:raise ValueError('每个看板最多500项任务')
 return {'tasks':result,'cycle':cycle,'sheet':chosen,'warnings':warnings[:30]}

def task_rows(data,payload):
 kind=payload['taskKind']
 stages={'daily':['待开始','进行中','已完成'],'event':['待开始','进行中','待验收','已完成'],'project':['需求池','待开始','进行中','待验收','已完成','已暂停']}[kind]
 fields=dict(ALIASES,note=['备注','进度/阻塞备注','进度 / 阻塞备注'],description=['任务说明'],phase=['阶段'],acceptance=['验收标准'],blocked=['阻塞原因'],links=['相关链接'],startDate=['开始日期'],subtasks=['子任务'])
 def date(s):
  if not s:return ''
  try:
   d=datetime(1899,12,30)+timedelta(days=float(s)) if re.fullmatch(r'\d+(\.\d+)?',s) else datetime.fromisoformat(s.replace('/','-'))
   return d.date().isoformat()
  except (ValueError,OverflowError):raise ValueError('无法识别日期 '+s[:30])
 for sheet,rows in read_rows(data,payload['name']):
  for i,row in enumerate(rows[:30]):
   cols={k:next((j for j,x in enumerate(row) if str(x).strip() in names),None) for k,names in fields.items()}
   if cols['title'] is not None:break
  else:continue
  tasks=[];warnings=[]
  for n,row in enumerate(rows[i+1:],i+2):
   def get(k):
    j=cols[k]
    return str(row[j]).strip() if j is not None and j<len(row) else ''
   if not get('title'):continue
   t={k:get(k) for k in ['title','owner','priority','note','description','acceptance','blocked','links']}
   if len(t['title'])>80 or any(len(x)>5000 for x in t.values()):raise ValueError('第%d行任务名称或内容过长'%n)
   s=get('status') or '待开始'
   if s=='待确认':s='待验收'
   if s not in stages:warnings.append('第%d行状态改为待开始'%n);s='待开始'
   t.update(id=str(uuid4()),priority=t['priority'] or '中',status=stages.index(s),startDate=date(get('startDate')),dueDate=date(get('date')),subtasks=[dict(title=x.lstrip('☑☐ '),done=x.startswith('☑')) for x in get('subtasks').splitlines() if x.strip()])
   if t['startDate'] and t['dueDate'] and t['startDate']>t['dueDate']:raise ValueError('第%d行开始日期晚于截止日期'%n)
   if kind!='project':t['phase']=get('phase') or ('日常运营' if kind=='daily' else '方案策划')
   tasks.append(t)
   if len(tasks)>500:raise ValueError('单次最多导入500项任务')
  if tasks:return dict(tasks=tasks,warnings=warnings[:10])
 raise ValueError('请检查“任务名称”列及任务内容')
