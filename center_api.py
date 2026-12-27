import json,secrets,hashlib,sqlite3,datetime
from excel_import import parse_excel
import os
EXISTING=os.getenv('EXTERNAL_BOARD_URL','')
TEMPLATES={'live':('直播筹备',['确认主题与核心产品','确认产品价格和权益','制作直播视觉物料','发布预热与预约','直播彩排与最终检查','直播执行与复盘']), 'event':('活动筹备',['确认活动目标与方案','锁定场地与合作方','准备活动物料','发布活动宣传','现场执行准备','活动执行与复盘']), 'daily':('日常工作',[]), 'project':('项目推进',['明确项目目标与范围','确认任务分工','完成方案评审','执行主要工作','验收与交付','复盘归档'])}
def init_center(db):
 db.execute('CREATE TABLE IF NOT EXISTS centers (id TEXT PRIMARY KEY, token_hash TEXT NOT NULL, name TEXT NOT NULL)')
 db.execute('CREATE TABLE IF NOT EXISTS center_boards (id TEXT PRIMARY KEY, center_id TEXT NOT NULL, title TEXT NOT NULL, kind TEXT NOT NULL, url TEXT NOT NULL, archived INTEGER NOT NULL DEFAULT 0, external INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL)')
 if 'deleted_at' not in {row[1] for row in db.execute('PRAGMA table_info(center_boards)')}:db.execute('ALTER TABLE center_boards ADD COLUMN deleted_at TEXT')
