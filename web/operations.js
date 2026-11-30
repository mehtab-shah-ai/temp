// All account decisions use the immutable digest returned by the backend.
const currency = new Intl.NumberFormat('en-IN', {style:'currency',currency:'INR'});
const dayFormat = new Intl.DateTimeFormat('en-IN', {year:'numeric',month:'short',day:'numeric'});
const since = new Intl.DateTimeFormat('en-IN',{day:'numeric',month:'short',year:'numeric',hour:'numeric',minute:'2-digit'});
const statusNames = {review:'Awaiting review',approved:'Approved',denied:'Denied',sent:'Sent',called:'Call recorded',
    failed:'Delivery failed',sending:'Handoff in progress',uncertain:'Handoff uncertain',superseded:'Superseded'};
const sourceNames = {manual:'File upload',sheet:'Google Sheets',csv:'Scheduled file',sheet_tally:'Google Sheets + Tally'};
const fieldNames = {company:'Issuing company',client_id:'Customer code',name:'Customer name',email:'Email',
    phone:'Phone',invoice:'Invoice number',invoice_key:'ERP bill key',product:'Product',issued:'Invoice date',
    due:'Due date',amount:'Invoice value',balance:'Outstanding balance',currency:'Currency',as_of:'Accounting date',
    next_followup:'Next follow-up',last_followup:'Last follow-up',captured_at:'Snapshot timestamp'};
function el(tag, cls='', text='') {
    const n=document.createElement(tag);
    if (cls) n.className=cls;
    if (text!=='' && text!=null) n.textContent=String(text);
    return n;
}
function add(node,...items){node.append(...items);return node;}
function btn(label, fn, cls='op-btn'){
    const b=el('button',cls,label);
    b.type='button';
    b.addEventListener('click',fn);
    return b;
}
const iconPaths={
    x:'M6 6l12 12M18 6L6 18', upload:'M12 16V3m-5 5 5-5 5 5M4 16v4h16v-4',
    file:'M5 3h9l5 5v13H5zM14 3v6h5M8 13h8m-8 4h6',clock:'M12 6v6l4 2',
    check:'m5 12 4 4L19 6', call:'M7 3H4c-2 7 8 18 16 17v-4l-4-2-2 2c-3-1-5-3-6-6l2-2z',
    mail:'M3 5h18v14H3zM3 6l9 7 9-7', link:'m9 15 6-6m-5-3 1-1a5 5 0 0 1 7 7l-2 2M8 10l-2 2a5 5 0 0 0 7 7l2-2'
};
function icon(kind){
    const ns='http://www.w3.org/2000/svg',s=document.createElementNS(ns,'svg'),p=document.createElementNS(ns,'path');
    for(const [k,v] of Object.entries({width:'18',height:'18',viewBox:'0 0 24 24',fill:'none',stroke:'currentColor','stroke-width':'1.7','stroke-linecap':'round','stroke-linejoin':'round','aria-hidden':'true'})) s.setAttribute(k,v);
    p.setAttribute('d',iconPaths[kind]);s.append(p);
    if(kind==='clock'){const c=document.createElementNS(ns,'circle');c.setAttribute('cx','12');c.setAttribute('cy','12');c.setAttribute('r','9');s.append(c);}
    return s;
}
function iconBtn(label,kind,fn,cls='op-icon-btn'){const b=btn('',fn,cls);b.setAttribute('aria-label',label);b.title=label;b.append(icon(kind));return b;}
function errorBox(){
    const box=el('p','op-error');box.setAttribute('role','alert');box.hidden=true;return box;
}
function showError(box,err){box.hidden=false;box.textContent=err?.message || 'The request failed. Please try again.';}
function dateText(iso){return iso ? dayFormat.format(new Date(iso+'T12:00:00')):'—';}
function formLabel(title,input){return add(el('label','op-field'),el('span','op-label',title),input);}
function sectionHead(title,sub){
    return add(el('header','op-pagehead'),el('h1','',title),el('p','',sub));
}
function post(data){return {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)};}
function detail(label,value){return add(el('div','op-detail'),el('span','op-label',label),el('strong','',value));}
let openDialog;
function dialog(title,wide=false){
    if(openDialog?.open) openDialog.close();
    const d=el('dialog',wide?'op-dialog op-wide':'op-dialog');
    const wrap=el('div','op-dialogwrap');
    const h=el('h2','',title);h.id='op-dialog-title';
    d.setAttribute('aria-labelledby',h.id);
    const close=iconBtn('Close dialog','x',()=>d.close());
    wrap.append(add(el('header','op-dialoghead'),h,close));
    const main=el('div','op-dialogmain');wrap.append(main);d.append(wrap);document.body.append(d);
    d.addEventListener('click',ev=>{if(ev.target===d)d.close();});
    d.addEventListener('close',()=>{d.remove();if(openDialog===d)openDialog=null;},{once:true});
    d.showModal();openDialog=d;
    return {d,wrap,main};
}
function disableControls(root,flag){root.querySelectorAll('button,input,textarea,select').forEach(n=>n.disabled=flag);}

