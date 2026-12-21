const $=s=>document.querySelector(s);
const num=n=>n==null?'—':n.toLocaleString(undefined,{maximumSignificantDigits:6});
function rate(n,warm){
 if(n==null)return '—';
 let i=0;while(n>=1000&&i<6){n/=1000;i++}
 return num(n)+' '+['','k','M','G','T','P','E'][i]+'H/s'+(warm?' · warming up':'');
}
function metrics(el,d,pool){
 let values=[['Hashrate · 5 min',rate(d.hashrate_5m_hps,d.warming_up)],['Hashrate · 1 hour',rate(d.hashrate_1h_hps,d.warming_up)],['Active workers',num(d.active_workers)],['Connections',num(d.active_connections)],['Accepted shares',num(d.accepted_count)],['Rejected shares',num(d.rejected_count)],['All-time best difficulty',num(d.best_difficulty)],['Blocks found',num(d.blocks_found)]];
 if(pool)values.push(['Active chain',num(d.active_chain_blocks)],['Orphaned',num(d.orphaned_blocks)],['Height',num(d.height)],['Network difficulty',num(d.network_difficulty)]);
 el.replaceChildren(...values.map(([label,value])=>{
  let box=document.createElement('div'), title=document.createElement('span'), n=document.createElement('strong');
  box.className='metric';title.className='metric-label';title.textContent=label;n.textContent=value;box.append(title,n);return box;
 }));
}
async function read(url){const r=await fetch(url);const data=await r.json();if(!r.ok)throw Error(data.error?.message||'Service unavailable');return data}
const addr=decodeURIComponent(location.pathname.split('/')[2]||'');
$('#address').value=addr;
$('#lookup').onsubmit=e=>{e.preventDefault();location.href='/address/'+encodeURIComponent($('#address').value.trim())};
let cursor='',next='',busy=false;
$('#next').onclick=()=>{cursor=next;refresh()};
$('#first').onclick=()=>{cursor='';refresh()};
async function refresh(){
 if(busy)return;busy=true;
 try{
  const d=await read('/api/v1/pool');
  $('#state').textContent=d.state.replaceAll('_',' ');
  $('#state').className='state '+(d.stale?'error':d.state.toLowerCase());
  $('#updated').textContent=(d.network||'No network')+' · '+(d.stale?'Last snapshot · ':'Updated · ')+new Date(d.generated_at).toLocaleString();
  $('#endpoint').textContent=d.stratum_endpoint||(d.stratum_port?'Use your server LAN address on port '+d.stratum_port:'Waiting for configuration');
  metrics($('#pool'),d,true);
  $('#message').textContent='';
  if(!addr)return;
  const a=await read('/api/v1/address/'+encodeURIComponent(addr)+'?cursor='+encodeURIComponent(cursor));
  $('#account').hidden=!a.found;
  if(!a.found){$('#message').textContent='No mining activity for this address. Check the username on your miner.';return}
  $('#title').textContent=a.canonical_address;
  metrics($('#totals'),a,false);
  $('tbody').replaceChildren(...a.workers.map(w=>{
    let row=document.createElement('tr');
    for(let v of [w.name||'Default',w.online?'Online':'Offline',w.active_connections,w.online&&!w.hashrate_5m_hps?'Awaiting shares':rate(w.hashrate_5m_hps,w.warming_up),rate(w.hashrate_1h_hps,false),w.accepted_count,w.rejected_count,num(w.best_difficulty),w.last_share_at?new Date(w.last_share_at).toLocaleString():'—'])row.insertCell().textContent=v;
    return row;
  }));
  next=a.next_cursor;$('#next').disabled=!next;$('#first').disabled=!cursor;
 }catch(e){$('#account').hidden=true;$('#message').textContent=e.message;if(e instanceof TypeError||e instanceof SyntaxError){$('#state').textContent='OFFLINE';$('#pool').replaceChildren()}}
 finally{busy=false}
}
refresh();setInterval(refresh,2000);
