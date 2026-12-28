"""Учебный стенд для одного компьютера. Слушает только 127.0.0.1."""
import os, json, argparse, webbrowser, time, sys, tempfile, secrets, socket, subprocess as sp
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import urllib.request as web
from threading import Thread, Lock
from contextlib import closing

HERE=Path(__file__).resolve().parents[1]
R=HERE/'runtime'
P=HERE
PG=R/'pgsql/bin'
HOST="127.0.0.1"
APP="http://127.0.0.1:53100"
KEY=secrets.token_urlsafe(28)
env={k:v for k,v in os.environ.items() if not k.startswith(('PG','PYTHON','GF_','SQL_','DATA_SOURCE_'))}
env.update(PYTHONIOENCODING="utf8",PYTHONUTF8='1',PGCONNECT_TIMEOUT='5')
sa=secrets.token_hex(24)
base=dict(PGHOST=HOST,PGPORT='55498',PGUSER='inventory_demo',PGPASSWORD=sa,PGDATABASE='inventory',PGCLIENTENCODING='UTF8',PSQL=str(PG/'psql.exe'))
users={u:secrets.token_hex(24) for u in ['director','it','branch1','branch2','branch3','etl','exporter']}
processes=[]
lock=Lock()
queries=json.loads((HERE/'database/results.json').read_text('utf-8-sig'))
get=web.build_opener(web.ProxyHandler({})).open
def note(s):print(s,flush=True)
def login(role):
    return {**base,'PGUSER':'ias_'+role,'PGPASSWORD':users[role]} if role else base
def call(*args,extras=None,source=None,expect=0,timeout=80):
    if args[0]==PG/'pg_ctl.exe':
        with open(tmp/'ctl.log','a',encoding='utf8') as log:
            rc=sp.run(list(map(str,args)),cwd=HERE,env=env,stdin=sp.DEVNULL,stdout=log,stderr=sp.STDOUT,creationflags=sp.CREATE_NO_WINDOW,timeout=100).returncode
        if rc:raise RuntimeError((tmp/'ctl.log').read_text(encoding='utf8',errors='replace')[-700:])
        return
    s=sp.run(list(map(str,args)),env={**env,**(extras or {})},cwd=HERE,creationflags=sp.CREATE_NO_WINDOW,
             stdin=sp.DEVNULL if source is None else None,input=source,capture_output=True,encoding='utf-8',errors='replace',timeout=timeout)
    if s.returncode!=expect:
        err=(s.stderr or s.stdout)[-1300:]
        for v in list(users.values())+[sa]:err=err.replace(v,'***')
        raise RuntimeError(str(Path(args[0]).name)+' '+str(s.returncode)+'\n'+err)
    return s.stdout.strip()
def pg(*args,role=None,source=None,extras=None):
    return call(PG/'psql.exe','-X','-qAtw','-v','ON_ERROR_STOP=1',*args,extras={**login(role),**(extras or {})},source=source)
def load(fail=False):
    started=time.perf_counter()
    call(sys.executable,'-B',P/'app/etl.py',*(['--fail-before-publish'] if fail else []),extras=login('etl'),expect=1 if fail else 0)
    value=pg('-c',"SELECT status FROM ops.runs ORDER BY load_id DESC LIMIT 1",role='it')
    if value!=('failed' if fail else 'ok'):raise RuntimeError('Проверка результата загрузки не пройдена.')
    return round(time.perf_counter()-started,3)
def read_query(i):
    # Пользовательский текст и SQL по сети не принимаются. Заранее заданные SELECT.
    q=queries[i]
    role={1:'etl',6:'branch2',7:'it'}.get(i,'director')
    text=q['sql'].split(';')[-2].strip()
    if not text.upper().startswith(('SELECT','WITH')) or '\\' in text:raise ValueError('Ожидался SELECT')
    data=pg('-f','-',role=role,source='BEGIN READ ONLY;\nSELECT coalesce(json_agg(r),\x27[]\x27) FROM (\n'+text+'\n) r;\nROLLBACK;')
    return [[row[col] for col in q['columns']] for row in json.loads(data)]