export async function openReview(row,state,ctx){
    if(!row.id){ctx.notify('This customer has no draft to review yet.');return;}
    const {d,main,wrap}=dialog('Reminder review',true);
    main.append(el('p','op-muted','Loading statement…'));
    let draft;
    try {draft=await ctx.request('/drafts/'+encodeURIComponent(row.id));}
    catch(e){main.replaceChildren();const box=errorBox();main.append(box);showError(box,e);return;}
    if(!d.open)return;
    const msg=draft.message, customer=msg.rows?.[0]?.name || row.name || 'Customer';
    const foot=el('footer','op-dialogfoot'),actions=el('div','op-actions');
    const title=add(el('div','op-review-title'),el('h3','',customer),el('span','op-pill',statusNames[draft.state] || draft.state));
    const details=add(el('div','op-info-grid'),detail('Outstanding',currency.format(msg.total_paise/100)),
        detail('Invoices',msg.rows.length),detail('Follow-up',String(msg.followup)),detail('Statement date',dateText(draft.day)));
    const meta=add(el('div','op-meta'),detail('To',msg.recipient || 'Missing email address'),
        detail('From',msg.sender || 'Sender pending configuration'),detail('Subject',msg.subject));
    const frame=el('iframe','op-mailframe');frame.title='Customer email preview';frame.setAttribute('sandbox','');
    frame.referrerPolicy='no-referrer';
    frame.srcdoc='<meta name="viewport" content="width=device-width,initial-scale=1"><meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'; img-src data:"><style>body{margin:0;background:white}</style>'+msg.html;
    const box=errorBox(), sub=el('div','op-subform');sub.hidden=true;
    main.replaceChildren(title,details,meta,frame);foot.append(box,sub,actions);wrap.append(foot);
    async function submit(path,data,done){
        disableControls(foot,true);box.hidden=true;
        try{await ctx.request(path,post(data));d.close();ctx.notify(done);await ctx.refresh();}
        catch(err){showError(box,err);disableControls(foot,false);}
    }
    const vote=(action,note='')=>submit('/decisions',[{id:draft.id,digest:draft.digest,action,note}],
        {approve:'Reminder approved.',deny:'Reminder moved to denied.',reopen:'Reminder reopened for review.'}[action]);
    const back=()=>{sub.hidden=true;actions.hidden=false;box.hidden=true;};
    function noteForm(action){
        sub.replaceChildren();sub.hidden=false;actions.hidden=true;
        const form=el('form','op-form'),note=el('textarea','op-input');note.maxLength=1000;note.rows=2;
        const call=action==='call';note.required=call;
        form.append(formLabel(call?'Call outcome':'Reason for denial (optional)',note));
        const save=el('button','op-btn op-primary',call?'Save call outcome':'Deny reminder');save.type='submit';
        form.append(add(el('div','op-actions'),btn('Cancel',back),save));
        form.onsubmit=e=>{e.preventDefault();if(call&&!note.value.trim()){note.setCustomValidity('Enter the call outcome.');note.reportValidity();return;}
            if(call)submit('/drafts/'+encodeURIComponent(draft.id)+'/call',{digest:draft.digest,note:note.value.trim()},'Call recorded. Follow-up rescheduled.');
            else vote('deny',note.value.trim());};
        note.oninput=()=>note.setCustomValidity('');sub.append(form);note.focus();
    }
    function resolveForm(){
        sub.replaceChildren();sub.hidden=false;actions.hidden=true;
        const form=el('form','op-form'),accepted=el('select','op-input'),when=el('input','op-input'),evidence=el('textarea','op-input');
        for(const [v,l] of [['','Choose outcome'],['yes','Accepted by mail server'],['no','Rejected or never handed off']])accepted.add(new Option(l,v));
        accepted.required=true;when.type='date';when.required=true;when.min=draft.day;when.value=draft.day;
        evidence.required=true;evidence.minLength=5;evidence.maxLength=1000;evidence.rows=2;
        form.append(formLabel('Verified mailbox outcome',accepted),formLabel('Handoff date',when),formLabel('Mailbox evidence',evidence));
        const save=el('button','op-btn op-primary','Record resolution');save.type='submit';
        form.append(add(el('div','op-actions'),btn('Cancel',back),save));sub.append(form);
        form.onsubmit=e=>{e.preventDefault();submit('/delivery/'+encodeURIComponent(draft.id)+'/resolve',
            {accepted:accepted.value==='yes',handoff_date:when.value,evidence:evidence.value.trim()},'Delivery reconciled.');};accepted.focus();
    }
    if(['review','approved'].includes(draft.state)){
        actions.append(btn('Deny',()=>noteForm('deny'),'op-btn op-danger'),btn('Record call',()=>noteForm('call')));
        if(draft.state==='review' && state!=='exceptions' && msg.recipient) actions.append(btn('Approve reminder',()=>vote('approve'),'op-btn op-primary'));
    }else if(['denied','failed'].includes(draft.state)){
        actions.append(btn('Reopen for review',()=>vote('reopen'),'op-btn op-primary'));
    }else if(['sending','uncertain'].includes(draft.state)){
        if(ctx.roles?.includes('resolve'))actions.append(btn('Verify delivery',resolveForm,'op-btn op-primary'));
        else actions.append(el('span','op-muted','A mailbox supervisor can verify this handoff.'),btn('Close',()=>d.close()));
    }else actions.append(btn('Close',()=>d.close()));
}
export function openAccount(ctx){
    const {d,main}=dialog('Workspace access');
    if(ctx.demo){
        main.append(detail('Account',ctx.user||'Demo account'),detail('Access',(ctx.roles||[]).join(' · ')),
            el('p','op-muted','This local demo uses a separate ledger and preview-only delivery.'),
            btn('Done',()=>d.close(),'op-btn op-primary'));
        return;
    }
    const form=el('form','op-form'),key=el('input','op-input'),err=errorBox();
    key.type='password';key.required=true;key.autocomplete='off';key.spellcheck=false;key.placeholder='Enter your access token';
    const connect=el('button','op-btn op-primary','Connect account');connect.type='submit';
    const controls=el('div','op-actions');
    if(!ctx.demo && ctx.user)controls.append(btn('Disconnect',async()=>{d.close();await ctx.disconnect();}));
    controls.append(connect);
    form.append(el('p','op-muted',ctx.user?'Signed in as '+ctx.user+'.':'Use the access token issued by your workspace administrator.'),
        formLabel('Workspace token',key),err,controls);
    form.onsubmit=async e=>{e.preventDefault();if(!key.value.trim())return;disableControls(form,true);
        try{await ctx.connect(key.value.trim());key.value='';d.close();}
        catch(ex){showError(err,ex);disableControls(form,false);}
    };
    main.append(form);key.focus();
}

