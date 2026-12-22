const $ = s => document.querySelector(s);
const all = s => document.querySelectorAll(s);

all('[name=role]').forEach(r => r.onchange = () => {
  const email = r.value + '@cyberguard.demo', password = r.value + '123';
  r.form.email.value = email;
  r.form.password.value = password;
  $('#credentials').textContent = email + ' · ' + password;
});
if ($('#sample')) $('#sample').onclick = () => {
  const values = {src:'DEMO100', dst:'DEMO200', stamp:'2026-09-15T10:30',
    amount:25000, phone:'9000000100', title:'Impersonation scam',
    description:'A caller posing as my bank asked me to transfer funds to a holding account.'};
  for (const [key,value] of Object.entries(values)) $('[name='+key+']').value = value;
};
function filterCases() {
  const term = $('#search').value.trim().toLowerCase();
  const status = $('[data-filter].active').dataset.filter;
  let count = 0;
  all('[data-status]').forEach(row => {
    row.hidden = (status !== 'All' && status !== row.dataset.status) ||
      !(row.textContent+row.dataset.find).toLowerCase().includes(term);
    if (!row.hidden) count++;
  });
  $('#empty').hidden = !!count;
}
if ($('#search')) $('#search').oninput = filterCases;
all('[data-filter]').forEach(b => b.onclick = () => {
  $('[data-filter].active').classList.remove('active');
  b.classList.add('active');
  filterCases();
});
all('[data-node]').forEach(b => b.onclick = () => document.getElementById(b.dataset.node).showModal());
all('.close').forEach(b => b.onclick = () => b.closest('dialog').close());
all('[name=account]').forEach(box => box.onchange = () => {
  $('[data-node="'+box.value+'"]').classList.toggle('selected',box.checked);
});
all('[data-select]').forEach(b => b.onclick = () => {
  b.closest('dialog').close();
  $('[name=account][value="'+b.dataset.select+'"]').click();
});
all('[data-prompt]').forEach(b => b.onclick = () => {
  const input = $('[name=question]');
  input.value = b.textContent;
  input.focus();
});
document.addEventListener('submit', e => {
  const action = e.submitter?.value;
  if (action === 'complete' && !$('[name=reviewed]').checked) {
    e.preventDefault();
    alert('Confirm that you reviewed the money flow before closing.');
  }
  if (action === 'risk' && !$('[name=account]:checked')) {
    e.preventDefault();
    alert('Select at least one eligible account.');
  }
  if (['complete','unmatched','verify'].includes(action) &&
      !confirm(action === 'verify' ? 'Confirm this transfer as fraudulent and record your decision?' : 'Complete and lock this case?')) e.preventDefault();
  if (action === 'ask') e.submitter.textContent = 'Searching evidence…';
});
document.querySelector('#answer')?.scrollIntoView({block:'nearest'});

const ledger = $('#ledger');
if (ledger) {
  let checking = false;
  async function refreshLedger() {
    if (document.hidden || checking) return;
    checking = true;
    try {
      const response = await fetch('/ledger-revision', {cache:'no-store'});
      if (!response.ok || response.redirected) throw new Error();
      const {revision} = await response.json();
      if (String(revision) !== ledger.dataset.revision) {
        const latest = await fetch(location.href, {cache:'no-store'});
        if (!latest.ok || latest.redirected) throw new Error();
        const page = new DOMParser().parseFromString(await latest.text(), 'text/html');
        const current = page.querySelector('#ledger');
        if (!current) throw new Error();
        for (const selector of ['.heading', '.summary', '#ledger-results']) {
          $(selector).replaceWith(page.querySelector(selector));
        }
        ledger.dataset.revision = current.dataset.revision;
      }
      $('#sync-status').textContent = 'Live · Complaint records';
    } catch {
      $('#sync-status').textContent = 'Updates paused · Refresh to reconnect';
    } finally {
      checking = false;
    }
  }
  setInterval(refreshLedger, 5000);
  document.addEventListener('visibilitychange', refreshLedger);
}
const map = $('#network');
if (map) {
  const box = map.viewBox.baseVal;
  const width = box.width, height = box.height;
  const contacts = new Map();
  let zoom = 1, dragged = false;
  function change(factor, x=box.x+box.width/2, y=box.y+box.height/2) {
    const next = Math.min(6,Math.max(.55,zoom*factor));
    box.x = x+(box.x-x)*zoom/next;
    box.y = y+(box.y-y)*zoom/next;
    zoom = next;
    box.width = width/zoom;
    box.height = height/zoom;
    $('#scale').value = Math.round(zoom*100)+'%';
  }
  all('[data-zoom]').forEach(b => b.onclick = () => {
    switch (b.dataset.zoom) {
      case 'fit': change(1/zoom); box.x=box.y=0; break;
      case 'full': document.fullscreenElement ? document.exitFullscreen() : map.parentElement.requestFullscreen(); break;
      default: change(b.dataset.zoom==='in'?1.3:1/1.3);
    }
  });
  document.addEventListener('fullscreenchange',()=>{
    $('[data-zoom=full]').textContent=document.fullscreenElement?'Collapse':'Expand';
  });
  const point = e => new DOMPoint(e.clientX,e.clientY).matrixTransform(map.getScreenCTM().inverse());
  map.addEventListener('wheel', e=>{
    e.preventDefault();
    const p=point(e);
    change(e.deltaY<0?1.15:1/1.15,p.x,p.y);
  },{passive:false});
  map.onpointerdown=e=>{
    dragged=false;
    contacts.set(e.pointerId,e);
    e.target.setPointerCapture(e.pointerId);
  };
  map.onpointermove=e=>{
    const last=contacts.get(e.pointerId);
    if(!last) return;
    const dx=e.clientX-last.clientX,dy=e.clientY-last.clientY;
    if(!dragged && Math.hypot(dx,dy)<4) return;
    dragged=true;
    contacts.set(e.pointerId,e);
    const other=[...contacts.values()].find(p=>p.pointerId!==e.pointerId);
    if(other){
      const dist=p=>Math.hypot(other.clientX-p.clientX,other.clientY-p.clientY);
      const a=point(e),b=point(other);
      change(dist(e)/Math.max(1,dist(last)),(a.x+b.x)/2,(a.y+b.y)/2);
    } else {
      const scale=map.getScreenCTM().a;
      box.x-=dx/scale; box.y-=dy/scale;
    }
  };
  map.onpointerup=map.onpointercancel=e=>contacts.delete(e.pointerId);
  map.addEventListener('click',e=>{if(dragged && e.detail) e.stopPropagation();},true);
  all('[data-transfer]').forEach(g=>g.onclick=()=>document.getElementById('tx-'+g.dataset.transfer).showModal());
  all('[data-open]').forEach(b=>b.onclick=()=>{
    b.closest('dialog').close();
    document.getElementById(b.dataset.open).showModal();
  });
  all('#network [role=button]').forEach(g=>g.onkeydown=e=>{
    if(e.key==='Enter'||e.key===' '){e.preventDefault();g.onclick();}
  });
}
all('[data-review]').forEach(b=>b.onclick=()=>document.getElementById(b.dataset.review).showModal());
