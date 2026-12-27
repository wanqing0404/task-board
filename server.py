import hashlib,hmac,json,os,re,secrets,sqlite3
from merge import merge_board
from excel_import import parse_excel
from center_api import center_api,init_center
from project_api import project_api
from event_api import event_api
from daily_api import daily_api
from datetime import datetime,timezone
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
ROOT=Path(__file__).resolve().parent
DB=Path(os.environ.get('BOARD_DB','/var/lib/live-board/boards.sqlite'))
def now():return datetime.now(timezone.utc).isoformat()
def valid(s):
 if not isinstance(s,dict) or not isinstance(s.get('theme'),str) or not s['theme'].strip() or len(s['theme'])>100:return False
 if not isinstance(s.get('live'),str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}',s['live']):return False
 try:datetime.fromisoformat(s['live'])
 except ValueError:return False
 if type(s.get('cycle')) is not int or not 1<=s['cycle']<=365 or not isinstance(s.get('tasks'),list) or len(s['tasks'])>500:return False
 for field in ['boardOwner','requirementSource']:
  if s.get(field) is not None and (not isinstance(s[field],str) or len(s[field])>200):return False
 amount=s.get('rewardAmount')
 if amount is not None and (not isinstance(amount,str) or amount and not re.fullmatch(r'\d{1,9}(?:\.\d{1,2})?',amount)):return False
 directory=s.get('ownerDirectory')
 if directory is not None and (not isinstance(directory,list) or len(directory)>200 or any(not isinstance(n,str) or not n.strip() or len(n)>100 for n in directory) or len(set(directory))!=len(directory)):return False
 ids=set()
 for t in s['tasks']:
  if not isinstance(t,dict) or not isinstance(t.get('id'),str) or not t['id'] or len(t['id'])>80 or t['id'] in ids:return False
  ids.add(t['id'])
  if not isinstance(t.get('title'),str) or not t['title'].strip() or len(t['title'])>80 or t.get('role') not in ['运营','设计']:return False
  if type(t.get('status')) is not int or not 0<=t['status']<=3 or type(t.get('offset')) is not int or not 0<=t['offset']<s['cycle']:return False
  for key in ['owner','approver','note','priority']:
   if not isinstance(t.get(key),str) or len(t[key])>(5000 if key=='note' else 100):return False
 return len(json.dumps(s,ensure_ascii=False))<350000