function mountView(mount,title,sub){
    const page=el('div','op-page');
    page.append(sectionHead(title,sub));mount.replaceChildren(page);return page;
}
function uploadView(page,source,ctx){
    const card=el('section','op-panel op-upload-panel'),file=el('input','op-file-input');
    file.type='file';file.accept='.csv,.json,application/json,text/csv';
    const select=btn('Choose a file',()=>file.click(),'op-btn');
    const zone=add(el('div','op-drop'),
        add(el('span','op-drop-icon'),icon('upload')),el('strong','','Drop your receivables export here'),
        el('p','op-muted','CSV or JSON · up to 5 MB'),select,file);
    const error=errorBox(),prep=el('div','op-prep');
    card.append(el('h2','','Import a snapshot'),el('p','op-muted','Upload the complete bill-level export for the current business day.'),zone,error,prep);page.append(card);
    let revision=0;
    for(const type of ['dragenter','dragover'])zone.addEventListener(type,e=>{e.preventDefault();zone.classList.add('op-drag');});
    zone.addEventListener('dragleave',()=>zone.classList.remove('op-drag'));
    zone.addEventListener('drop',e=>{e.preventDefault();zone.classList.remove('op-drag');if(e.dataTransfer.files.length===1)load(e.dataTransfer.files[0]);else showError(error,new Error('Choose one complete export.'));});
    file.onchange=()=>{const selected=file.files[0];if(selected)load(selected);file.value='';};
    async function load(selected){
        const version=++revision;error.hidden=true;prep.replaceChildren();
        let request;
        try{
            if(selected.size>5_000_000)throw new Error('This file exceeds 5 MB.');
            const format=selected.name.split('.').pop().toLowerCase();
            if(!['json','csv'].includes(format))throw new Error('Choose a .csv or .json file.');
            request={format,content:await selected.text()};
            const meta=await ctx.request('/workspace/parse',post({...request,inspect_only:true}));
            if(version!==revision || !prep.isConnected)return;
            configure(selected.name,meta,request,version);
        }catch(err){if(version===revision)showError(error,err);}
    }
    function configure(filename,meta,request,version){
        prep.replaceChildren();error.hidden=true;
        const fileTitle=add(el('div','op-fileline'),icon('file'),el('strong','',filename),el('span','op-muted',meta.row_count+' rows'));
        prep.append(fileTitle);
        const details=el('details','op-map');details.open=meta.missing.length>0 && !!meta.row_count;
        details.append(el('summary','','Column mapping'));
        const fields=el('div','op-mapgrid'),selects=new Map();
        for(const field of meta.fields){
            const select=el('select','op-input');
            select.add(new Option('Unmapped',''));
            for(const h of meta.headers)select.add(new Option(h,h));
            const preferred=meta.mapping[field]||field;
            select.value=meta.headers.includes(preferred)?preferred:'';
            fields.append(formLabel((fieldNames[field]||field)+(meta.required.includes(field)?' *':''),select));selects.set(field,select);
        }
        details.append(fields);prep.append(details);
        const next=btn('Validate export',validate,'op-btn op-primary');prep.append(next);
        const review=el('div','op-import-review');prep.append(review);
        function invalidate(){review.replaceChildren();error.hidden=true;next.hidden=false;}
        fields.onchange=invalidate;
        async function validate(){
            review.replaceChildren();error.hidden=true;
            const columns={};
            for(const [k,s] of selects)columns[k]=s.value;
            const missing=meta.required.filter(k=>!columns[k]);
            if(missing.length && meta.row_count){
                details.open=true;showError(error,new Error('Map required columns: '+missing.map(k=>fieldNames[k]).join(', ')));return;
            }
            next.disabled=true;fields.inert=true;
            try{
                const validated=await ctx.request('/workspace/parse',post({...request,columns}));
                if(version!==revision || !prep.isConnected)return;
                if(!validated.rows)throw new Error('Check the required column mappings.');
                details.open=false;next.hidden=true;
                showImportReview(review,validated,ctx,error,source);
            }catch(ex){if(version===revision)showError(error,ex);}
            finally{next.disabled=false;fields.inert=false;}
        }
    }
}
function showImportReview(review,data,ctx,error,source){
    review.replaceChildren(el('h3','','Review snapshot'));
    if(data.sample.length){
        const t=el('table','op-table'),head=el('tr');
        for(const label of ['Invoice','Customer','Outstanding'])head.append(el('th','',label));
        t.append(add(el('thead'),head));const b=el('tbody');
        for(const r of data.sample)b.append(add(el('tr'),el('td','',r.invoice),el('td','',r.name),el('td','op-number',currency.format(r.balance/100))));
        t.append(b);review.append(add(el('div','op-table-wrap'),t));
        review.append(el('p','op-muted','Showing '+data.sample.length+' of '+data.row_count+' rows.'));
    }
    const form=el('form','op-form'),when=el('input','op-input');when.type='text';when.required=true;
    when.placeholder='YYYY-MM-DDTHH:MM:SS+05:30';when.value=data.captured_at||'';
    form.append(formLabel('Original export timestamp with time zone',when));
    const check=el('input');check.type='checkbox';check.required=true;
    const label=add(el('label','op-confirm'),check,el('span','',data.row_count ?
        'This is the complete ledger. Bills omitted from this import will leave the collection queue.' :
        'This is an intentionally empty ledger. Remove all current bills from the collection queue.'));
    const commit=el('button','op-btn op-primary','Import '+data.row_count+' rows');commit.type='submit';
    form.append(label,commit);review.append(form);
    form.onsubmit=async e=>{
        e.preventDefault();error.hidden=true;const captured=when.value.trim();
        if(!/(?:Z|[+-]\d\d:\d\d)$/i.test(captured)||Number.isNaN(Date.parse(captured))){
            showError(error,new Error('Use the original ISO timestamp including its time zone.'));when.focus();return;
        }
        disableControls(form,true);
        try{
            const result=await ctx.request('/snapshots',post({complete:true,confirm_empty:!data.row_count,captured_at:captured,rows:data.rows}));
            ctx.notify(result.rows+' rows imported.');await ctx.refresh();
        }catch(err){showError(error,err);disableControls(form,false);}
    };
}
export async function renderSources(mount,ctx){
    const page=mountView(mount,'Data sources','Manage the accounting data behind customer reminders.');
    const err=errorBox();page.append(err);
    let source;try{source=await ctx.request('/workspace/source');}catch(e){
        showError(err,e);page.append(btn('Workspace access',()=>openAccount(ctx)));return;}
    if(!page.isConnected)return;
    const panel=el('section','op-source-summary');
    const info=el('div','op-source-info');
    info.append(add(el('div','op-source-name'),add(el('span','op-source-icon'),icon('link')),
        el('span','op-label','Receivables source')),
        el('h2','',sourceNames[source.mode]||source.mode),el('span','op-status '+(source.fresh?'op-good':'op-warn'),source.fresh?'Current snapshot':'Awaiting current snapshot'));
    const pic=el('img','op-source-image');pic.src='/assets/sheets.webp';pic.alt='Stacked steel sheets';
    panel.append(info,pic);page.append(panel);
    const stats=add(el('div','op-source-stats'),detail('Ledger rows',new Intl.NumberFormat('en-IN').format(source.rows)),
        detail('Accounting date',dateText(source.day)),detail('Last accepted export',source.captured_at?since.format(new Date(source.captured_at)):'—'));
    page.append(stats);
    if(!source.fresh && source.detail && !/^\d+ rows$/.test(source.detail))page.append(el('div','op-alert',source.detail));
    if(source.mode==='manual' && source.roles.includes('import'))uploadView(page,source,ctx);
    else{
        const copy=source.mode==='manual'?'Ask an Accounts user with import access to publish the current snapshot.':
            'The scheduled worker reads the configured source. Review source failures in Activity.';
        page.append(add(el('section','op-panel'),el('h2','','Source updates'),el('p','op-muted',copy)));
    }
}
const eventLabels={snapshot:'Snapshot imported',snapshot_rejected:'Snapshot rejected',sync_failed:'Source sync failed',
    draft:'Reminder prepared',called:'Call recorded',approve:'Reminder approved',deny:'Reminder denied',reopen:'Reminder reopened',
    claimed:'Email handoff started',sent:'Email accepted',superseded:'Draft superseded',failed:'Delivery failed',
    uncertain:'Delivery needs verification',reconciled_sent:'Delivery confirmed',reconciled_failed:'Failed handoff confirmed',
    approved:'Delivery retry scheduled'};