def fingerprint():
    return pg('-c',"""select row_to_json(s) from mart.fact_sales s order by work_day,branch_id,dish_id;
      select row_to_json(s) from mart.fact_stock s order by monday,branch_id,product_id;
      select row_to_json(s) from mart.loss_detail s order by writeoff_id;""",role='etl')

def current_tables():
    """Один снимок 14 таблиц учёта и двух фактов для экрана. Список фиксирован."""
    tables = ['branch','product','dish','ingredient','recipe','reason','ticket',
              'ticket_line','intake','writeoff','day_close','plan','stockout','stock_count']
    parts = {t: 'stock.'+t for t in tables}
    parts.update(stock='mart.fact_stock', sales='mart.fact_sales')
    commands=['BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;']
    for rel in parts.values():
        commands.append(f"SELECT coalesce(jsonb_agg(r),'[]') FROM (SELECT * FROM {rel} ORDER BY 1,2) r;")
    commands.append('ROLLBACK;')
    results=pg('-f','-',source='\n'.join(commands),role='etl').splitlines()
    if len(results)!=len(parts):raise ValueError('Неверное число результатов из базы')
    def cell(v):
        if v is None:return ''
        if v is True:return 't'
        if v is False:return 'f'
        return str(v)
    return {name:[{k:cell(v) for k,v in r.items()} for r in json.loads(line,parse_float=str)]
            for name,line in zip(parts,results)}

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*a):pass
    def answer(self,obj,code=200):
        if isinstance(obj,bytes):body=obj; mime="text/html; charset=utf-8"
        else:body=json.dumps(obj,ensure_ascii=False).encode('utf-8');mime='application/json; charset=utf-8'
        self.send_response(code)
        for k,v in [('Content-Type',mime),('Content-Length',str(len(body))),('Cache-Control','no-store'),('X-Frame-Options','DENY'),('Referrer-Policy','no-referrer'),('X-Content-Type-Options','nosniff')]:self.send_header(k,v)
        self.end_headers();self.wfile.write(body)
    def do_GET(self):
        if self.headers.get("Host")!=APP[7:]:return self.answer({},403)
        if self.path!='/':return self.answer({},404)
        page=(HERE/'DEMO.html').read_bytes().replace(b'__LOCAL_SESSION__',KEY.encode())
        self.answer(page.replace(b'/*APP_MODE*/false',b'true' if DB_ONLY else b'false'))
    def do_POST(self):
        if self.headers.get('Host')!=APP[7:] or self.headers.get('Origin')!=APP or self.headers.get('X-Session')!=KEY:return self.answer({},403)
        if not lock.acquire(False):return self.answer({'error':'Идёт другое действие. Повторите через несколько секунд.'},409)
        try:
            if self.path=='/snapshot':
                self.answer({'tables':current_tables(),'rows':read_query(7)})
            elif self.path in ['/sql/'+str(i) for i in range(len(queries))]:
                self.answer({'rows':read_query(int(self.path[-1]))})
            elif self.path in ('/etl/ok','/etl/failed'):
                before=fingerprint()
                elapsed=load(self.path.endswith('failed'))
                self.answer({'rows':read_query(7),'same':before==fingerprint(),'seconds':elapsed,'tables':current_tables()})
            else:self.answer({},404)
        except Exception as exc:
            note('Ошибка при проверке. '+str(exc)[:570])
            self.answer({'error':'Проверка не завершена. Подробности в окне запуска.'},500)
        finally:lock.release()

def start(*args,extra={},log='proc',cwd=None):
    with open(tmp/(log+'.txt'),'w') as f:
        x=sp.Popen(list(map(str,args)),stdin=sp.DEVNULL,stdout=f,stderr=sp.STDOUT,env={**env,**extra},cwd=cwd or tmp,creationflags=sp.CREATE_NO_WINDOW)
        processes.append((x,log));return x
