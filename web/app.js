import {icon} from './icons.js';
import {openReview,renderSources,renderActivity,openAccount} from './operations.js';
const $=s=>document.querySelector(s);
const html=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const currency=n=>new Intl.NumberFormat('en-IN',{style:'currency',currency:'INR',minimumFractionDigits:n%100?2:0,maximumFractionDigits:2}).format(n/100);
const initial=s=>String(s||'ZV').trim().split(/\s+/).slice(0,2).map(x=>x[0]).join('').toUpperCase();
const fmt=d=>new Intl.DateTimeFormat('en-IN',{weekday:'long',day:'numeric',month:'long',year:'numeric'}).format(new Date(d+'T12:00:00'));
const pages={overview:'Overview',queue:'Follow-up queue',sources:'Data sources',activity:'Activity log'};
const groups={review:'To review',approved:'Approved',completed_today:'Completed',upcoming:'Upcoming',denied:'Denied',failed:'Failed',exceptions:'Exceptions',delivery_holds:'Delivery holds'};
let token='',session=null,data=null,tab='review',search='',index=0,picked=new Map(),renderId=0,toastTimer;
let page=location.hash.slice(1) in pages?location.hash.slice(1):'overview';
const main=$('#main');
function notify(message){$('#toast').textContent=message;clearTimeout(toastTimer);toastTimer=setTimeout(()=>$('#toast').textContent='',4600)}
async function request(path, options={}){
    const headers=new Headers(options.headers||{});
    if(token)headers.set('Authorization','Bearer '+token);
    if(options.body && !(options.body instanceof FormData))headers.set('Content-Type','application/json');
    const res=await fetch(path,{...options,headers,cache:'no-store'});
    const json=await res.json().catch(()=>({}));
    if(!res.ok){const error=new Error(typeof json.detail==='string'?json.detail:'Request failed ('+res.status+').');error.status=res.status;throw error}
    return json;
}
async function connect(value){
    const previous=token;
    token=value;
    try{session=await request('/workspace/session')}catch(e){token=previous;throw e}
    if(!session.demo)sessionStorage.setItem('zv-session',token);
    if(!session.roles.includes('review'))page='sources';
    await refresh();
}
function disconnect(){token='';session=null;data=null;picked.clear();sessionStorage.removeItem('zv-session');refresh()}
const ctx={request,notify,connect,disconnect,refresh,selectPage,get demo(){return !!session?.demo},get user(){return session?.user},get roles(){return session?.roles||[]}};
function closeNav(){document.body.classList.remove('nav-open');$('#menu').setAttribute('aria-expanded','false');$('#scrim').hidden=true}
function selectPage(next){
    if(!(next in pages))return;
    closeNav();page=next;history.replaceState(null,'','#'+page);search='';index=0;picked.clear();
    refresh();window.scrollTo({top:0});
}
function bindShell(){
    document.querySelectorAll('i[data-icon]').forEach(e=>e.innerHTML=icon(e.dataset.icon));
    $('#account').onclick=()=>openAccount(ctx);
    $('#reload').onclick=()=>refresh(true);
    $('#menu').onclick=()=>{document.body.classList.add('nav-open');$('#menu').setAttribute('aria-expanded','true');$('#scrim').hidden=false};
    $('#scrim').onclick=closeNav;
    document.addEventListener('keydown',e=>{if(e.key==='Escape')closeNav()});
    window.addEventListener('hashchange',()=>selectPage(location.hash.slice(1) in pages?location.hash.slice(1):'overview'));
}
function shell(){
    $('#breadcrumb').textContent=pages[page];document.title=pages[page]+' | ZV Steels';
    $('#navigation').innerHTML=Object.entries(pages).filter(([key])=>!session||session.roles.includes('review')||key==='sources').map(([key,label])=>'<button data-page="'+key+'" '+(key===page?'aria-current="page"':'')+'>'+icon(key)+label+(key==='queue'&&data?.review.length?'<span class="nav-count">'+data.review.length+'</span>':'')+'</button>').join('');
    $('#navigation').querySelectorAll('button').forEach(b=>b.onclick=()=>selectPage(b.dataset.page));
    $('#account-name').textContent=session?.user||'Connect account';$('#initials').textContent=initial(session?.user);
    $('#environment').textContent=session?.demo?'Demo workspace':session?'Team workspace':'Local workspace';
    $('#side-mode').textContent=session?.delivery==='live'?'Live delivery':'Preview mode';
    $('#side-mode-note').textContent=session?.delivery==='live'?'Approved mail enabled':'Email delivery paused';
}
function signIn(){
    main.innerHTML='<section class="hero"><div><h1>Credit control workspace</h1><p>Connect your account to access collections and customer statements.</p><button class="action" id="sign-in">Connect account</button></div></section>';
    $('#sign-in').onclick=()=>openAccount(ctx);
}
async function refresh(manual=false){
    const id=++renderId;
    shell();main.setAttribute('aria-busy','true');
    try{
        if(!session){signIn();return}
        if(page==='activity'||page==='sources'){
            const mount=document.createElement('div');main.replaceChildren(mount);
            await (page==='activity'?renderActivity:renderSources)(mount,ctx);
        }else{
            const result=await request('/workspace/overview');
            if(id!==renderId)return;
            data=result;shell();draw();
        }
        if(manual&&id===renderId)notify('Workspace refreshed.');
    }catch(e){
        if(id!==renderId)return;
        if(e.status===401){disconnect();notify('Reconnect your workspace account.');return}
        main.innerHTML='<section class="entry"><h2>Workspace unavailable</h2><p>'+html(e.message)+'</p><button class="tool" id="again">Try again</button></section>';
        $('#again').onclick=()=>refresh();
    }finally{if(id===renderId)main.setAttribute('aria-busy','false')}
}
function card(i,label,value,detail){
    return '<article class="metric"><div class="metric-top"><span class="metric-icon m'+i+'">'+icon(['wallet','clock','mail','done'][i])+'</span>'+label+'</div><strong>'+html(value)+'</strong><small>'+html(detail)+'</small></article>';
}
function draw(){
    const p=data.portfolio,ready=data.fresh;
    const view=page==='overview';
    const hero='<section class="hero"><div><div class="hero-date">'+icon('calendar')+html(fmt(data.business_date))+'</div><h1>Collections overview</h1><p>'+(!ready?'A current source snapshot is needed for today’s follow-ups.':data.review.length+' customer'+(data.review.length===1?' is':'s are')+' ready for follow-up today.')+'</p><button id="review-queue" class="action">'+icon('queue')+'Review follow-ups</button></div></section>';
    const stats='<div class="section-head"><h2>Portfolio snapshot</h2><span>Indian rupees · INR</span></div><section class="stats">'+
        card(0,'Total outstanding',ready?currency(p.total):'—',ready?p.open_invoices+' open invoices':'Awaiting current snapshot')+
        card(1,'Overdue balance',ready?currency(p.overdue):'—',ready?p.overdue_invoices+' overdue invoices':'Awaiting current snapshot')+
        card(2,'Awaiting review',ready?data.review.length:'—','Customer statements')+
        card(3,'Completed today',data.completed_today.length,'Confirmed follow-ups')+'</section>';
    main.innerHTML=(view?hero+stats:'<header class="page-heading"><h1>Follow-up queue</h1><p>Review statements and manage customer follow-ups.</p></header>')+
        (!ready?'<div class="banner">Sending is on hold. '+html(data.source?.detail||'Import today’s complete snapshot in Data sources.')+'</div>':'')+
        '<section class="queue"><div class="queue-header"><div><h2>'+(view?'Follow-up queue':'Customer statements')+'</h2><p>One statement per customer and issuing company.</p></div><label class="search">'+icon('search')+'<input id="search" type="search" placeholder="Search customers" aria-label="Search customers"></label></div><div class="tabs" id="tabs" aria-label="Follow-up status"></div><div id="rows"></div></section>';
    if(view)$('#review-queue').onclick=()=>{tab='review';selectPage('queue')};
    $('#search').value=search;$('#search').oninput=e=>{search=e.target.value;index=0;picked.clear();drawRows()};
    const sections=Object.keys(groups).filter(k=>['review','approved','completed_today','upcoming'].includes(k)||data[k].length||k===tab);
    $('#tabs').innerHTML=sections.map(k=>'<button class="tab '+(tab===k?'active':'')+'" aria-pressed="'+(tab===k)+'" data-tab="'+k+'">'+groups[k]+' <span>'+data[k].length+'</span></button>').join('');
    $('#tabs').querySelectorAll('button').forEach(b=>b.onclick=()=>{tab=b.dataset.tab;index=0;picked.clear();draw()});
    drawRows();
}
function drawRows(){
    const filtered=data[tab].filter(r=>[r.name,r.company,r.client_id].join(' ').toLowerCase().includes(search.trim().toLowerCase()));
    const size=page==='overview'?5:12;
    index=Math.min(index,Math.max(0,Math.ceil(filtered.length/size)-1));
    const slice=filtered.slice(index*size,(index+1)*size), check=tab==='review';
    for(const [id,digest] of picked)if(!filtered.some(r=>r.id===id&&r.digest===digest))picked.delete(id);
    let out=picked.size?'<div class="batch"><b>'+picked.size+' selected</b><button class="action primary" id="bulk">Approve selected</button></div>':'';
    out+='<div class="grid-scroll"><table class="data-table"><thead><tr>'+(check?'<th><input id="all" type="checkbox" aria-label="Select this page"></th>':'')+'<th>Customer</th><th>Invoices</th><th class="numeric">Outstanding</th><th>'+(tab==='upcoming'?'Next follow-up':'Status')+'</th><th><span aria-label="Statement actions"></span></th></tr></thead><tbody>';
    for(const [i,r] of slice.entries()){
        const color=(r.name||'').split('').reduce((n,c)=>n+c.charCodeAt(0),0)%5;
        const status=r.state==='called'?'Call recorded':r.state==='sent'?'Email accepted':groups[tab];
        out+='<tr>'+(check?'<td><input class="pick" data-i="'+i+'" type="checkbox" aria-label="Select '+html(r.name)+'" '+(picked.has(r.id)?'checked':'')+'></td>':'')+
            '<td><div class="customer"><span class="monogram color'+color+'">'+html(initial(r.name))+'</span><div><b>'+html(r.name||r.client_id)+'</b><small>'+html(r.client_id||r.company)+'</small></div></div></td><td>'+html(r.invoices??'—')+'</td><td class="numeric"><b>'+html(r.total_paise!=null?currency(r.total_paise):'—')+'</b></td><td>'+(tab==='upcoming'?html(r.next_followup):'<span class="tag '+tab+'">'+html(status)+'</span>')+'</td><td>'+(r.id?'<button class="table-action" data-open="'+i+'">'+(tab==='review'?'Review':'View')+'</button>':'')+'</td></tr>';
    }
    out+='</tbody></table></div>'+(!slice.length?'<div class="empty">'+(search?'No matching customers.':'No customers in this queue.')+'</div>':'')+
        '<div class="table-foot"><span>'+(!filtered.length?'0 customers':(index*size+1)+'–'+Math.min(filtered.length,(index+1)*size)+' of '+filtered.length+' customers')+'</span><div class="actions"><button class="tool" id="prev" '+(index===0?'disabled':'')+'>Previous</button><button class="tool" id="next" '+((index+1)*size>=filtered.length?'disabled':'')+'>Next</button></div></div>';
    $('#rows').innerHTML=out;
    $('#prev').onclick=()=>{index--;drawRows()};$('#next').onclick=()=>{index++;drawRows()};
    const all=$('#all');
    if(all){all.disabled=!slice.length;const count=slice.filter(r=>picked.has(r.id)).length;all.checked=count>0&&count===slice.length;all.indeterminate=count>0&&count<slice.length;all.onchange=()=>{slice.forEach(r=>all.checked?picked.set(r.id,r.digest):picked.delete(r.id));drawRows()}}
    document.querySelectorAll('.pick').forEach(b=>b.onchange=()=>{const r=slice[Number(b.dataset.i)];b.checked?picked.set(r.id,r.digest):picked.delete(r.id);drawRows()});
    document.querySelectorAll('[data-open]').forEach(b=>b.onclick=()=>Promise.resolve(openReview(slice[Number(b.dataset.open)],tab,ctx)).catch(e=>notify(e.message)));
    if($('#bulk'))$('#bulk').onclick=confirmBatch;
}
function confirmBatch(){
    const votes=[...picked].map(([id,digest])=>({id,digest,action:'approve'}));
    const d=document.createElement('dialog');d.className='batch-dialog';
    d.innerHTML='<h2>Approve '+votes.length+' statements?</h2><p>'+(session.delivery==='live'?'The delivery worker can email each approved statement to its customer.':'These statements will move to Approved. Email delivery is paused in preview mode.')+'</p><div class="actions"><button class="tool" data-cancel>Cancel</button><button class="action primary" data-confirm>Approve statements</button></div>';
    document.body.append(d);d.addEventListener('close',()=>d.remove(),{once:true});d.showModal();d.querySelector('[data-cancel]').onclick=()=>d.close();
    d.querySelector('[data-confirm]').onclick=async e=>{e.target.disabled=true;try{await request('/decisions',{method:'POST',body:JSON.stringify(votes)});picked.clear();d.close();await refresh();notify('Selected statements approved.')}catch(err){d.close();await refresh();notify(err.message)}};
}
bindShell();
(async()=>{try{const cfg=await request('/workspace/start');if(cfg.demo){await connect((await request('/demo-session')).token)}else if(sessionStorage.getItem('zv-session')){await connect(sessionStorage.getItem('zv-session'))}else{await refresh()}}catch(e){disconnect();notify(e.message)}})();