class Handler(BaseHTTPRequestHandler):
 db_path=DB
 server_version='LiveBoard'
 def log_message(self,fmt,*args):pass
 def reply(self,data,status=200):
  body=json.dumps(data,ensure_ascii=False).encode();self.send_response(status);self.send_header('Content-Type','application/json; charset=utf-8');self.send_header('Content-Length',str(len(body)));self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff');self.end_headers();self.wfile.write(body)
 def do_HEAD(self):
  if self.path.split('?')[0]=='/':
   self.send_response(200);self.send_header('Content-Type','text/html; charset=utf-8');self.send_header('Content-Length',str((ROOT/'index.html').stat().st_size));self.end_headers()
  else:self.send_response(404);self.end_headers()
 def do_GET(self):
  if self.path.split('?')[0] in ['/', '/center', '/board', '/project', '/event', '/linked-live', '/daily']:
   body=(ROOT/('center.html' if self.path.split('?')[0]=='/center' else 'daily.html' if self.path.split('?')[0]=='/daily' else 'linked-live.html' if self.path.split('?')[0]=='/linked-live' else 'event.html' if self.path.split('?')[0]=='/event' else 'project.html' if self.path.split('?')[0]=='/project' else 'board.html' if self.path.split('?')[0]=='/board' else 'index.html')).read_bytes();self.send_response(200);self.send_header('Content-Type','text/html; charset=utf-8');self.send_header('Content-Length',str(len(body)));self.send_header('Cache-Control','no-store');self.send_header('Referrer-Policy','no-referrer');self.send_header('X-Content-Type-Options','nosniff');self.end_headers();self.wfile.write(body)
  elif self.path=='/health':self.reply({'status':'ok'})
  else:self.api()
 def do_POST(self):self.api()
 def do_PUT(self):self.api()
 def api(self):
  try:self.handle_api()
  except (BrokenPipeError,ConnectionResetError):pass
  except Exception:self.reply({'error':'服务暂时不可用，请稍后重试'},500)
 def handle_api(self):
  path=self.path.split('?')[0];body=None
  if self.command!='GET':
   origin=self.headers.get('Origin');allowed=os.environ.get('PUBLIC_ORIGIN','http://127.0.0.1:8792')
   if origin and origin!=allowed:return self.reply({'error':'不允许跨站写入'},403)
   if 'application/json' not in self.headers.get('Content-Type',''):return self.reply({'error':'请求格式错误'},415)
   try:length=int(self.headers.get('Content-Length','0'))
   except ValueError:return self.reply({'error':'请求格式错误'},400)
   if not 0<length<=7500000:return self.reply({'error':'请求内容过大或为空'},413)
   try:body=json.loads(self.rfile.read(length))
   except (ValueError,UnicodeError):return self.reply({'error':'请求格式错误'},400)
   if not isinstance(body,dict):return self.reply({'error':'请求格式错误'},400)
  if path.startswith('/api/daily/'):return daily_api(self,path,body)
  if path.startswith('/api/events/'):return event_api(self,path,body)
  if path.startswith('/api/projects/'):return project_api(self,path,body)
  if path.startswith('/api/centers'):return center_api(self,path,body)
  with sqlite3.connect(DB,timeout=15) as db:
   db.row_factory=sqlite3.Row
   if path=='/api/boards' and self.command=='POST':
    if not valid(body.get('state')):return self.reply({'error':'看板内容不完整或格式错误'},400)
    identifier=secrets.token_hex(16);token=secrets.token_hex(32);stamp=now();db.execute('INSERT INTO boards (id,token_hash,state_json,revision,updated_at) VALUES (?,?,?,1,?)',(identifier,hashlib.sha256(token.encode()).hexdigest(),json.dumps(body['state'],ensure_ascii=False),stamp));db.commit();return self.reply({'id':identifier,'token':token,'state':body['state'],'revision':1,'updatedAt':stamp},201)
   child_request=path.endswith('/children')
   if child_request:path=path[:-9]
   import_request=path.endswith('/import-excel')
   if import_request:path=path[:-13]
   match=re.fullmatch(r'/api/boards/([a-f0-9]{32})',path)
   if not match:return self.reply({'error':'没有此接口'},404)
   auth=self.headers.get('Authorization','');token=auth.removeprefix('Bearer ')
   if not re.fullmatch('[a-f0-9]{64}',token):return self.reply({'error':'分享链接无效或不完整'},401)
   if self.command=='PUT':db.execute('BEGIN IMMEDIATE')
   identifier=match[1];digest=hashlib.sha256(token.encode()).hexdigest();row=db.execute('SELECT state_json,revision,updated_at FROM boards WHERE id=? AND token_hash=?',(identifier,digest)).fetchone()
   if not row:return self.reply({'error':'分享链接无效或看板不存在'},404)
   if child_request:
    if self.command!='POST':return self.reply({'error':'不支持的方法'},405)
    if not valid(body.get('state')):return self.reply({'error':'看板内容不完整或格式错误'},400)
    centers=[r[0] for r in db.execute('SELECT DISTINCT center_id FROM center_boards WHERE (id=? OR (external=1 AND url LIKE ?)) AND center_id=? AND deleted_at IS NULL',(identifier,'%#board='+identifier+'&%',body.get('centerId','')))]
    if not centers:return self.reply({'error':'当前看板尚未关联任务中心，请先在任务中心创建看板'},400)
    new_id=secrets.token_hex(16);new_token=secrets.token_hex(32);stamp=now();next_state=body['state']
    db.execute('INSERT INTO boards (id,token_hash,state_json,revision,updated_at) VALUES (?,?,?,1,?)',(new_id,hashlib.sha256(new_token.encode()).hexdigest(),json.dumps(next_state,ensure_ascii=False),stamp))
    url='/board#board='+new_id+'&key='+new_token
    for center_id in centers:
     db.execute('INSERT INTO center_boards (id,center_id,title,kind,url,archived,external,created_at) VALUES (?,?,?,?,?,0,0,?)',(new_id,center_id,next_state['theme'],'live',url,stamp))
    db.commit()
    return self.reply({'id':new_id,'token':new_token,'state':next_state,'revision':1,'updatedAt':stamp},201)
   if import_request:
    if self.command!='POST':return self.reply({'error':'不支持的方法'},405)
    try:return self.reply(parse_excel(body))
    except (ValueError,KeyError,TypeError) as e:return self.reply({'error':str(e)},400)
    except Exception:return self.reply({'error':'无法读取表格，请确认是有效的xlsx或CSV文件'},400)
   if self.command=='GET':return self.reply({'state':json.loads(row['state_json']),'revision':row['revision'],'updatedAt':row['updated_at']})
   if self.command!='PUT':return self.reply({'error':'不支持的方法'},405)
   if not valid(body.get('state')) or type(body.get('revision')) is not int:return self.reply({'error':'看板内容不完整或格式错误'},400)
   current=json.loads(row['state_json']);conflicts=[]
   if body.get('baseState') is not None:
    if not valid(body['baseState']):return self.reply({'error':'编辑基准数据格式错误'},400)
    merged,conflicts=merge_board(body['baseState'],body['state'],current)
    if not valid(merged):return self.reply({'error':'排期与任务日期同时变化，请加载最新排期后重试','state':current,'revision':row['revision']},409)
   elif body['revision']!=row['revision']:
    return self.reply({'error':'其他人已更新看板，请加载最新版本','state':current,'revision':row['revision']},409)
   else:merged=body['state']
   previous={t['id']:t for t in current['tasks']}
   for task in merged['tasks']:
    before=previous.get(task['id'],{})
    if task['status']==2:
     if before.get('status')!=2:task['reviewEnteredAt']=now()
     elif before.get('reviewEnteredAt'):task['reviewEnteredAt']=before['reviewEnteredAt']
     else:task.pop('reviewEnteredAt',None)
    else:task.pop('reviewEnteredAt',None)
   stamp=now();db.execute('UPDATE boards SET state_json=?,revision=revision+1,updated_at=? WHERE id=? AND token_hash=?',(json.dumps(merged,ensure_ascii=False),stamp,identifier,digest));db.commit()
   return self.reply({'state':merged,'conflicts':conflicts,'revision':row['revision']+1,'updatedAt':stamp})
if __name__=='__main__':
 DB.parent.mkdir(parents=True,exist_ok=True)
 with sqlite3.connect(DB) as db:
  db.execute('PRAGMA journal_mode=WAL');db.executescript((ROOT/'schema.sql').read_text());init_center(db)
 ThreadingHTTPServer(('127.0.0.1',int(os.environ.get('PORT','8792'))),Handler).serve_forever()