def wait(url):
    t=time.monotonic()
    while time.monotonic()-t<100:
        for x,name in processes:
            if x.poll()!=None:
                details=(tmp/(name+'.txt')).read_text(encoding='utf8',errors='replace')[-650:]
                raise RuntimeError('Остановлена служба '+name+'\n'+details)
        try:
            with get(url,timeout=2) as res:
                if res.status==200:return
        except OSError:time.sleep(.4)
    raise RuntimeError('Истекло время ожидания '+url)
def gfstart(role,port):
    profile='it' if role=='it' else 'director'
    home=tmp/role
    for sub in ('data','logs','plugins'):(home/sub).mkdir(parents=True,exist_ok=True)
    for src in (P/'grafana/provisioning'/profile).rglob('*.*'):
        dest=home/'provisioning'/src.relative_to(P/'grafana/provisioning'/profile)
        dest.parent.mkdir(parents=True,exist_ok=True)
        dash=(P/'grafana/dashboards'/profile).as_posix()
        dest.write_text(src.read_text(encoding='utf-8-sig').replace('/var/lib/grafana/dashboards',json.dumps(dash,ensure_ascii=False)).replace('db:5432','127.0.0.1:55498').replace('http://prometheus:9090','http://127.0.0.1:59090'),encoding='utf-8')
    config={'GF_PATHS_DATA':str(home/'data'),'GF_PATHS_PLUGINS':str(home/'plugins'),'GF_PATHS_LOGS':str(home/'logs'),'GF_PATHS_PROVISIONING':str(home/'provisioning'),'GF_SECURITY_ADMIN_PASSWORD':secrets.token_hex(28),'GF_SECURITY_SECRET_KEY':secrets.token_hex(28),'GF_AUTH_ANONYMOUS_ENABLED':'true','GF_AUTH_ANONYMOUS_ORG_ROLE':'Viewer','GF_DEFAULT_LANGUAGE':'ru-RU','GF_USERS_DEFAULT_LANGUAGE':'ru-RU','GF_SERVER_HTTP_ADDR':HOST,'GF_SERVER_HTTP_PORT':str(port),'GF_ANALYTICS_REPORTING_ENABLED':'false','GF_ANALYTICS_CHECK_FOR_UPDATES':'false','GF_ANALYTICS_CHECK_FOR_PLUGIN_UPDATES':'false','GF_PLUGINS_PREINSTALL_DISABLED':'true','GF_PLUGINS_PREINSTALL':'','GF_USERS_ALLOW_SIGN_UP':'false','SQL_USER':'ias_'+role,'SQL_PASSWORD':users[role],'GF_AUTH_LOGIN_COOKIE_NAME':'ias_'+role}
    gf=R/'grafana'
    start(gf/'bin/grafana.exe','server','--homepath',gf,cwd=gf,extra=config,log=role)
def prepare():
    note('[2/4] Загружаем 810 записей и создаём отчёт...')
    call(PG/'createdb.exe','inventory',extras={**base,'PGDATABASE':'postgres'})
    for f in ([P/'sql/schema.sql']+sorted((P/'sql').glob('0[2-4]_*.sql'))+[P/'app/07_etl.sql',P/'grafana/08_access.sql',P/'deploy/09_monitor.sql']):
        pg('-f',f,extras={k.upper()+'_PASSWORD':v for k,v in users.items()})
    load()
    for i in range(7):
        if read_query(i)!=queries[i]['rows']:raise RuntimeError('Расхождение контрольной выборки '+str(i+1))
    if DB_ONLY:
        note('[3/4] Режим без Grafana. Доступны база и загрузка.')
        return
    note('[3/4] Подключаем Grafana и Prometheus...')
    cfg=tmp/'prom.yml';cfg.write_text((P/'deploy/prometheus.yml').read_text(encoding='utf-8-sig').replace('exporter:9187','127.0.0.1:59187').replace('15s','3s').replace('8s','2s'))
    start(R/'exporter/postgres_exporter.exe','--web.listen-address=127.0.0.1:59187',extra={'DATA_SOURCE_URI':'127.0.0.1:55498/inventory?sslmode=disable','DATA_SOURCE_USER':'ias_exporter','DATA_SOURCE_PASS':users['exporter']},log='exporter')
    start(R/'prometheus/prometheus.exe','--config.file='+str(cfg),'--web.listen-address=127.0.0.1:59090','--storage.tsdb.path='+str(tmp/'tsdb'),log='prom')
    for user,p in [('director',53030),('it',53031),('branch2',53032)]:gfstart(user,p)
    for p in (53030,53031,53032):wait(f'http://127.0.0.1:{p}/api/health')
    wait('http://127.0.0.1:59090/-/ready')
    wait('http://127.0.0.1:59187/metrics')
