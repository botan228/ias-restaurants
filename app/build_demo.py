from pathlib import Path
import base64,csv,shutil,json
W=Path(__file__).resolve().parent/'web'
base=W.parents[1]
def read(p):return p.read_text(encoding="utf-8-sig")
def dat(p):
 with p.open(encoding='utf-8-sig')as f:
  rd=csv.DictReader(f);rows=list(rd);cols=rd.fieldnames
 return [cols,rows]
def png(p):return 'data:image/png;base64,'+base64.b64encode(p.read_bytes()).decode()
db=base/'database'
z={p.stem:dat(p) for p in (base/'data').glob('*.csv')}
data=dict(raw=z,sql=json.loads(read(db/'results.json')),stock=dat((base/'evidence/balance_week.csv'))[1],sales=dat((base/'evidence/fact_sales.csv'))[1])
d=base/'diagrams';d.mkdir(exist_ok=True)
data['fig']={}
for j in range(1,13):
 dest=d/(str(j).zfill(2)+'_'+['context','functions','recipes','orders','business','database','mart','operations','analytics','load','compare','deployment'][j-1]+'.png')
 data['fig'][j]=png(dest)
for k in ['director','branch','ops']:data['fig'][k]=png(base/'evidence'/(k+'.png'))
archi=base/'Archi'
data['archi']=json.loads(read(archi/'views.json'))
data['model']=base64.b64encode((archi/'IAS_Restaurants.archimate').read_bytes()).decode()
assert len(data['archi'])==7
for i in range(1,8):data['fig'][i+12]=png(archi/f'{i:02}.png')
assert sum(len(rows) for columns,rows in z.values())==810
assert len(data['sales'])==84 and len(data['stock'])==18
doc=read(W/'head.html').replace('__PAYLOAD__',json.dumps(data,ensure_ascii=False,separators=(',',':')).replace('</','<\\/'))+''.join(read(W/p)+'\n' for p in ('core.js','dash.js','views.js'))+'</script></body></html>'
(base/'DEMO.html').write_text(doc,encoding='utf-8')

print('bytes',len(doc),'tables',len(data['raw']))