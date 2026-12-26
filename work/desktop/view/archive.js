(() => {
'use strict';
const $=id=>document.getElementById(id);
const paths={
 book:'M12 6C9 4 6 4 2 5v14c4-1 7-1 10 1 3-2 6-2 10-1V5c-4-1-7-1-10 1v14',
 star:'M12 3l2.8 5.8 6.4.9-4.6 4.5 1.1 6.4-5.7-3-5.7 3 1.1-6.4-4.6-4.5 6.4-.9z',
 heart:'M12 20 4.1 12.2C-1 6.7 6.4.3 12 6.6 17.6.3 25 6.7 19.9 12.2Z',
 code:'M7 7l-5 5 5 5m10-10 5 5-5 5M14 4l-4 16',
 idea:'M9 18h6m-5 3h4m-5-6c0-2-3-3-3-7a6 6 0 0 1 12 0c0 4-3 5-3 7z',
 license:'M5 3h10l4 4v14H5zM14 3v5h5M8 12h8m-8 4h6',
 library:'M4 4v16M9 4v16M14 5l5 15M19 4l3 11',calendar:'M5 5h14a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2M7 3v4m10-4v4M3 10h18M7 14h2m3 0h2m-7 3h2',
 settings:'M9.3 4.3 10 2h4l.7 2.3 2.1 1.2 2.4-.5 2 3.5-1.7 1.8v3.4l1.7 1.8-2 3.5-2.4-.5-2.1 1.2L14 22h-4l-.7-2.3-2.1-1.2-2.4.5-2-3.5 1.7-1.8v-3.4L2.8 8.5l2-3.5 2.4.5z M15.4 12a3.4 3.4 0 1 1-6.8 0 3.4 3.4 0 0 1 6.8 0',
 log:'M6 3h12a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2ZM8 8h8M8 12h8m-8 4h5',
 sun:'M17 12a5 5 0 1 1-10 0 5 5 0 1 1 10 0M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.4 1.4m11.2 11.2L19 19M5 19l1.4-1.4M17.6 6.4 19 5',
 moon:'M20.8 14.2A9 9 0 0 1 9.8 3.1a9 9 0 1 0 11 11.1Z',
 plus:'M5 12h14M12 5v14',close:'M6 6l12 12M6 18 18 6',search:'M17.5 10.5a7 7 0 1 1-14 0 7 7 0 1 1 14 0ZM16 16l5 5',
 sort:'M4 6h10M4 11h7M4 16h4m10-12v16m-4-4 4 4 4-4',up:'m6 15 6-6 6 6',down:'m6 9 6 6 6-6',back:'M20 12H4m7-7-7 7 7 7',
 more:'M5 11.8v.4m7-.4v.4m7-.4v.4',ok:'M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0ZM8 12l2.7 2.7L16 9.4',
 check:'m5 12 4 4L19 6',error:'M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0ZM12 7v6m0 3v.3',
 wait:'M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0ZM12 7v5l3.5 2',
 download:'M12 3v12m-5-5 5 5 5-5M4 15v4q0 2 2 2h12q2 0 2-2v-4',
 folder:'M3 8V6a2 2 0 0 1 2-2h5l2 3h7a2 2 0 0 1 2 2v1M3 8v10q0 2 2 2h13q1.6 0 2-2l2-8H7l-2 8',
 disk:'M3 13l3-9h12l3 9M5 13h14a2 2 0 0 1 2 2v3a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-3a2 2 0 0 1 2-2ZM7 16.5h.1m3 0h.1',
 chat:'M21 11.5a9 9 0 0 1-9 9 10 10 0 0 1-4-.9L3 21l1.5-5A9 9 0 1 1 21 11.5ZM8 10h8m-8 4h5',
 send:'M21.5 3 2 10.8l7.8 3.3L13 22l8.5-19ZM10 14 21 4',film:'M4 4h16v16H4zM8 4v16m8-16v16M4 9h4m8 0h4M4 15h4m8 0h4M8 12h8',
 expand:'M4 10V4h6M14 4h6v6M4 14v6h6m4 0h6v-6',pause:'M8 5v14M16 5v14',play:'m7 4 12 8-12 8z',
 retry:'M4 10a8 8 0 1 1 1 7M4 4v6h6',trash:'M3 6h18M9 6V3h6v3M5 6l1 15h12l1-15m-9 4v7m4-7v7',cut:'M9 6a3 3 0 1 1-6 0 3 3 0 1 1 6 0ZM9 18a3 3 0 1 1-6 0 3 3 0 1 1 6 0ZM8.2 8.2 20 20M8.2 15.8 20 4',
 queue:'M3 6h17M3 12h10M3 18h10m4-5 5 3.5-5 3.5z',monitor:'M3 4h18v13H3zM12 17v4m-4 0h8',external:'M13 4h7v7m0-7L10 14m0-9H4v15h15v-6',
 tag:'M3 4h9l9 9-8 8-10-10zM8 8h.1',save:'M4 4h13l3 3v13H4zM8 4v6h8V4m-8 16v-6h8v6',
 info:'M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0ZM12 11v5m0-9v.4',speed:'M3 17a9.5 9.5 0 1 1 18 0M12 14l5-6M5 19h14',
};
const icon=k=>`<svg class="od-icon i-${k}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="${k==='more'?3.5:k==='pause'?2.7:1.8}" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${paths[k]}"/></svg>`;
const esc=v=>String(v).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const button=(act,ico,txt='',cls='',label=txt)=>`<button type="button" data-act="${act}" class="btn ${cls}${txt?'':' square'}" ${label?`aria-label="${esc(label)}" title="${esc(label)}"`:''}>${ico?icon(ico):''}${esc(txt)}</button>`;
const states={done:['ok','Збережено'],active:['download','Завантаження'],queued:['wait','У черзі'],error:['error','Помилка'],paused:['pause','Зупинено']};
const nav=[[1,'Розклад'],[0,'Бібліотека'],[2,'Налаштування'],[3,'Журнал']];
function toast(msg){clearTimeout(toastTimer);$('toast').textContent=msg;$('toast').hidden=false;toastTimer=setTimeout(()=>$('toast').hidden=true,3500)}
function fact(ic,key,value){return `<div class="fact od-row">${icon(ic)}<span>${key}</span><strong>${value}</strong></div>`}
Object.assign(paths,{
 link:'m10 13 4-4m-6 1-2 1-2 2a5 5 0 0 0 7 7l3-3m-4-10 3-3a5 5 0 1 1 7 7l-3 3M8 16l8-8',
 sliders:'M3 6h4m4 0h10M3 12h10m4 0h4M3 18h4m4 0h10M11 6a2 2 0 1 1-4 0 2 2 0 1 1 4 0M17 12a2 2 0 1 1-4 0 2 2 0 1 1 4 0M11 18a2 2 0 1 1-4 0 2 2 0 1 1 4 0',
 filter:'M3 6h18M6 12h12M9 18h6',
 files:'M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9l-6-6ZM14 3v6h6M9 13h6m-6 4h4'
});
const mark=`<svg class="brandSign" viewBox="0 0 48 32" width="48" height="32" aria-hidden="true"><path d="M0 30 12 2h10L10 30Z" fill="var(--rust)"/><path d="M13 30 25 2h10L23 30Z" fill="var(--orange)"/><path d="M26 30 38 2h10L36 30Z" fill="var(--amber)"/></svg>`;
function topbar(){
 $('brand').innerHTML=mark+'<strong>VOD <span>ARCHIVER</span></strong>';
 $('nav').innerHTML=nav.map(([n,title])=>`<button data-act="nav:${n}" ${page===n?'aria-current="page"':''}>${title}</button>`).join('');
 $('tools').innerHTML=`${button('theme',prefs.theme==='dark'?'sun':'moon','','ghost',prefs.theme==='dark'?'Світла тема':'Темна тема')}<div class="windowButtons">${button('minimize','minimize','','ghost','Згорнути')}${button('maximize','maximize','','ghost','Розгорнути або відновити')}${button('close','close','','ghost','Закрити')}</div>`
}
function theme(v){
 prefs.theme=v;document.documentElement.dataset.theme=v;chrome.webview.postMessage(v);topbar()
}
function go(n){
 $('toast').hidden=true;
 observer.disconnect();
 closeMenu();page=n;topbar();
 const m=$('main');m.className=(n===0?'library':'secondary')+' od-scroll';m.scrollTop=0;
 if(n===0){
 m.innerHTML=`<section class="frame collection" aria-label="Бібліотека записів">
 <div class="libraryHeader"><div class="od-row caption"><h1>Бібліотека</h1><span id="count"></span></div>
 ${button('add','plus','Додати запис','primary')}</div>
 <div class="toolbar">
  <label class="od-row finder">${icon('search')}<input type="search" id="find" aria-label="Пошук у бібліотеці" value="${esc(query)}" placeholder="Пошук у бібліотеці"><kbd>/</kbd></label>
  <div class="od-row listControls"><button class="btn subtle" data-act="filters" id="filterBtn" aria-haspopup="true"></button>${button('sort','sort','','ghost','Сортувати записи')}</div>
 </div>
  <div class="tableHead tracks" aria-hidden="true"><span class="seq">№</span><span class="titleHead">Запис</span><span class="dur">Тривалість</span><span class="size">Розмір</span><span class="st">Стан</span><span></span></div>
  ${button('earlierRecords','','Показати попередні','outline')}<div id="list"></div>${button('moreRecords','','Показати ще','outline')}</section>`;
 $('find').oninput=e=>{query=e.target.value;renderList(true)};
 renderList(true)
 }else if(n===1)schedule();else if(n===2)settings();else renderLog();renderBar()
}
const batch=80;
let listStart=0,listEnd=batch,logEnd=batch;

// Unchanged records and events keep their object identity across patches.
function syncRows(container,rows,html,offset=0){
 const wanted=new Set(rows),kept=new Map();
 for(const el of Array.from(container.children)){
  if(wanted.has(el.rowData))kept.set(el.rowData,el);
  else{if(el.rowData?.file)observer.unobserve(el);el.remove()}
 }
 const template=document.createElement('template');
 template.innerHTML=rows.map((r,i)=>kept.has(r)?'':html(r,i+offset)).join('');
 let next=container.firstElementChild;
 rows.forEach((r,i)=>{
  const el=kept.get(r)||template.content.firstElementChild;
  if(el!==next)container.insertBefore(el,next);
  else next=next.nextElementSibling;
  if(!el.rowData){
   el.rowData=r;
   if(r.file&&!thumbs.has(r.id))observer.observe(el)
  }else if(r.id&&el.rowIndex!==i+offset)el.querySelector('.seq').textContent=String(i+offset+1).padStart(2,'0');
  el.rowIndex=i+offset
 })
}
function renderList(reset=false){
 if(page!==0)return;
 if(reset){listStart=0;listEnd=batch}
 const data=visible();
 document.querySelector('.tableHead').hidden=!data.length;
 $('count').textContent=data.length;$('filterBtn').innerHTML=icon('filter')+`<span>${filter?filters[filter]:'Усі записи'}</span>`+icon('down');
 const index=selected===null?-1:data.findIndex(r=>r.id===selected);
 if(index<0)selected=null;
 // A jump or sort can move the selection far beyond the first batch.
 if(index>=0&&(index<listStart||index>=listEnd)){
  listStart=Math.floor(index/batch)*batch;listEnd=listStart+batch
 }else if(listStart>=data.length){listStart=0;listEnd=batch}
 document.querySelector('[data-act="earlierRecords"]').hidden=!listStart;
 document.querySelector('[data-act="moreRecords"]').hidden=listEnd>=data.length;
 syncRows($('list'),data.slice(listStart,listEnd),recordHTML,listStart);
 if(!data.length)$('list').innerHTML=`<div class="empty">${icon('library')}<h3>${records.length?'За цим запитом немає записів':'Бібліотека порожня'}</h3>${records.length?button('clear','','Скинути фільтри','outline'):'<p class="sub">Скористайтеся кнопкою «Додати запис» угорі.</p>'}</div>`
}
function recordHTML(r,i){
 return `<article class="record${r.id===selected?' chosen':''}" data-id="${r.id}">
 <button type="button" class="pick tracks" data-act="pick:${r.id}" aria-expanded="${r.id===selected}" aria-controls="rec-${r.id}">
 <span class="seq">${String(i+1).padStart(2,'0')}</span>
 <span class="preview">${shot(r)}</span>
 <span class="desc od-field"><strong class="od-truncate">${esc(r.title)}</strong><span class="meta od-row"><span class="channel od-truncate">${esc(r.channel)}</span><i></i><span class="od-nowrap">${esc(dateLabel(r))}</span>${r.clip?`<span class="clip od-row">${icon('cut')}Уривок</span>`:''}</span></span>
 <span class="dur od-nowrap">${esc(r.duration||'—')}</span><span class="size od-nowrap">${amount(r.size)}</span>${recordBadge(r)}<span class="arrow">${icon('down')}</span></button>
 <div id="rec-${r.id}" class="expanded tracks" ${r.id===selected?'':'hidden'}>${r.id===selected?details(r):''}</div></article>`
}
function details(r){
 const parts=r.parts&&r.parts!=='—'?r.parts:'';
 const telegram=[r.tg?r.target:'',parts].filter(Boolean).map(esc).join(' · ');
 return `<div class="infoBlock"><strong class="fullName">${esc(r.title)}</strong>
 <div class="od-cluster specs"><span>${r.clip?'Уривок':'Повний запис'}</span><span>${esc(r.quality)}</span>${r.duration?`<span>${esc(r.duration)}</span>`:''}<span class="detailSize">${amount(r.size)}</span>${r.start?`<span>${esc(r.start)} – ${esc(r.end)}</span>`:''}</div>
 ${r.disk&&r.folder?`<div class="path"><span>${r.state==='done'?'Збережено':'Місце збереження'}</span> · ${esc(r.folder)}</div>`:''}
 ${r.tg||parts?`<div class="path telegramTarget">Telegram${telegram?' · '+telegram:''}</div>`:''}
 ${r.error?`<p class="warning">${esc(r.error)}</p>`:''}${r.sound||r.track?`<small>${[r.sound?'Відновлення звуку':'',r.track?'Докачувати до кінця ефіру':''].filter(Boolean).join(' · ')}</small>`:''}</div>
 <div class="inlineActions od-cluster">${actionFor(r)}</div>`
}
function select(id,force=false){
 const prev=selected;selected=prev===id&&!force?null:id;
 if(selected!==null&&!$('rec-'+id))renderList();
 for(const r of records.filter(x=>x.id===id||x.id===prev)){
 const panel=$('rec-'+r.id);if(!panel)continue;
 const show=selected===r.id;panel.hidden=!show;panel.innerHTML=show?details(r):'';
 const a=panel.closest('article');a.classList.toggle('chosen',show);
 a.querySelector('.pick').setAttribute('aria-expanded',String(show))
 }
 if(selected!==null)document.querySelector('.chosen')?.scrollIntoView({block:'nearest'})
}
function renderBar(){
 const r=transfer(),n=records.filter(pending).length;
 $('bar').innerHTML=`<div class="frame transport"><div class="now od-row">
 ${r||paused?button('pause',paused?'play':'pause','','transportBtn',paused?'Продовжити чергу':'Зупинити чергу'):`<span class="idle">${icon('ok')}</span>`}
 <div class="od-field od-fill"><span class="nowState">${esc(job.phase||(paused?'Чергу зупинено':n?'У черзі':'Черга порожня'))}</span>
 ${r?`<button class="od-truncate jump" data-act="jump:${r.id}" title="${esc(r.title)}">${esc(r.title)}</button>`:'<span class="sub od-truncate">'+esc(job.title||'Немає активних завдань')+'</span>'}</div></div>
 ${r?`<div class="meter"><b id="pct"></b><div class="readout"><div class="od-row between"><span id="speed"></span><span id="eta"></span></div><div id="progress" role="progressbar" aria-label="Перебіг завантаження" aria-valuemin="0" aria-valuemax="100"><div></div></div></div></div>`:'<div></div>'}
 <button class="btn queueBtn" data-act="queue">${icon('queue')}Черга <b>${n}</b>${icon('up')}</button></div>`;tick(false)
}
const field=(key,label,value='',type='text',extra='')=>`<label class="field od-field"><span>${label}</span><input type="${type}" id="${key}" value="${esc(value)}" ${extra}></label>`;
const check=(key,text,on,kind='')=>`<label class="check od-row ${kind}"><input type="checkbox" id="${key}" ${on?'checked':''}><span>${text}</span></label>`;
const errorLine='<p id="problem" class="warning" role="alert" hidden></p>';
function issue(id,msg){$('problem').hidden=false;$('problem').textContent=msg;$(id).focus();$(id).setAttribute('aria-invalid','true');$(id).oninput=()=>{$(id).removeAttribute('aria-invalid');$('problem').hidden=true}}
const tabs=(a,options,value)=>`<div class="seg od-cluster">${options.map(([id,name])=>`<button data-act="${a}:${id}" aria-pressed="${id===value}">${name}</button>`).join('')}</div>`;
const head=(title,actions='')=>`<div class="heading od-cluster"><h1>${title}</h1>${actions}</div>`;
const saveRow=(id,label)=>`<div class="formEnd od-cluster">${button(id,'check',label,'primary')}</div>`;
const clipUnits=[['H','год','Години'],['M','хв','Хвилини'],['S','с','Секунди']];
function clipTime(id,title){
 return `<div class="field od-field clipTime" role="group" aria-labelledby="${id}Label">
  <span id="${id}Label">${title}</span>
  <div class="clockUnits">${clipUnits.map(([key,unit,label])=>
   `<label><input type="text" inputmode="numeric" autocomplete="off" id="${id+key}" aria-label="${label}" maxlength="${key==='H'?3:2}" placeholder="00"><span aria-hidden="true">${unit}</span></label>`
  ).join('')}</div></div>`
}
function readClipTime(id){
 const inputs=clipUnits.map(([key])=>$(id+key));
 if(inputs.every(el=>!el.value))return {value:''};
 for(const [i,el] of inputs.entries()){
  if(!/^\d{0,3}$/.test(el.value)||(i>0&&(+el.value>59||el.value.length>2)))return {error:el.id}
 }
 return {value:inputs.map(el=>el.value.padStart(2,'0')).join(':')}
}
function pasteClipTime(e){
 const group=e.target.closest('.clockUnits');
 if(!group)return;
 const value=e.clipboardData.getData('text').trim();
 if(/^\d+$/.test(value)&&value.length<=e.target.maxLength)return;
 e.preventDefault();
 if(seconds(value)<0)return recordError('Вставте число або час у форматі ГГ:ХХ:СС.',e.target.id);
 const parts=value.split(':');
 group.querySelectorAll('input').forEach((el,i)=>el.value=parts[i]);
 clearRecordError()
}
function seconds(t){const m=/^(\d{1,3}):([0-5]\d):([0-5]\d)$/.exec(t);return m?+m[1]*3600+ +m[2]*60+ +m[3]:-1}
function stamp(n){return [Math.floor(n/3600),Math.floor(n/60)%60,n%60].map(x=>String(x).padStart(2,'0')).join(':')}
function schedule(){
 $('main').innerHTML=head('Розклад')+`<div class="columns"><section class="box od-stack">
 <div class="od-row between"><h2>Щоденний пошук VOD</h2><input type="checkbox" class="switch" id="enable" role="switch" aria-label="Щоденний пошук" ${plan.enabled?'checked':''}></div>
 <div class="od-cluster timeRow">${field('time','Час запуску',fields.daily_time||'09:00','time')}${button('apply','','Застосувати','outline')}</div>${errorLine}<hr><h3>Параметри завантаження</h3>
 ${check('first','Завантажити наявні записи під час першого запуску',fields.FIRST_RUN_DOWNLOADS==='true')}${check('track','Докачувати активний VOD під час автоматичного пошуку',fields.VOD_TRACK==='true')}
 <div class="formEnd">${button('channel','play','Перевірити канал','primary')}</div></section>
 <section class="box od-stack"><div class="od-row between"><h2>Планувальник</h2><span id="enabledState"></span></div><div id="planFacts"></div><p class="sub" id="report" role="status"></p><div class="formEnd">${button('refresh','retry','Перевірити розклад','outline')}</div></section></div>`;
 $('enable').onchange=()=>{sendSchedule('toggle');$('enable').disabled=true};
 for(const k of ['first','track'])$(k).onchange=()=>sendSchedule('preferences');
 $('time').oninput=planFacts;planFacts()
}
function settings(){
 $('main').innerHTML=head('Налаштування')+`<div class="config"><div class="side od-stack">${groups.map(([k,i,l])=>button('section:'+k,i,l,'ghost')).join('')}</div><section class="box od-stack" id="options"></section></div>`;settingsBody()
}
function renderLog(){
 logEnd=batch;
 $('main').innerHTML=head('Журнал',button('logRefresh','retry','Оновити','outline'))+`<section class="box od-stack">${tabs('level',[['all','Усі'],['warn','Попередження'],['error','Помилки']],level)}
 <div id="events"></div>${button('moreLogs','','Показати ще','outline')}</section>`;
 renderEvents()
}
function renderEvents(){
 const arr=level==='all'?logs:logs.filter(x=>x[1]===level);
 document.querySelector('[data-act="moreLogs"]').hidden=logEnd>=arr.length;
 syncRows($('events'),arr.slice(0,logEnd),([t,k,s])=>`<div class="event"><time>${esc(t)}</time><span class="status ${k}">${icon(k==='info'?'info':'error')}${{info:'Подія',error:'Помилка',warn:'Увага'}[k]}</span><span class="message">${esc(s)}</span></div>`);
 if(!arr.length)$('events').innerHTML='<p>Подій за цим фільтром немає.</p>'
}
function modal(title,html,cls=''){
 $('toast').hidden=true;
 const d=$('modal');if(!d.open)returnFocus=document.activeElement;
 d.className=cls;$('modalTitle').textContent=title;$('body').innerHTML=html;if(!d.open)d.showModal();d.scrollTop=0;$('x').focus()
}
function closeModal(){if(!composer?.pending&&$('modal').open)$('modal').close()}
function closeMenu(){if(!$('menu').hidden){$('menu').hidden=true;menuOwner?.setAttribute('aria-expanded','false')}}
function menu(b,html){
 const m=$('menu');if(!m.hidden&&b===menuOwner){closeMenu();return}
 closeMenu();menuOwner=b;b.setAttribute('aria-expanded','true');
 const host=b.closest('dialog')||document.body;host.append(m);m.innerHTML=html;m.hidden=false;
 const box=b.getBoundingClientRect();m.style.left=Math.max(8,Math.min(innerWidth-m.offsetWidth-8,box.right-m.offsetWidth))+'px';
 m.style.top=Math.max(8,box.bottom+m.offsetHeight+8>innerHeight?box.top-m.offsetHeight-4:box.bottom+4)+'px';m.querySelector('button')?.focus()
}
function act(b){
 const [k,arg]=b.dataset.act.split(':'),id=Number(arg),r=recordIndex.get(id);
 if(!['filters','sort'].includes(k))closeMenu();
 switch(k){
 case 'nav':go(id);break;
 case 'theme':theme(arg||(prefs.theme==='dark'?'light':'dark'));send('theme',{value:prefs.theme});document.querySelector('[data-act="theme"]').focus();break;
 case 'filters':menu(b,filters.map((v,i)=>button('filter:'+i,i===filter?'check':'',i===0?'Усі записи':v,i===filter?'selected':'')).join(''));break;
  case 'filter':filter=id;renderList(true);$('filterBtn').focus({preventScroll:true});break;
  case 'earlierRecords':listStart=Math.max(0,listStart-batch);renderList();break;
  case 'moreRecords':listEnd+=batch;renderList();break;

 case 'add':openComposer();break;
 case 'src':composer.source=arg;clearRecordError();refreshComposer();break;
 case 'kind':
  composer[composer.source==='file'?'localClip':'clip']=arg==='clip';
  clearRecordError();refreshComposer();break;
 case 'params':composer.expanded=!composer.expanded;refreshComposer();break;
 case 'pickFile':send('pickFile');break;
 case 'clearUrl':$('url').value='';onUrlInput();clearRecordError();$('url').focus();break;
 case 'clear':query='';filter=0;go(0);break;
 case 'pick':select(id);break;
 case 'jump':query='';filter=0;selected=id;go(0);select(id,true);document.querySelector('.chosen .pick')?.focus({preventScroll:true});break;
 case 'sort':menu(b,[['new','Спочатку нові'],['old','Спочатку давніші'],['title','За назвою'],['length','За тривалістю']].map(([v,t])=>button('order:'+v,v===order?'check':'',t,v===order?'selected':'')).join(''));break;
  case 'order':order=arg;renderList(true);menuOwner?.focus();break;
 case 'pause':send('pause');break;
 case 'queue':queue();break;
 case 'retry':case 'open':case 'resume':send(k,{id});closeModal();break;
 case 'remove':modal('Прибрати з черги?',`<p>${esc(r.title)}</p><div class="formEnd od-cluster">${button('dismiss','','Скасувати','outline')}${button('erase:'+id,'close','Прибрати','destructive')}</div>`);break;
 case 'delete':send('delete',{id});break;
 case 'erase':send('remove',{id});closeModal();break;
 case 'dismiss':closeModal();break;
 case 'submit':submitRecording();break;
 case 'channel':case 'refresh':case 'apply':sendSchedule(k);break;
 case 'section':section=arg;settingsBody();break;
 case 'save':save();break;
 case 'level':level=arg;renderLog();break;
  case 'moreLogs':logEnd+=batch;renderEvents();break;
  case 'logRefresh':send('log');break;
 case 'language':send('language',{value:arg,changes});break;
 case 'about':send('about',arg==='install'?{key:arg,changes}:{key:arg});break;
 case 'hint':{
  const hint=$(b.getAttribute('aria-controls'));
  hint.hidden=!hint.hidden;
  b.setAttribute('aria-expanded',String(!hint.hidden));
  break;
 }
 case 'help':{
  const guide=$('guide'+arg);
  guide.hidden=!guide.hidden;
  b.setAttribute('aria-expanded',String(!guide.hidden));
  break;
 }
 case 'browse':send('browse',{key:arg});break;
 case 'login':send('login',{choose:arg==='channel',changes});break;
 case 'minimize':case 'maximize':chrome.webview.postMessage(k);break;
 case 'close':send('close',{changes});break;
 }
}
$('x').innerHTML=icon('close');
$('recordArt').append($('cassette').content.cloneNode(true));
document.addEventListener('click',e=>{const b=e.target.closest('button[data-act]');if(b&&!b.disabled)act(b);else if(!e.target.closest('#menu'))closeMenu()});
$('modal').addEventListener('cancel',e=>{if(composer?.pending)e.preventDefault()});
$('modal').addEventListener('close',()=>{releaseComposer();closeMenu();document.body.append($('menu'));if(returnFocus?.isConnected)returnFocus.focus({preventScroll:true});else document.querySelector('[aria-current="page"]')?.focus({preventScroll:true})});
$('modal').addEventListener('click',e=>{if(e.target===$('modal')){const r=e.target.getBoundingClientRect();if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom)closeModal()}});
window.addEventListener('resize',closeMenu);
document.addEventListener('scroll',e=>{if(e.target!==$('menu'))closeMenu()},true);
document.addEventListener('keydown',e=>{
 if(e.key==='Escape'&&!$('menu').hidden){e.preventDefault();closeMenu();menuOwner?.focus();return}
 if($('notice').open)return;
 if($('modal').open){
  if(composer&&e.key==='Enter'&&e.target.matches('input[type=text],input[type=url]')&&!e.isComposing){
   e.preventDefault();submitRecording()
  }
  return
 }
 if(e.key==='Enter'&&e.target.tagName==='INPUT'&&['text','url','time'].includes(e.target.type)){if(page===2)save();else if(page===1)document.querySelector('[data-act="apply"]').click();return}
 if(/INPUT|TEXTAREA|SELECT/.test(e.target.tagName))return;
 if(e.key==='/'&&page===0){e.preventDefault();$('find').focus()}
 if(e.key==='Escape'&&selected&&page===0)select(selected);
 if(e.target.closest('.record')&&['ArrowUp','ArrowDown'].includes(e.key)){
 e.preventDefault();const a=visible(),p=a.findIndex(r=>r.id===Number(e.target.closest('.record').dataset.id)),next=a[p+(e.key==='ArrowUp'?-1:1)];if(next){select(next.id,true);document.querySelector('.chosen .pick')?.focus({preventScroll:true})}}

});
const send=(cmd,props={})=>chrome.webview.postMessage({cmd,...props});
Object.assign(paths,{minimize:"M4 12h16",maximize:"M5 5h14v14H5z"});
let page=nav[0][0],selected=null,filter=0,query="",order="new",level="all",paused=false,toastTimer,returnFocus,menuOwner,section="storage",probe;
let records=[],logs=[],job={},plan={info:{}},fields={},changes={},hidden={},labels={},guides={},hints={},update={},prefs={theme:"dark"},diskFree="",initial=true;
const filters=['Усі','У черзі','Повні записи','Уривки','З помилкою'];
const defaultQuality=['Найкраща доступна','1080p60','1080p','720p','480p','360p','160p'];
const groups=[
 ['storage','disk','Збереження'],['video','film','Обробка відео'],
 ['twitch','monitor','Twitch'],['telegram','send','Telegram'],['language','tag','Мова'],
 ['support','heart','Підтримка проєкту'],['about','info','Про програму']
];
const transfer=()=>records.find(r=>r.current);
const pending=r=>['active','queued','paused'].includes(r.state);
const amount=n=>n==null?'—':n>=1073741824?(n/1073741824).toFixed(2).replace('.',',')+' ГБ':(n/1048576).toFixed(1).replace('.',',')+' МБ';
function dateLabel(r){
 const date=new Date(r.created);
 if(isNaN(date))return '—';
 return date.toLocaleDateString(fields.language==='uk'?'uk-UA':'en-GB',{year:'numeric',month:'2-digit',day:'2-digit'})+', '+date.toLocaleTimeString('uk-UA',{hour:'2-digit',minute:'2-digit'})
}
function visible(){
 const key=query.toLocaleLowerCase().trim();
 return records.filter(r=>(!filter||[true,pending(r)||r.state==='error',!r.clip,r.clip,r.state==='error'][filter])&&(!key||[r.title,r.channel,r.quality,r.label].join(' ').toLocaleLowerCase().includes(key)))
 .sort((a,b)=>order==='old'?a.created.localeCompare(b.created):order==='title'?a.title.localeCompare(b.title,'uk'):order==='length'?(b.duration||'').localeCompare(a.duration||''):b.created.localeCompare(a.created))
}
function shot(r){
 return r.img?`<img class="od-media" alt="" src="${esc(r.img)}">`:`<span class="noart">${icon(r.local?'folder':r.clip?'cut':'film')}</span>`
}
const thumbs=new Map(),recordIndex=new Map();
function updateRecords(m){
 const patch=m.recordsPatch;
 if(m.records){
  recordIndex.clear();
  const ids=new Set(m.records.map(r=>r.id));
  for(const id of thumbs.keys())if(!ids.has(id))thumbs.delete(id)
 }else for(const id of patch.removed){recordIndex.delete(id);thumbs.delete(id)}
 for(const r of m.records||patch.upsert){
  const thumb=thumbs.get(r.id);
  if(!r.file||thumb?.folder!==r.folder)thumbs.delete(r.id);
  else if(thumb)Object.assign(r,thumb);
  recordIndex.set(r.id,r)
 }
 records=m.records||(patch.order?patch.order.map(id=>recordIndex.get(id)):Array.from(recordIndex.values()));
 if(patch?.order){
  recordIndex.clear();
  for(const r of records)recordIndex.set(r.id,r)
 }
 renderList();renderBar();
 if($('modal').open&&$('modal').classList.contains('queueModal'))queue()
}
const observer=new IntersectionObserver(items=>{
 for(const item of items)if(item.isIntersecting){
 const id=Number(item.target.dataset.id),r=recordIndex.get(id);
 if(r?.file&&item.target.isConnected&&!thumbs.has(id)){thumbs.set(id,{folder:r.folder});send('thumb',{id})}
 observer.unobserve(item.target)
 }
});
function recordBadge(r){
 const [ic,text]=states[r.state]||['info',r.label];
 return `<span class="status od-nowrap ${r.state}">${icon(ic)}${esc(r.state==='done'&&r.label?r.label:text)}</span>`
}
function actionFor(r){
 const actions=[];
 if(r.current)actions.push(button('pause',paused?'play':'pause',paused?'Продовжити':'Зупинити','outline'));
 else if(r.state==='paused')actions.push(button('resume:'+r.id,'play','Продовжити','outline'));
 else if(r.retry)actions.push(button('retry:'+r.id,'retry','Повторити','outline'));
 if(r.file)actions.push(button('open:'+r.id,'folder','Відкрити оригінал','outline'));
 if(r.state!=='active'){
  if(pending(r))actions.push(button('remove:'+r.id,'close','Прибрати з черги','outline'));
  actions.push(button('delete:'+r.id,'trash','','ghost danger','Видалити з бібліотеки'));
 }
 return actions.join('')
}
function tick(){
 if(!$('pct'))return;
 let n=job.percent;
 $('pct').textContent=n==null?'—':n+'%';
 $('progress').style.setProperty('--level',(n||0)+'%');
 if(n!=null)$('progress').setAttribute('aria-valuenow',n);
 $('speed').textContent=paused?'Пауза':job.speed?(job.speed/1048576).toFixed(1).replace('.',',')+' МіБ/с':'';
 $('eta').textContent=paused||job.eta==null?'':'Залишилось '+stamp(job.eta)
}
function queue(){
 const rows=records.filter(pending).sort((a,b)=>Number(b.current)-Number(a.current)||a.created.localeCompare(b.created));
 modal('Черга завантажень',rows.length?rows.map(r=>`<div class="qrow od-row"><div class="od-field od-fill"><strong>${esc(r.title)}</strong>${recordBadge(r)}</div>${r.current?button('pause',paused?'play':'pause','','outline',paused?'Продовжити чергу':'Зупинити чергу'):((r.state==='paused'?button('resume:'+r.id,'play','','outline','Продовжити'):'')+button('remove:'+r.id,'close','','outline','Прибрати з черги'))}</div>`).join(''):'<p>Черга порожня. Нові завдання з’являться тут.</p>','queueModal')
}
const destinations={tg:'Тільки Telegram',both:'Диск і Telegram',disk:'Тільки диск'};
const twitchUrl=/^https:\/\/(?:www\.)?twitch\.tv\/videos\/\d+\/?(?:[?#].*)?$/i;
let composer=null;
function openComposer(){
 if($('modal').open)return;
 const quality=fields.VOD_QUALITY||defaultQuality[0];
 const dest=fields.ARCHIVE_MODE==='telegram'?'tg':fields.ARCHIVE_MODE;
 composer={source:'twitch',clip:false,localClip:false,expanded:false,pending:false,
  url:'',file:null,defaults:{quality,dest,track:fields.VOD_TRACK==='true'}};
 modal('Додати запис',`
 <div class="sourceTabs">
  <button data-act="src:twitch">${icon('link')}Посилання на Twitch</button>
  <button data-act="src:file">${icon('folder')}Файл з диска</button>
 </div>
 <div id="webInput" class="block">
  <label class="fieldLabel" for="url">Посилання на Twitch VOD</label>
  <div class="inputWrap od-row">${icon('link')}
   <input type="url" id="url" autocomplete="off" spellcheck="false" inputmode="url" placeholder="https://www.twitch.tv/videos/…">
   ${button('clearUrl','close','','ghost','Очистити посилання')}
  </div>
  <p class="sub" id="probeStatus" role="status" hidden></p>
 </div>
 <div id="fileInput" class="block" hidden>
  <span class="fieldLabel">Відеофайл</span>
  <div id="sourceFile" class="inputWrap od-row"><span id="fileName" class="od-truncate">Файл не вибрано</span>${button('pickFile','folder','Вибрати файл','outline')}</div>
 </div>
 <div class="block">
  <span id="kindLabel" class="fieldLabel">Що завантажити</span>
  <div class="kind"><button data-act="kind:all">${icon('film')}Повний запис</button><button data-act="kind:clip">${icon('cut')}Уривок</button></div>
  <div class="pair" id="times" hidden>${clipTime('from','Початок уривка')}${clipTime('to','Кінець уривка')}</div>
  <div class="pair" id="localRange" hidden>${clipTime('localStart','Початок уривка')}${clipTime('localEnd','Кінець уривка')}</div>
 </div>
 <div id="params" class="block">
  <div class="line"><span class="sub" id="defaults"></span>
   <button id="change" data-act="params" aria-controls="paramsBody"></button>
  </div>
  <div class="summary" id="summary"></div>
  <div id="paramsBody" class="block" hidden>
   <div class="pair">
    <label class="field od-field">Якість відео<select id="quality"></select></label>
    <label class="field od-field">Місце збереження<select id="dest">${Object.entries(destinations).map(([id,name])=>`<option value="${id}">${name}</option>`).join('')}</select></label>
   </div>
   ${check('follow','Докачувати до кінця ефіру',composer.defaults.track)}
   ${check('sound','Спробувати відновити звук',false)}
   ${check('skip','Пропустити повний VOD після надсилання',false)}
   <p class="sub">Зміни діятимуть лише для цього запису.</p>
  </div>
  <div class="block" id="localOptions" hidden>
   <p class="sub" id="target"></p>
   ${check('localSkip','Пропустити повний VOD після надсилання',false)}
   <div id="localLink" hidden>${field('localURL','Посилання на відповідний VOD Twitch','','url')}</div>
  </div>
 </div>
 <p id="recordError" role="alert" class="warning" hidden></p>
 <div class="formEnd od-cluster">${button('dismiss','','Скасувати','outline')}${button('submit','plus','Додати в чергу','primary')}</div>`,'addRecord');
 $('dest').value=dest;
 setQualityChoices([]);
 $('url').addEventListener('input',onUrlInput);
 $('body').oninput=clearRecordError;
 $('body').onpaste=pasteClipTime;
 $('body').onchange=refreshComposer;
 refreshComposer();
 $('modal').scrollTop=0;
}
function setQualityChoices(values){
 const quality=$('quality'),current=quality.value||composer.defaults.quality;
 const choices=[...new Set([current,...values,...defaultQuality].map(v=>v==='Best available'?defaultQuality[0]:v))];
 quality.replaceChildren(...choices.map(v=>new Option(v,v)));
}
function onUrlInput(){
 clearTimeout(probe);
 const url=$('url').value.trim();
 composer.url=url;
 $('probeStatus').hidden=true;
 document.querySelector('[data-act="clearUrl"]').hidden=!url;
 setQualityChoices([]);
 if(!twitchUrl.test(url)){send('probe',{value:''});return}
 probe=setTimeout(()=>send('probe',{value:url}),350)
}
function refreshComposer(){
 if(!composer)return;
 const local=composer.source==='file',clip=local?composer.localClip:composer.clip;
 const expanded=!local&&composer.expanded,dest=$('dest').value,quality=$('quality').value;
 const changed=dest!==composer.defaults.dest||quality!==composer.defaults.quality
  ||$('follow').checked!==composer.defaults.track||$('sound').checked||(!local&&clip&&dest!=='disk'&&$('skip').checked);
 for(const btn of document.querySelectorAll('.sourceTabs button,.kind button')){
  btn.setAttribute('aria-pressed',String(btn.dataset.act==='src:'+composer.source||btn.dataset.act==='kind:'+(clip?'clip':'all')));
 }
 $('webInput').hidden=local;$('fileInput').hidden=!local;
 $('kindLabel').textContent=local?'Що надіслати':'Що завантажити';
 $('times').hidden=local||!clip;$('localRange').hidden=!local||!clip;
 document.querySelector('[data-act="clearUrl"]').hidden=!composer.url;
 $('paramsBody').hidden=!expanded;$('change').hidden=local;
 $('change').setAttribute('aria-expanded',String(expanded));
 $('change').innerHTML=icon(expanded?'up':'sliders')+(expanded?'Згорнути параметри':'Змінити параметри');
 $('skip').closest('label').hidden=!clip||dest==='disk';
 $('localOptions').hidden=!local;$('localLink').hidden=!$('localSkip').checked;
 $('target').textContent=(composer.file?amount(composer.file.size)+' · ':'')+(fields.TG_CHANNEL||'Вкажіть канал у налаштуваннях Telegram.');
 $('defaults').textContent=local?'Надсилання файла':expanded?'Параметри завантаження':changed?'Лише для цього запису':'За налаштуваннями';
 $('summary').hidden=expanded;
 $('summary').innerHTML=local?icon('send')+'Тільки Telegram':
  icon('monitor')+'<span>'+esc(quality===defaultQuality[0]?'Найкраща якість':quality)+'</span><span class="sub">·</span>'+
  icon(dest==='tg'?'send':'disk')+'<span>'+esc(destinations[dest])+'</span>';
}
function clearRecordError(){
 $('recordError').hidden=true;
 $('body').querySelectorAll('[aria-invalid]').forEach(el=>el.removeAttribute('aria-invalid'))
}
function recordError(msg,id){
 const el=$('recordError');el.textContent=msg;el.hidden=false;
 if(id){$(id).setAttribute('aria-invalid','true');$(id).focus({preventScroll:true})}
 el.scrollIntoView({block:'nearest'});
}
function submitRecording(){
 if(!composer||composer.pending)return;
 const local=composer.source==='file';
 if(local&&!composer.file)return recordError('Спочатку виберіть файл.');
 const url=$(local?'localURL':'url').value.trim();
 if((!local||$('localSkip').checked)&&!twitchUrl.test(url))
  return recordError('Вставте посилання на запис Twitch.',local?'localURL':'url');
 const clip=local?composer.localClip:composer.clip;
 const start=local?'localStart':'from',end=local?'localEnd':'to';
 let from='00:00:00',to='';
 if(clip){
  const a=readClipTime(start),b=readClipTime(end);
  if(a.error||b.error)return recordError('Введіть години від 0 до 999, хвилини й секунди від 0 до 59.',a.error||b.error);
  from=a.value||from;to=b.value;
  if(!to&&seconds(from)===0)return recordError('Вкажіть початок або кінець уривка.',end+'H');
  if(to&&seconds(to)<=seconds(from))return recordError('Кінець уривка має бути пізніше за початок.',end+'H')
 }
 const dest=$('dest').value;
 const draft=local?{clip,from,to,skip:$('localSkip').checked,url:$('localSkip').checked?url:''}:
  {clip,from,to,url,dest,quality:$('quality').value,track:$('follow').checked,sound:$('sound').checked,
   skip:clip&&dest!=='disk'&&$('skip').checked};
 composer.pending=true;
 $('body').inert=true;
 send(local?'local':'submit',{draft})
}
function releaseComposer(){
 if(!composer)return;
 clearTimeout(probe);
 if(composer.url)send('probe',{value:''});
 if(composer.file)send('cancelFile');
 composer=null;
 $('body').inert=false;
 $('body').onpaste=$('body').oninput=$('body').onchange=null;
 $('body').replaceChildren();
 $('modal').classList.remove('addRecord')
}
function planFacts(){
 if(page!==1)return;
 $('enable').checked=!!plan.enabled;
 $('enable').disabled=plan.enabled==null;
 $('enabledState').innerHTML=plan.enabled?`<span class="status done">${icon('ok')}Активний</span>`:esc(plan.message||'Перевірка…');
 const v=plan.info||{};
 const expanded=$('planFacts').querySelector('details')?.open;
 const facts=[['monitor','Канал',fields.STREAMER_LOGIN],['calendar','Наступний запуск',v.next],['wait','Останній запуск',v.last],['retry','Повторні спроби',v.retries],...(plan.linux ? [['ok','systemd',v.timer]] : [['ok','Останній результат',v.result],['history','Наздогнати пропущений запуск',v.catch_up],['link','Дочекатися мережі',v.network]])].map(([i,k,val])=>fact(i==='history'?'wait':i,k,esc(val||'—')));
 $('planFacts').innerHTML=facts.slice(0,5).join('')+(plan.linux?'':`<details class="hint" ${expanded?'open':''}><summary>Додаткові умови запуску</summary>${facts.slice(5).join('')}</details>`);
 document.querySelector('[data-act="apply"]').disabled=$('time').value===plan.time
}
function sendSchedule(action){
 if(!$('time').value&&action!=='refresh')return issue('time','Укажіть час запуску.');
 fields.FIRST_RUN_DOWNLOADS=$('first').checked?'true':'false';
 fields.VOD_TRACK=$('track').checked?'true':'false';
 if(action!=='preferences')fields.daily_time=$('time').value;
 send('schedule',{action,changes:{daily_time:fields.daily_time,FIRST_RUN_DOWNLOADS:fields.FIRST_RUN_DOWNLOADS,VOD_TRACK:fields.VOD_TRACK}})
}
function save(){
 const en=fields.language==='en';
 if(changes.ARCHIVE_MODE===''){
  if(section!=='storage'){section='storage';settingsBody()}
  return settingsError('disk',en?'Select at least one destination: disk or Telegram.':'Вибери принаймні одне місце збереження: диск або Telegram.');
 }
 if('ALBUM_SIZE' in changes&&!/^([1-9]|10)$/.test(changes.ALBUM_SIZE)){
  if(section!=='video'){section='video';settingsBody()}
  return settingsError('ALBUM_SIZE',en?'Enter a whole number from 1 to 10 for the album size.':'Кількість частин в альбомі має бути цілим числом від 1 до 10.');
 }
 send('save',{changes})
}
function settingsError(id,text){
 const problem=$('problem');
 problem.hidden=false;problem.textContent=text;
 $(id).closest('.setting,.check').after(problem);
 $(id).focus();
}
function aboutBody(){
 const groups=[
  ['Telegram', [['project_chat','chat','Написати розробнику'],['project_channel','send','Telegram-канал']],
    'Пишіть приватно або стежте за новинами й оновленнями програми в каналі.'],
  ['Зворотний зв’язок на GitHub', [['bug','error','Повідомити про помилку'],['idea','idea','Запропонувати покращення']],
    'Звернення на GitHub публічні. Не додавайте ключі чи особисті дані.'],
  ['Довідка та проєкт', [['manual','book','Посібник'],['github','code','GitHub']]],
  ['Ліцензії', [['license','license','Ліцензія GPL-3.0'],['licenses','library','Сторонні компоненти']]],
 ];
 const link=([key,glyph,text])=>`<button type="button" class="aboutLink" data-act="about:${key}">
  ${icon(glyph)}<span>${text}</span>${icon(key==='licenses'?'folder':'external')}</button>`;
 return `<div class="aboutSummary">
  <div class="od-row">${mark}<strong>${esc(document.title)}</strong></div>
  <div id="updateActions" class="od-cluster"></div><p id="updateText" class="sub"></p>
 </div>
 <div class="aboutGrid">${groups.map(([title,actions,hint])=>`<section class="aboutGroup">
  <h3>${title}</h3>${actions.map(link).join('')}${hint?`<p class="sub">${hint}</p>`:''}
 </section>`).join('')}</div><small class="sub">© 2026 keleriuss</small>`
}
function supportBody(){
 const options=[
  ['jar','heart','monobank','Підтримайте розробку архіватора внеском у банку monobank.','Підтримати через monobank'],
  ['star','star','GitHub','На сторінці проєкту натисніть Star. Для цього потрібно увійти в GitHub.','Поставити зірку на GitHub']
 ];
 return `<div class="supportGrid">${options.map(([key,glyph,name,description,action])=>`
  <section class="aboutGroup supportItem">
   <h3>${icon(glyph)}${name}</h3><p class="sub">${description}</p>
   ${button('about:'+key,'external',action,'outline')}
  </section>`).join('')}</div>`
}
function settingsBody(){
 document.querySelectorAll('.side button').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.act==='section:'+section)));
 const val=k=>changes[k]??fields[k]??'';
 const config=(key,title,kind='text',action='')=>{
 const caption=esc(title||labels[key]),hint=hints[key];
 const accessible=fields.language==='en'?'Help':'Довідка';
 const help=hint?`<button type="button" class="fieldHelp" data-act="hint:${key}" aria-label="${accessible} · ${caption}" title="${accessible}" aria-controls="hint-${key}" aria-expanded="false">${icon('info')}</button>`:'';
 return `<div class="setting"><div class="od-row"><div class="field od-field">
  <div class="fieldTitle"><label for="${key}">${caption}</label>${help}</div>
  <input type="${kind}" id="${key}" value="${esc(val(key))}" ${hidden[key]?'placeholder="••••••••"':''} autocomplete="off">
 </div>${action}</div>${hint?`<p class="fieldNote sub" id="hint-${key}" hidden>${esc(hint)}</p>`:''}</div>`
 };
 const browse=(k,t)=>config(k,t,'text',button('browse:'+k,'folder','','outline','Вибрати…'));
 const flag=k=>check(k,esc(labels[k]),val(k)==='true');
 const title=groups.find(x=>x[0]===section)[2];
 const connection=section==='twitch'||section==='telegram';
 const heading=connection?`<div class="connectionHeading"><h2>${title}</h2>${button('help:'+title,'info','Де отримати ключі?','ghost')}</div>
 <section class="guide" id="guide${title}" hidden>${(guides[title]||[]).map(t=>`<p>${esc(t)}</p>`).join('')}${button('about:'+title,'external','Відкрити сайт','outline')}</section>`:`<h2>${title}</h2>`;
 const mode=val('ARCHIVE_MODE');
 const bodies={
 storage:check('disk','Зберігати оригінал на диску',['both','disk'].includes(mode))+browse('ARCHIVE_DIR','Папка повних записів')+check('tg','Надсилати в Telegram',['both','telegram'].includes(mode))+browse('DOWNLOAD_DIR','Папка завантажень')+'<p class="sub" id="free">'+esc(diskFree)+'</p>'+flag('DELETE_AFTER_UPLOAD'),
 video:`<label class="field od-field"><span>Якість відео</span><select id="VOD_QUALITY">${[...new Set([...defaultQuality,val('VOD_QUALITY')])].map(v=>`<option ${val('VOD_QUALITY')===v?'selected':''}>${esc(v)}</option>`).join('')}</select></label>`+flag('VOD_TRACK')+config('PART_TARGET_MB',null,'number')+config('PART_HARD_MB',null,'number')+config('ALBUM_SIZE','Кількість частин в альбомі','number'),
 twitch:config('STREAMER_LOGIN')+config('TWITCH_CLIENT_ID')+config('TWITCH_CLIENT_SECRET',null,'password')+browse('TWITCH_COOKIES'),
 telegram:config('TG_API_ID')+config('TG_API_HASH',null,'password')+config('TG_PHONE',null,'tel',button('login:phone','','Увійти в Telegram','outline'))+config('TG_CHANNEL',null,'text',button('login:channel','','Вибрати канал','outline'))+flag('TG_NOTIFY_SELF'),
 language:tabs('language',[['uk','Українська'],['en','English']],fields.language),
 support:supportBody(),
 about:aboutBody()
 };
 $('options').innerHTML=heading+bodies[section]+errorLine+(['about','language','support'].includes(section)?'':saveRow('save','Зберегти'));
 $('options').oninput=e=>{
 const el=e.target;
 if(['disk','tg','ALBUM_SIZE'].includes(el.id))$('problem').hidden=true;
 if(['disk','tg'].includes(el.id))changes.ARCHIVE_MODE=$('disk').checked?($('tg').checked?'both':'disk'):$('tg').checked?'telegram':'';
 else if(el.id)changes[el.id]=el.type==='checkbox'?String(el.checked):el.value;
 };
 updateAbout()
}
function updateAbout(){
 const host=$('updateOffer'),en=fields.language==='en';
 const install=button('about:install','download',en?'Update':'Оновити','primary');
 host.hidden=!(update.installing||update.offer&&update.download&&!update.busy);
 host.innerHTML=host.hidden?'':update.installing?esc(update.text):
  '<strong>'+esc((en?'New version available: ':'Доступна нова версія ')+update.version)+'</strong>'
  +install+button('about:later','',en?'Later':'Пізніше','outline');
 if(!$('updateText'))return;
 $('updateText').textContent=update.text||'';
 $('updateActions').innerHTML=button('about:update','retry','Перевірити оновлення','outline')+(update.version?button('about:notes','external','Докладніше','outline'):'')+(update.download&&!update.busy?install:'');
 $('updateActions').querySelector('button').disabled=!!update.busy
}