def main():
    global tmp,PG,DB_ONLY
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--test',action='store_true',help='Не открывать браузер')
    ap.add_argument('--offline',action='store_true',help='Открыть автономный HTML')
    ap.add_argument('--pg-bin',type=Path,help='Windows, свой PostgreSQL 16 и pandas, без Grafana')
    args=ap.parse_args()
    DB_ONLY=bool(args.pg_bin)
    if args.offline or not (DB_ONLY or (PG/'pg_ctl.exe').is_file()):
        note('Автономный режим. Для живой демонстрации на Windows используйте полный архив.')
        if not args.test:webbrowser.open((HERE/'DEMO.html').as_uri())
        return
    if os.name!='nt':raise ValueError('Для локальных служб требуется Windows x64. Другие системы — см. DOCKER.txt.')
    if DB_ONLY:
        PG=args.pg_bin.resolve()
        base['PSQL']=str(PG/'psql.exe')
    ports=(53100,55498) if DB_ONLY else (53100,53030,53031,53032,55498,59090,59187)
    for p in ports:
        with closing(socket.socket()) as sock:
            try:sock.bind((HOST,p))
            except OSError:raise RuntimeError('Порт '+str(p)+' занят. Проверьте, не запущена ли уже демонстрация.')
    with tempfile.TemporaryDirectory(dir=HERE,prefix='ias_show_',ignore_cleanup_errors=True) as folder:
        tmp=Path(folder)
        key=tmp/'secret';key.write_text(sa+'\n',encoding='ascii')
        note('[1/4] Готовим отдельную учебную базу PostgreSQL на этом компьютере...')
        call(PG/'initdb.exe','-D',tmp/'pg','-U',base['PGUSER'],'-E','UTF8','--locale=C','--auth=scram-sha-256','--pwfile='+str(key))
        note('База создана. Запуск PostgreSQL...')
        call(PG/'pg_ctl.exe','-D',tmp/'pg','-o','-h 127.0.0.1 -p 55498 -c shared_buffers=16MB -c max_connections=35','-l',tmp/'pg.log','-w','start')
        try:
            prepare()
            with ThreadingHTTPServer((HOST,53100),Handler) as server:
                thread=Thread(target=server.serve_forever,daemon=True);thread.start()
                note('[4/4] Стенд готов. Перейдите в браузер.\n\n    '+APP+'/\n\nОставьте это окно открытым на время показа.\nНажмите Enter здесь, чтобы остановить все службы стенда.')
                if not args.test:webbrowser.open(APP+'/')
                try:input()
                finally:
                    server.shutdown()
                    with lock:pass
        finally:
            note('Завершение работы стенда...')
            for x,_ in reversed(processes):
                if x.poll()==None:x.terminate()
            for x,_ in processes:
                try:x.wait(timeout=6)
                except sp.TimeoutExpired:x.kill()
            call(PG/'pg_ctl.exe','-D',tmp/'pg','-m','fast','-w','stop')
    note('Службы остановлены. Учебная база будет создана заново при следующем запуске.')
if __name__=='__main__':
    try:main()
    except KeyboardInterrupt:pass
    except Exception as exc:
        note('Ошибка запуска. Можно открыть DEMO.html без установки.\n'+str(exc))
        sys.exit(1)