def center_api(handler,path,body):
 with sqlite3.connect(handler.db_path,timeout=15) as db:
  db.row_factory=sqlite3.Row
  if path=='/api/centers' and handler.command=='POST':
   identifier=secrets.token_hex(16);token=secrets.token_hex(32);name=str(body.get('name','团队任务中心')).strip()[:80] or '团队任务中心'
   db.execute('INSERT INTO centers VALUES (?,?,?)',(identifier,hashlib.sha256(token.encode()).hexdigest(),name))
   if EXISTING:db.execute('INSERT INTO center_boards (id,center_id,title,kind,url,archived,external,created_at) VALUES (?,?,?,?,?,0,1,?)',(secrets.token_hex(16),identifier,'现有直播任务看板','live',EXISTING,datetime.datetime.now().isoformat()))
   db.commit();return handler.reply({'id':identifier,'key':token,'name':name},201)
  import re
  import_request=path.endswith('/import-excel')
  if import_request:path=path[:-13]
  match=re.fullmatch(r'/api/centers/([a-f0-9]{32})(?:/boards(?:/([a-f0-9]{32}))?)?',path)
  if not match:return handler.reply({'error':'接口不存在'},404)
  identifier,board_id=match.groups();token=handler.headers.get('Authorization','').removeprefix('Bearer ')
  center=db.execute('SELECT * FROM centers WHERE id=? AND token_hash=?',(identifier,hashlib.sha256(token.encode()).hexdigest())).fetchone()
  if not center:return handler.reply({'error':'任务中心链接无效'},403)
  if import_request:
   if handler.command!='POST':return handler.reply({'error':'不支持的方法'},405)
   try:return handler.reply(parse_excel(body))
   except Exception as error:return handler.reply({'error':str(error) if isinstance(error,ValueError) else '表格读取失败，请上传有效xlsx或CSV文件'},400)
  if handler.command=='GET':
   records=[dict(row) for row in db.execute('SELECT * FROM center_boards WHERE center_id=? ORDER BY created_at DESC',(identifier,))]
   for record in records:
    state=None
    if record['external']:
     record['title']='直播任务'
     try:
      state=live_progress();record.update(total=len(state['tasks']),done=sum(t['status']==3 for t in state['tasks']),date=state['live'].split('T')[0],inProgress=sum(t['status']==1 for t in state['tasks']))
     except Exception:record['progressUnavailable']=True
    if not record['external']:
     row=db.execute('SELECT state_json FROM boards WHERE id=?',(record['id'],)).fetchone()
     if row:
      state=json.loads(row['state_json']);record['inProgress']=sum(t['status']==(2 if state.get('boardType')=='project' else 1) for t in state['tasks']);record['title']=state['theme'];record['total']=len(state['tasks']);record['done']=sum(t['status']==(4 if state.get('boardType')=='project' else 2 if state.get('boardType')=='daily' else 3) for t in state['tasks']);record['date']='' if state.get('boardType')=='daily' else state.get('endDate',state.get('live','').split('T')[0])
    if state:
     record.update(boardOwner=(state.get('boardOwner') or ''),rewardAmount=(state.get('rewardAmount') or ''),requirementSource=(state.get('requirementSource') or ''),startDate=state.get('startDate',''),endDate=state.get('endDate') or state.get('live','').split('T')[0])
     if state.get('boardType')=='daily' and not state.get('projectDatesSet'):record.update(startDate='',endDate='',date='')
     record['completion']=round(record.get('done',0)/record['total']*100) if record.get('total') else 0
   return handler.reply({'name':center['name'],'boards':records})
  if handler.command=='PUT' and board_id:
   record=db.execute('SELECT * FROM center_boards WHERE id=? AND center_id=?',(board_id,identifier)).fetchone()
   if not record:return handler.reply({'error':'看板不存在'},404)
   if record['external'] and body.get('action') in ['delete','restore']:return handler.reply({'error':'关联的直播看板不能删除，可归档或恢复'},400)
   if body.get('action') in ['delete','restore']:
    stamp=datetime.datetime.now().isoformat() if body['action']=='delete' else None
    db.execute('UPDATE center_boards SET deleted_at=? WHERE id=? AND center_id=?',(stamp,board_id,identifier));db.commit();return handler.reply({'ok':True})
   db.execute('UPDATE center_boards SET archived=? WHERE id=? AND center_id=?',(1 if body.get('archived') else 0,board_id,identifier));db.commit();return handler.reply({'ok':True})
  if handler.command!='POST' or board_id:return handler.reply({'error':'不支持的方法'},405)
  kind=body.get('kind');title=str(body.get('title','')).strip();live=body.get('live');cycle=body.get('cycle',14)
  if kind not in TEMPLATES or not title or len(title)>80 or type(cycle) is not int or not 1<=cycle<=365:return handler.reply({'error':'请检查看板类型、标题和周期'},400)
  if kind=='daily' and not live:live=datetime.date.today().isoformat()+'T18:00'
  try:datetime.datetime.fromisoformat(live)
  except Exception:return handler.reply({'error':'请填写目标日期'},400)
  raw_content=body.get('content','')
  if not isinstance(raw_content,str):return handler.reply({'error':'请填写有效的看板内容'},400)
  content=[line.strip() for line in raw_content.splitlines() if line.strip()]
  if len(content)>500 or any(len(line)>80 for line in content):return handler.reply({'error':'最多500项任务，每行任务名称最多80字'},400)
  if content and body.get('excel'):return handler.reply({'error':'请在看板内容和Excel之间选择一种任务来源，移除表格后再创建文字任务'},400)
  tasks=[]
  if body.get('excel'):
   try:
    imported=parse_excel({**body['excel'],'live':live,'cycle':cycle});tasks=imported['tasks'];cycle=imported['cycle']
   except Exception as error:return handler.reply({'error':str(error) if isinstance(error,ValueError) else '表格读取失败'},400)
  elif kind=='live' and not content and body.get('source'):
   source=db.execute("SELECT * FROM center_boards WHERE center_id=? AND id=? AND kind='live' AND deleted_at IS NULL",(identifier,body['source'])).fetchone()
   if not source:return handler.reply({'error':'请选择有效的直播看板'},400)
   try:
    previous=live_progress() if source['external'] else json.loads(db.execute('SELECT state_json FROM boards WHERE id=?',(source['id'],)).fetchone()[0])
    tasks=[dict(t,id=secrets.token_hex(16),status=0,offset=min(t['offset'],cycle-1)) for t in previous['tasks']]
   except Exception:return handler.reply({'error':'读取直播任务失败，请重新选择'},400)
  elif body.get('useTemplate',True):
   names=TEMPLATES[kind][1]
   for i,name in enumerate(names):tasks.append({'id':secrets.token_hex(16),'title':name,'role':'设计' if '视觉' in name or '物料' in name else '运营','owner':'','approver':'','offset':round((cycle-1)*(1-i/max(1,len(names)-1))),'status':0,'priority':'高' if i in [0,len(names)-1] else '中','note':''})
  if content:
   tasks=[{'id':secrets.token_hex(16),'title':name,'role':'运营','owner':'','approver':'','offset':0,'status':0,'priority':'中','note':''} for name in content]
  board=secrets.token_hex(16);key=secrets.token_hex(32);state={'theme':title,'live':live,'cycle':cycle,'tasks':tasks,'activity':[],'boardType':kind,'ownerDirectory':['成员1','成员2','成员3','成员4','成员5','成员6'],'approverDirectory':['成员4','成员6','成员5']}
  if 'members' in body:
   raw_members=body['members']
   if not isinstance(raw_members,str):return handler.reply({'error':'请填写有效的团队成员名单'},400)
   members=list(dict.fromkeys(n.strip() for n in re.split(r'[、,，;；\n]+',raw_members) if n.strip()))
   if len(members)>100 or any(len(n)>20 for n in members):return handler.reply({'error':'团队成员最多100人，每个姓名最多20字'},400)
   state['ownerDirectory']=members
  state['ownerDirectory']=list(dict.fromkeys(state['ownerDirectory']+[name for task in tasks for name in task['owner'].split('、') if name]));state['approverDirectory']=list(dict.fromkeys(state['approverDirectory']+[name for task in tasks for name in task['approver'].split('、') if name]))
  if kind in ['project','event','daily']:
   end=datetime.datetime.fromisoformat(live).date();start=min(datetime.date.today(),end)
   state['startDate']=start.isoformat();state['endDate']=end.isoformat();state.pop('approverDirectory',None)
   project_tasks=[]
   for task in tasks:
    due=end-datetime.timedelta(days=task['offset'])
    project_tasks.append({'id':task['id'],'title':task['title'],'owner':task['owner'],'priority':task['priority'],'status':4 if task['status']==3 else 3 if task['status']==2 else 2 if task['status']==1 else 1,'startDate':'','dueDate':due.isoformat(),'description':'','note':task['note'],'acceptance':'','subtasks':[],'links':'','blocked':''})
   state['tasks']=project_tasks
  if kind=='event':
   phases=['方案策划','人员协调','场地物料','宣传报名','执行准备','活动当天','活动收尾']
   state.update(location='',goal='',budget='',eventLead='',eventTime=live)
   if not content and not body.get('excel') and body.get('useTemplate',True):
    names=[('明确活动目标、受众与方案',0,21),('制定活动预算与执行流程',0,18),('确认人员分工与嘉宾邀请',1,14),('预订场地与对接供应商',2,14),('制作宣传海报与准备物料',2,10),('发布宣传与收集报名',3,7),('确认到场名单与发送提醒',3,2),('设备检查、彩排与应急预案',4,1),('布置场地与签到接待',5,0),('活动流程执行与摄影记录',5,0),('费用结算与资料归档',6,-2),('收集反馈与效果复盘',6,-3)]
    state['tasks']=[dict(id=secrets.token_hex(16),title=name,phase=phases[phase],owner='',priority='高' if phase in [0,4,5] else '中',status=0,startDate='',dueDate=(end-datetime.timedelta(days=offset)).isoformat(),description='',acceptance='',subtasks=[],links='',blocked='') for name,phase,offset in names]
   else:
    for task in state['tasks']:
     task['status']={1:0,2:1,3:2,4:3}[task['status']];task['phase']='方案策划'
  if kind=='daily':
   for task in state['tasks']:
    task['status']={1:0,2:1,3:1,4:2}[task['status']];task['phase']='日常运营';task['dueDate']='' if content else task['dueDate']
  for metadata_field in ['boardOwner','requirementSource','rewardAmount']:
   value=body.get(metadata_field,'')
   if not isinstance(value,str) or len(value)>200:return handler.reply({'error':'请检查看板责任人、需求来源与奖励金'},400)
   state[metadata_field]=value.strip()
  if state['rewardAmount'] and not re.fullmatch(r'\d{1,9}(?:\.\d{1,2})?',state['rewardAmount']):return handler.reply({'error':'奖励金须为非负金额，最多两位小数'},400)
  stamp=datetime.datetime.now().isoformat();url=('/daily' if kind=='daily' else '/event' if kind=='event' else '/project' if kind=='project' else '/board')+'#board='+board+'&key='+key
  db.execute('INSERT INTO boards VALUES (?,?,?,1,?)',(board,hashlib.sha256(key.encode()).hexdigest(),json.dumps(state,ensure_ascii=False),stamp));db.execute('INSERT INTO center_boards (id,center_id,title,kind,url,archived,external,created_at) VALUES (?,?,?,?,?,0,0,?)',(board,identifier,title,kind,url,stamp));db.commit();return handler.reply({'id':board,'url':url},201)

_live_cache=None
_live_at=0
def live_progress():
 import time,urllib.request,urllib.parse
 global _live_cache,_live_at
 if _live_cache is not None and time.time()-_live_at<10:return _live_cache
 parts=urllib.parse.parse_qs(urllib.parse.urlparse(EXISTING).fragment)
 request=urllib.request.Request(EXISTING.split('#')[0].rstrip('/')+'/api/boards/'+parts['board'][0],headers={'Authorization':'Bearer '+parts['key'][0]})
 try:
  with urllib.request.urlopen(request,timeout=5) as response:_live_cache=json.load(response)['state'];_live_at=time.time()
 except Exception:
  if _live_cache is None:raise
 return _live_cache