function showPrompt(p){
 const d=$('notice'), box=$('noticeBody'), entry=['password','text'].includes(p.kind);
 box.innerHTML=`<form class="od-stack formBody" autocomplete="off"><h2>${esc(p.title)}</h2><p class="message">${esc(p.message)}</p>
 ${entry?`<input type="${p.kind}" id="reply" required autocomplete="off">`:''}
 ${p.kind==='channels'?'<input type="search" id="channelSearch" placeholder="Пошук"><select size="6" id="channelResults"></select>':''}
 <div class="formEnd od-cluster">${p.kind==='notice'?'':button('cancelPrompt','','Скасувати','outline')}<button class="btn primary" type="submit">${p.kind==='confirm'?'Так':'Гаразд'}</button></div></form>`;
 if(p.kind==='channels'){
 const refresh=()=>{
 const q=$('channelSearch').value.toLowerCase().trim();
 $('channelResults').innerHTML=p.choices.filter(row=>row.join(' ').toLowerCase().includes(q)).map(([n,name,id])=>`<option value="${esc(id)}">${esc(n)} · ${esc(name||id)}</option>`).join('');
 $('channelResults').selectedIndex=0
 };$('channelSearch').oninput=refresh;refresh()
 }
 const answer=value=>{send('answer',{id:p.id,value});d.close();box.replaceChildren();if(page===1)planFacts()};
 d.oncancel=e=>{e.preventDefault();answer(null)};
 box.querySelector('[data-act="cancelPrompt"]')?.addEventListener('click',()=>answer(null));
 box.querySelector('form').onsubmit=e=>{e.preventDefault();answer(entry?$('reply').value:p.kind==='channels'?$('channelResults').value:true)};
 d.showModal();(box.querySelector('input')||box.querySelector('[type="submit"]')).focus()
}
let dictionary={};
const english={
 "Чергу зупинено": "Queue paused",
 "Усі записи": "All records",
 "Додаткові умови запуску": "Additional run conditions",
 "Диск і Telegram": "Disk and Telegram",
 "Тільки диск": "Disk only",
 "Тільки Telegram": "Telegram only",
 "Надіслати файл у Telegram": "Send a file to Telegram",
 "Відеофайл": "Video file",
 "Файл не вибрано": "No file selected",
 "Уривок та інші параметри": "Clip and other options",
 "Надіслати уривок": "Send a clip",
 "Ці параметри діятимуть для наступних завантажень у цьому вікні.": "Use these preferences for subsequent downloads in this window.",
 "Черга завантажень": "Download queue",
 "Черга порожня. Нові завдання з’являться тут.": "The queue is empty. New jobs will appear here.",
 "Подій за цим фільтром немає.": "No events match this filter.",
 "Подія": "Event",
 "Увага": "Warning",
 "Тема": "Theme",
 "Пошук у бібліотеці": "Search library",
 "Показати ще": "Show more",
 "Показати попередні": "Show previous",
 "Завантажити наявні записи під час першого запуску": "Download existing videos on the first run",
 "Активний": "Enabled",
 "Канал": "Channel",
 "Останній результат": "Last result",
 "Завантаження": "Downloading",
 "Скинути фільтри": "Clear filters",
 "Місце збереження": "Destination",
 "Тривалість": "Duration",
 "Обсяг запису": "Range",
 "Додати запис": "Add recording",
 "Посилання на Twitch VOD": "Twitch VOD URL",
 "Очистити посилання": "Clear URL",
 "Перебіг завантаження": "Download progress",
 "год":"h","хв":"min","с":"s","Години":"Hours","Хвилини":"Minutes","Секунди":"Seconds",
 "Вставте число або час у форматі ГГ:ХХ:СС.":"Paste a number or a time in HH:MM:SS format.",
 "Введіть години від 0 до 999, хвилини й секунди від 0 до 59.":"Enter hours from 0 to 999 and minutes and seconds from 0 to 59.",
 "Вкажіть початок або кінець уривка.":"Enter a start or end time for the clip.",
 "Кінець уривка має бути пізніше за початок.":"The end time must be later than the start time.",
 "Згорнути параметри": "Collapse options",
 "Скористайтеся кнопкою «Додати запис» угорі.": "Use the Add recording button above.",
 "Що завантажити": "What to download",
 "Що надіслати": "What to send",
 "Змінити параметри": "Change options",
 "За налаштуваннями": "Using defaults",
 "Лише для цього запису": "For this recording only",
 "Зміни діятимуть лише для цього запису.": "Changes only apply to this recording.",
 "Найкраща якість": "Best quality",
 "Надсилання файла": "File upload",
 "Додати в чергу": "Add to queue",
 "Початок уривка": "Clip start",
 "Кінець уривка": "Clip end",
 "Якість відео": "Video quality",
 "Кількість частин в альбомі": "Parts per album",
 "Відкрити сайт": "Open website",
 "Довідка": "Help",
 "Зберегти": "Save",
 "Вимкнено": "Disabled",
 "Відновлення звуку": "Restore audio",
 "Докачувати до кінця ефіру": "Follow until the end of the stream",
 "Застосувати": "Apply",
 "Збережено": "Saved",
 "Скасувати завдання": "Cancel task",
 "Зупинити чергу": "Pause queue",
 "Продовжити чергу": "Resume queue",
 "Залишилось": "Remaining",
 "Бібліотека порожня": "Your library is empty",
 "Немає активних завдань": "No active jobs",
 "За цим запитом немає записів": "No matching recordings",
 "Прибрати з черги?": "Remove from queue?",
 "Файл з диска": "Local file",
 "Обробка відео": "Video processing",
 "Додаткові параметри": "Advanced options",
 "Канали з правом публікації": "Channels you can publish to",
 "Збереження": "Storage",
 "Введіть назву": "Enter a name",
 "Усі": "All",
 "Уривки": "Clips",
 "Стан": "Status",
 "Запис": "Recording",
 "Розмір": "Size",
 "Розклад": "Schedule",
 "Журнал": "Log",
 "Нове завантаження": "New download",
 "Пошук": "Search",
 "Бібліотека": "Library",
 "Тільки на диск": "Disk only",
 "Перевірити розклад": "Check schedule",
 "Додати до черги": "Add to queue",
 "Налаштування": "Settings",
 "Повні записи": "Full recordings",
 "Повний запис": "Full recording",
 "Перевірка…": "Checking…",
 "Тільки в Telegram": "Telegram only",
 "Завантажити": "Download",
 "Додатково": "Advanced",
 "Планувальник": "Task scheduler",
 "Докладніше": "Details",
 "Посібник": "Guide",
 "Ліцензія GPL-3.0": "GPL-3.0 license",
 "Перевірити канал": "Check channel",
 "З’єднання": "Connection",
 "Оновити": "Refresh",
 "Перевірити оновлення": "Check for updates",
 "Спочатку виберіть файл.": "Choose a file first.",
 "Мова": "Language",
 "Підтримайте розробку архіватора внеском у банку monobank.": "Make a contribution through monobank to support development.",
 "На сторінці проєкту натисніть Star. Для цього потрібно увійти в GitHub.": "Sign in to GitHub and click Star on the project page.",
 "Як у Windows": "Use Windows setting",
 "Тема": "Theme",
 "Світла": "Light",
 "Темна": "Dark",
 "Де отримати ключі?": "Where do I get the keys?",
 "Відкрити сайт": "Open website",
 "Прибрати з черги": "Remove from queue",
 "Надсилати в Telegram": "Send to Telegram",
 "Сторонні компоненти": "Third-party components"
};
function translate(root){
 if(fields.language!=='en'||root.nodeType!==1)return;
 const t=s=>dictionary[s]||english[s]||s;
 const walk=document.createTreeWalker(root,NodeFilter.SHOW_TEXT);
 let n;while(n=walk.nextNode()){
 if(!n.parentElement.matches('.path > span,.desc .clip')&&n.parentElement.closest('.desc,.message,.jump,.path,.fullName,script,style,svg'))continue;
 const key=n.data.trim();if(key&&t(key)!==key)n.data=n.data.replace(key,t(key))
 }
 for(const e of [root,...root.querySelectorAll('[aria-label],[placeholder],[title]')]){
 for(const a of ['aria-label','placeholder','title'])if(e.hasAttribute(a)){
 let v=e.getAttribute(a);if(t(v)!==v)e.setAttribute(a,t(v))
 }}
}
new MutationObserver(ms=>{if(fields.language==='en')for(const m of ms)for(const n of m.addedNodes)translate(n.nodeType===3?n.parentElement||document.body:n)}).observe(document.body,{subtree:true,childList:true});
// The initial transfer snapshot follows settings, library and schedule.
let firstFramePending=true;
function presentWindow(){
 if(!firstFramePending||initial)return;
 firstFramePending=false;
 document.fonts.ready.then(()=>requestAnimationFrame(()=>requestAnimationFrame(()=>
  chrome.webview.postMessage('present'))))
}
chrome.webview.addEventListener('message',({data:m})=>{
 if(m.dictionary){dictionary=m.dictionary;translate(document.body)}
 if(m.settings){
 const prevLang=fields.language;fields=m.settings;hidden=m.protected;labels=m.labels;guides=m.guides;hints=m.hints;changes={};
 document.documentElement.lang=fields.language;
 theme(fields.theme);
 if(initial||prevLang!==fields.language){initial=false;go(page)}
 else if(page===2)settingsBody();
 }
 if(m.records||m.recordsPatch)updateRecords(m);
 if(m.transfer){job=m.transfer;paused=job.paused;renderBar();presentWindow()}
 if(m.logs||m.logsPatch){
  if(m.logs)logs=m.logs;
  else{const {prepend,drop}=m.logsPatch;logs=prepend.concat(logs.slice(0,logs.length-drop))}
  if(page===3)renderEvents()
 }
 if(m.schedule){plan=m.schedule;planFacts()}
 if(m.appearance){
  fields.theme=m.appearance.theme;
  theme(fields.theme)
 }
 if(m.update){update=m.update;updateAbout()}
 if(m.status)toast(m.status);
 if(m.diskFree){diskFree=m.diskFree;if($('free'))$('free').textContent=diskFree}
 if(m.error){if(composer)recordError(m.error);else toast(m.error)}
 if(m.submissionFinished&&composer){composer.pending=false;$('body').inert=false}
 if(m.prompt)showPrompt(m.prompt);
 if(m.picked)for(const [k,v] of Object.entries(m.picked)){changes[k]=v;if($(k))$(k).value=v}
 if(m.file&&composer){
  composer.file=m.file;$('fileName').textContent=m.file.name;$('fileName').title=m.file.name;
  clearRecordError();refreshComposer()
 }
 if(m.quality&&composer&&m.quality.url&&m.quality.url===composer.url){
  setQualityChoices(m.quality.values);
  $('probeStatus').textContent=m.quality.message||'';$('probeStatus').hidden=!m.quality.message;
  refreshComposer()
 }
 if(m.submitted){
  if(composer)composer.pending=false;
  closeModal();filter=1;query='';go(0);toast('Відео додано до черги.')
 }
 if(m.saved)toast('Налаштування збережено');
 if(m.thumb){
 const {id,src,size}=m.thumb,r=recordIndex.get(id);
 if(r?.file){
  thumbs.set(id,{folder:r.folder,img:src,size});Object.assign(r,thumbs.get(id));
  const el=$('rec-'+id)?.closest('article');
  if(el){el.querySelector('.preview').innerHTML=shot(r);for(const cell of el.querySelectorAll('.size,.detailSize'))cell.textContent=amount(size)}
 }
 }
});
const header=document.querySelector('.header');
header.addEventListener('mousedown',e=>{if(!e.button&&!e.target.closest('button,nav'))chrome.webview.postMessage(e.detail===2?'maximize':'drag')});
document.addEventListener('keydown',e=>{if(e.key==='Tab'&&e.ctrlKey&&!$('modal').open&&!$('notice').open){e.preventDefault();const i=nav.findIndex(([id])=>id===page);go(nav[(i+(e.shiftKey?-1:1)+nav.length)%nav.length][0])}});
send('ready');
})();
