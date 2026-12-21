const $=s=>document.querySelector(s), show=(s,v=true)=>$(s).hidden=!v;
const message=text=>$('#message').textContent=text;
const pause=()=>new Promise(resolve=>setTimeout(resolve,750));
const id=()=>crypto.randomUUID();
let csrf='',revision=0,webRevision=1,mode='',next=0;
function action(fn){return async e=>{
 e?.preventDefault();const button=e?.currentTarget;if(button)button.disabled=true;
 message('Working…');
 try{await fn()}catch(err){message(err.message)}finally{if(button)button.disabled=false}
}}
async function api(route,body){
 const options=body?{method:'POST',headers:{'Content-Type':'application/json','X-CSRF-Token':csrf},body:JSON.stringify(body)}:{};
 const r=await fetch('/admin/api/v1/'+route,options),d=await r.json();
 if(!r.ok)throw Error((d.error?.message||'Request failed')+(d.error?.code==='CORE_UNAVAILABLE'?' · Check the Core system service.':''));
 return d;
}
function fields(section,data){
 const el=$('#'+section);el.replaceChildren();
 for(let [k,v] of Object.entries(data)){
  let label=document.createElement('label'),i=document.createElement('input');
  label.textContent=k.replaceAll('_',' ');i.name=k;
  i.type=typeof v==='number'?'number':/password|confirm|setup_code/.test(k)?'password':'text';
  i.value=v??'';i.autocomplete='off';
  if(k==='advertised_stratum_endpoint')i.placeholder='miner.lan:3333';
  if(k==='password')i.placeholder=mode==='full'?'Leave empty to retain':'Required';
  if(k==='confirm')i.placeholder='Repeat password (12–256 characters)';
  label.append(i);el.append(label)
 }
}
function values(section){
 return Object.fromEntries([...document.querySelectorAll('#'+section+' input')].map(i=>[i.name,i.type==='number'?Number(i.value):i.value]))
}
const profiles={mainnet:[8332,3333],testnet4:[28332,3334],scalenet:[38332,3335],chipnet:[48332,3336],regtest:[18443,3337]};
$('#network').onchange=()=>{const [rpc,stratum]=profiles[$('#network').value];$('#rpc [name=port]').value=rpc;$('#stratum [name=port]').value=stratum};
function editor(c={},web={}){
 $('#network').value=c.network||'mainnet';
 fields('adminFields',{setup_code:'',username:'admin',password:'',confirm:''});
 fields('rpc',{host:'127.0.0.1',port:8332,username:'',password:'',timeout_s:3,...c.rpc});
 fields('stratum',c.stratum||{host:'0.0.0.0',port:3333,max_miners:20,initial_difficulty:4096,min_difficulty:1024});
 fields('jobs',c.jobs||{tip_poll_s:1,template_refresh_s:20,keepalive_s:30,tip_stale_s:10,template_stale_s:120,max_jobs_per_connection:8});
 fields('web',{public_host:'0.0.0.0',public_port:8000,advertised_stratum_endpoint:'',...web});
 show('#identity',mode==='setup');show('#webCard',mode!=='resume');show('#apply',mode==='full');show('#webApply',mode==='full');show('#test',mode!=='resume');
 show('#complete',mode!=='full');show('#settings');
 if(mode==='resume')$('#complete').textContent='Retry with these node settings';
}
function config(){
 const rpc=values('rpc');if(!rpc.password&&mode==='full')delete rpc.password;
 return {network:$('#network').value,rpc,stratum:values('stratum'),jobs:values('jobs')}
}
function webconfig(){let c=values('web');c.advertised_stratum_endpoint||=null;return c}
async function session(){const s=await api('session');csrf=s.csrf_token;return s.scope}
async function finish(){
 for(let i=0;i<120;i++){
  let op=await api('setup/resume',{});
  if(op.state==='READY'){
   message('Finalizing dashboard…');show('#settings',false);
   await api('login',credentials);await session();
   const status=await poll(op.web_operation);
   const web=await api('settings/web'),core=await api('settings/core');
   $('#dashboard').href='http://'+(web.public_host==='0.0.0.0'?'127.0.0.1':web.public_host)+':'+web.public_port;
   $('#done p').textContent='Admin · '+location.origin+' · Miner · stratum+tcp://'+(web.advertised_stratum_endpoint||'YOUR_HOST:'+core.config.stratum.port)+' · Username <BCH address>.worker · Password x';
   show('#done');message('');if(status.state!=='SUCCEEDED')message('Core configured. Check public port settings.');
   credentials=null;return;
  }
  if(!['QUEUED','RUNNING'].includes(op.state)){mode='resume';editor();message((op.error?.code||op.state)+' · Correct the settings and retry.');return}
  message('Preparing mining service · '+op.state);await pause()
 }
 message('Still pending. Sign in to resume.')
}
let credentials;
$('#login').onsubmit=action(async()=>{
 credentials=Object.fromEntries(new FormData($('#login')));
 await api('login',credentials);
 if(await session()==='FULL')location.href='/admin/overview';
 else{show('#login',false);await finish()}
});
$('#test').onclick=action(async()=>{
 const data=mode==='setup'?await api('setup/test',{setup_code:values('adminFields').setup_code,core_config:config()}):await api('settings/core/test',{candidate_config:config()});
 message(data.chain+(data.synced?' · Template ready':' · Waiting for synchronization'));
});
$('#complete').onclick=action(async()=>{
 if(mode==='setup'){
  const {setup_code,username,password,confirm}=values('adminFields');
  if(password!==confirm||password.length<12)throw Error('Use matching passwords of at least 12 characters.');
  credentials={username,password};
  try{await api('setup/complete',{setup_code,username,password,core_config:config(),web_config:webconfig(),request_id:id()})}
  catch(e){if((await api('setup/status')).state!=='PENDING')throw e}
  await api('login',credentials);await session();
 }else await api('setup/resume',{request_id:id(),core_config:config()});
 await finish()
});
async function poll(oid){
 for(let i=0;i<120;i++){
  const op=await api('operations/'+oid);message(oid+' · '+op.state+' '+(op.error?.code||''));
  if(!['QUEUED','RUNNING'].includes(op.state))return op;
  await pause()
 }
 throw Error('Polling timed out. Refresh to check status.')
}
async function change(route,data,rev=revision){
 const op=await api(route,{request_id:id(),expected_revision:rev,...data});
 await poll(op.operation_id);await load()
}
$('#apply').onclick=action(()=>change('settings/core/apply',{candidate_config:config()}));
$('#webApply').onclick=action(()=>change('settings/web/apply',{config:webconfig()},webRevision));
for(let b of document.querySelectorAll('[data-command]'))b.onclick=action(()=>change('engine/'+b.dataset.command,{}));
$('#logout').onclick=action(async()=>{await api('logout',{});location.href='/admin/login'});
$('#account').onsubmit=action(async()=>{await api('password',Object.fromEntries(new FormData($('#account'))));location.href='/admin/login'});
async function overview(){
 const {core,version,data_dir,public_ready}=await api('overview');
 $('#info').replaceChildren(...Object.entries({version,data_dir,public_ready,...core}).map(([k,v])=>{
  let row=document.createElement('div'),dt=document.createElement('dt'),dd=document.createElement('dd');
  dt.textContent=k.replaceAll('_',' ');dd.textContent=v??'—';row.append(dt,dd);return row;
 }));
}
async function load(){
 await overview();const web=await api('settings/web');webRevision=web.revision;delete web.revision;
 const d=await api('settings/core');revision=d.revision;delete d.config.rpc.password_set;
 editor(d.config,web);
 const workers=await api('workers');renderWorkers(workers)
}
function renderWorkers(r){$('#workers pre').textContent=r.items.map(i=>JSON.stringify(i)).join('\n')||'No connected miners';next=r.next_cursor;$('#more').disabled=!next}
$('#more').onclick=action(async()=>{renderWorkers(await api('workers?cursor='+next));message('')});
$('#reload').onclick=action(async()=>{const r=await api('logs?component='+$('#component').value+'&level='+$('#level').value);$('#logs pre').textContent=r.items.map(i=>Object.values(i).join(' · ')).join('\n')||'No matching entries';message('')});
action(async()=>{
 message('');
 const state=(await api('setup/status')).state;
 if(state==='UNINITIALIZED'){mode='setup';editor();return}
 if(location.pathname==='/admin/login'||state==='PENDING'){show('#login');message(state==='PENDING'?'Sign in to continue setup.':'');return}
 mode='full';await session();show('#overview');show('#extra');
 setInterval(()=>overview().catch(e=>message(e.message)),3000);
 await load()
})();