const eventGroup=e=>['snapshot','snapshot_rejected','sync_failed'].includes(e)?'Sources':
    ['claimed','sent','failed','uncertain','reconciled_sent','reconciled_failed','approved'].includes(e)?'Delivery':'Review';
export async function renderActivity(mount,ctx){
    const page=mountView(mount,'Activity log','Trace imports, approvals, calls and delivery outcomes.');
    const hero=page.querySelector('header');hero.classList.add('op-activity-hero');
    const photo=el('img','op-source-image');photo.src='/assets/rolls.webp';photo.alt='Rolled steel at a mill';
    hero.append(photo);
    const panel=el('section','op-panel op-activity-panel'),err=errorBox();
    const list=el('div','op-activity-list'),heading=add(el('div','op-activity-heading'),el('h2','','Recent activity'));
    const refresh=btn('Refresh',()=>renderActivity(mount,ctx));heading.append(refresh);
    const filters=el('div','op-filters');filters.setAttribute('aria-label','Activity type');
    const more=btn('Load older activity',()=>load(),'op-btn');
    let entries=[],cursor=null,active='All',busy=false;
    for(const g of ['All','Review','Delivery','Sources']){
        const filter=btn(g,()=>{active=g;draw();},'op-chip');filter.dataset.filter=g;filters.append(filter);
    }
    panel.append(heading,filters,err,list,more);page.append(panel);
    function draw(){
        filters.querySelectorAll('button').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.filter===active)));
        list.replaceChildren();const visible=entries.filter(e=>active==='All'||eventGroup(e.event)===active);
        let prev='';
        for(const e of visible){
            const stamp=new Date(e.at),date=dayFormat.format(stamp);
            if(date!==prev){list.append(el('h3','op-log-day',date));prev=date;}
            const g=eventGroup(e.event),kind=g==='Sources'?'upload':g==='Delivery'?'mail':e.event==='called'?'call':'check';
            const event=el('article','op-event');
            const body=el('div','op-event-body');
            body.append(el('strong','',eventLabels[e.event]||e.event.replaceAll('_',' ')));
            const secondary=[e.customer,e.actor,e.detail].filter(Boolean).join(' · ');
            if(secondary)body.append(el('p','op-muted',secondary));
            const time=el('time','op-event-time',stamp.toLocaleTimeString('en-IN',{hour:'2-digit',minute:'2-digit'}));time.dateTime=e.at;
            event.append(add(el('span','op-event-icon op-'+g.toLowerCase()),icon(kind)),body,time);list.append(event);
        }
        if(!visible.length)list.append(el('p','op-empty','No matching activity in the loaded events.'));
        more.hidden=cursor===null;
    }
    async function load(){
        if(busy)return;busy=true;more.disabled=true;err.hidden=true;
        try{const response=await ctx.request('/workspace/activity'+(cursor?'?before='+cursor:''));
            if(!page.isConnected)return;entries.push(...response.events);cursor=response.next_cursor;draw();}
        catch(e){showError(err,e);if(!entries.length){more.hidden=true;}}
        finally{busy=false;more.disabled=false;}
    }
    more.hidden=true;await load();
}


