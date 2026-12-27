from copy import deepcopy
MISSING=object()
def merge_board(base,mine,current):
 result=deepcopy(current);conflicts=[]
 def conflict(entity,identifier,field,b,m,t):
  conflicts.append(dict(entity=entity,id=identifier,field=field,base=None if b is MISSING else b,mine=None if m is MISSING else m,theirs=None if t is MISSING else t))
 def value(entity,identifier,field,b,m,t):
  if m==b:return deepcopy(t)
  if t==b or t==m:return deepcopy(m)
  conflict(entity,identifier,field,b,m,t);return deepcopy(t)
 for field in ['theme','live','cycle','ownerDirectory','approverDirectory','boardOwner','requirementSource','rewardAmount']:
  result[field]=value('board',None,field,base.get(field),mine.get(field),current.get(field))
 maps=[{t['id']:t for t in state['tasks']} for state in [base,mine,current]];bmap,mmap,tmap=maps;merged={}
 for identifier in dict.fromkeys([*tmap,*mmap]):
  b=bmap.get(identifier,MISSING);m=mmap.get(identifier,MISSING);t=tmap.get(identifier,MISSING)
  if b is MISSING:
   if m is MISSING:merged[identifier]=deepcopy(t)
   elif t is MISSING or t==m:merged[identifier]=deepcopy(m)
   else:conflict('task',identifier,'__task',b,m,t);merged[identifier]=deepcopy(t)
  elif m is MISSING:
   if t is not MISSING and t!=b:conflict('task',identifier,'__task',b,m,t);merged[identifier]=deepcopy(t)
  elif t is MISSING:
   if m!=b:conflict('task',identifier,'__task',b,m,t)
  else:
   out=deepcopy(t)
   for field in ['title','role','owner','approver','offset','priority','note','status']:
    v=value('task',identifier,field,b.get(field),m.get(field),t.get(field))
    if v is not None:out[field]=v
   merged[identifier]=out
 old_order=[t['id'] for t in base['tasks']];new_order=[t['id'] for t in mine['tasks']];remote_order=[t['id'] for t in current['tasks']]
 order=new_order if new_order!=old_order else remote_order
 result['tasks']=[merged[k] for k in dict.fromkeys(order+remote_order) if k in merged]
 # Session summaries are additive; concurrent users retain each other's records.
 old_logs={x['id']:x for x in base.get('activity',[])};logs={x['id']:deepcopy(x) for x in current.get('activity',[])}
 for log in mine.get('activity',[]):
  identifier=log['id'];old=old_logs.get(identifier)
  if old==log:continue
  if identifier not in logs:logs[identifier]=deepcopy(log);continue
  remote=logs[identifier]
  if remote==log:continue
  remote['count']=remote.get('count',1)+max(0,log.get('count',1)-(old or {}).get('count',0));remote['time']=max(remote['time'],log['time']);remote['startTime']=min(remote.get('startTime',remote['time']),log.get('startTime',log['time']));tasks={x['id']:x for x in remote.get('tasks',[])};tasks.update({x['id']:x for x in log.get('tasks',[])});remote['tasks']=list(tasks.values())
 result['activity']=sorted(logs.values(),key=lambda x:x['time'],reverse=True)
 return result,conflicts
