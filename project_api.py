import json,sqlite3,hashlib,re,copy,datetime
FIELDS=['note','title','owner','priority','startDate','dueDate','description','acceptance','subtasks','links','blocked','images','status']
from urllib.parse import urlsplit
def valid_project(state):
 if not isinstance(state,dict) or state.get('boardType')!='project' or not isinstance(state.get('theme'),str) or not 0<len(state['theme'])<=80:return False
 try:
  start=datetime.date.fromisoformat(state['startDate']);end=datetime.date.fromisoformat(state['endDate'])
  if start>end:return False
 except Exception:return False
 for key in ['requirementSource','boardOwner']:
  if not isinstance(state.get(key,''),str) or len(state.get(key,''))>200:return False
 amount=state.get('rewardAmount','')
 if not isinstance(amount,str) or amount and not re.fullmatch(r'\d{1,9}(?:\.\d{1,2})?',amount):return False
 if not isinstance(state.get('ownerDirectory'),list) or len(state['ownerDirectory'])>100 or any(not isinstance(n,str) or len(n)>20 for n in state['ownerDirectory']):return False
 if not isinstance(state.get('tasks'),list) or len(state['tasks'])>500:return False
 links=state.get('projectLinks',{})
 if not isinstance(links,dict) or not set(links)<= {'github','design','demo','admin'}:return False
 try:
  for value in links.values():
   if not isinstance(value,str) or len(value)>2048:return False
   u=urlsplit(value)
   if u.scheme not in ('http','https') or not u.hostname or u.username is not None or u.password is not None:return False
 except ValueError:return False
 ids=set()
 for t in state['tasks']:
  if not isinstance(t,dict) or not isinstance(t.get('id'),str) or t['id'] in ids or not isinstance(t.get('title'),str) or not t['title'].strip() or len(t['title'])>80:return False
  ids.add(t['id'])
  images=t.get('images',[])
  if not isinstance(images,list) or len(images)>3:return False
  if any(not isinstance(x,str) or not x.startswith('data:image/jpeg;base64,') or len(x)>150000 for x in images):return False
  if type(t.get('status')) is not int or not 0<=t['status']<=5:return False
  if not isinstance(t.get('note',''),str) or len(t.get('note',''))>5000:return False
  for key in ['owner','priority','description','acceptance','links','blocked']:
   if not isinstance(t.get(key),str) or len(t[key])>5000:return False
  try:
   a=datetime.date.fromisoformat(t['startDate']) if t.get('startDate') else None;b=datetime.date.fromisoformat(t['dueDate']) if t.get('dueDate') else None
   if a and b and a>b:return False
  except Exception:return False
  if not isinstance(t.get('subtasks'),list) or len(t['subtasks'])>100 or any(not isinstance(x,dict) or not isinstance(x.get('title'),str) or len(x['title'])>200 or type(x.get('done')) is not bool for x in t['subtasks']):return False
 return len(json.dumps(state))<2500000

def merge_project(base,mine,remote):
 result=copy.deepcopy(remote);conflicts=[]
 def merge_value(entity,identifier,field,b,m,r):
  if m==b:return copy.deepcopy(r)
  if r==b or r==m:return copy.deepcopy(m)
  conflicts.append({'entity':entity,'id':identifier,'field':field,'mine':m,'theirs':r});return copy.deepcopy(r)
 result['projectLinks']={}
 for key in ['github','design','demo','admin']:
  value=merge_value('project',None,key,base.get('projectLinks',{}).get(key),mine.get('projectLinks',{}).get(key),remote.get('projectLinks',{}).get(key))
  if value:result['projectLinks'][key]=value
 for key in ['theme','startDate','endDate','ownerDirectory','requirementSource','boardOwner','rewardAmount']:result[key]=merge_value('project',None,key,base.get(key,'' if key in ['boardOwner','requirementSource','rewardAmount'] else None),mine.get(key,'' if key in ['boardOwner','requirementSource','rewardAmount'] else None),remote.get(key,'' if key in ['boardOwner','requirementSource','rewardAmount'] else None))
 old={t['id']:t for t in base['tasks']};local={t['id']:t for t in mine['tasks']};current={t['id']:t for t in remote['tasks']};output={}
 for identifier in dict.fromkeys([*current,*local]):
  b=old.get(identifier);m=local.get(identifier);r=current.get(identifier)
  if b is None:
   if r is not None and m is not None and m!=r:conflicts.append({'entity':'task','id':identifier,'field':'task','mine':m,'theirs':r})
   output[identifier]=copy.deepcopy(r or m)
  elif m is None:
   if r is not None and r!=b:output[identifier]=r;conflicts.append({'entity':'task','id':identifier,'field':'task','mine':None,'theirs':r})
  elif r is None:
   if m!=b:conflicts.append({'entity':'task','id':identifier,'field':'task','mine':m,'theirs':None})
  else:
   task=copy.deepcopy(r)
   for field in FIELDS:
    if field=='note' and not any(field in x for x in (b,m,r)):continue
    task[field]=merge_value('task',identifier,field,b.get(field,[] if field=='images' else None),m.get(field,[] if field=='images' else None),r.get(field,[] if field=='images' else None))
   output[identifier]=task
 order=[t['id'] for t in mine['tasks']] if [t['id'] for t in mine['tasks']]!=[t['id'] for t in base['tasks']] else list(current)
 result['tasks']=[output[i] for i in dict.fromkeys(order+list(current)) if i in output]
 return result,conflicts

def project_api(handler,path,body):
 match=re.fullmatch(r'/api/projects/([a-f0-9]{32})',path)
 if not match:return handler.reply({'error':'项目不存在'},404)
 token=handler.headers.get('Authorization','').removeprefix('Bearer ')
 with sqlite3.connect(handler.db_path,timeout=15) as db:
  db.row_factory=sqlite3.Row
  if handler.command=='PUT':db.execute('BEGIN IMMEDIATE')
  row=db.execute('SELECT * FROM boards WHERE id=? AND token_hash=?',(match[1],hashlib.sha256(token.encode()).hexdigest())).fetchone()
  if not row:return handler.reply({'error':'项目链接无效'},403)
  current=json.loads(row['state_json'])
  if current.get('boardType')!='project':return handler.reply({'error':'此看板不是项目推进模板'},400)
  if handler.command=='GET':return handler.reply({'state':current,'revision':row['revision']})
  if handler.command!='PUT':return handler.reply({'error':'不支持的方法'},405)
  if not valid_project(body.get('state')) or not valid_project(body.get('baseState')):return handler.reply({'error':'请检查任务名称、日期和子任务内容'},400)
  merged,conflicts=merge_project(body['baseState'],body['state'],current)
  if not valid_project(merged):return handler.reply({'error':'合并后日期范围不符，请重新加载最新项目'},409)
  stamp=datetime.datetime.now().isoformat();db.execute('UPDATE boards SET state_json=?,revision=revision+1,updated_at=? WHERE id=?',(json.dumps(merged,ensure_ascii=False),stamp,match[1]));db.commit();return handler.reply({'state':merged,'revision':row['revision']+1,'conflicts':conflicts})
