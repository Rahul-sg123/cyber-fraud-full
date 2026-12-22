(() => {
  const get = id => document.getElementById(id);
  const preview = get('file-preview');
  if (!preview) return;
  const body = get('file-body');
  const make = (tag, text='') => {
    const el=document.createElement(tag);
    el.textContent=text;
    return el;
  };
  preview.onclose=()=>body.replaceChildren();
  async function inspect({name,url,mime,file}) {
    get('file-title').textContent=name;
    body.replaceChildren();
    preview.showModal();
    if (mime==='text/plain') {
      const pre=make('pre','Loading…');
      body.append(pre);
      try {
        const blob=file || await fetch(url).then(r=>{
          if (!r.ok || r.redirected) throw Error();
          return r.blob();
        });
        pre.textContent=await blob.slice(0,100000).text();
        if(blob.size>100000) pre.append('\n… Preview limited to 100 KB.');
      } catch {pre.textContent='Preview unavailable. Refresh this page to retry.';}
      return;
    }
    const tag=mime.startsWith('image/')?'img':mime.startsWith('audio/')?'audio':
      mime.startsWith('video/')?'video':mime==='application/pdf'?'iframe':null;
    if(!tag) {
      body.append(make('p','Browser preview unavailable. The original file will be included.'));
      return;
    }
    const player=make(tag);
    player.controls=true;
    player.title=name;
    player.onerror=()=>player.replaceWith(make('p','This file cannot be displayed in your browser.'));
    player.src=url;
    body.append(player);
  }
  document.addEventListener('click',event=>{
    const button=event.target.closest('[data-preview]');
    if(button) inspect({...button.dataset,url:button.dataset.preview});
  });
  const input=get('uploads');
  if(!input) return;
  const form=get('complaint'), review=get('review-report-dialog'), zone=get('dropzone');
  const items=[];
  function card(item,editable) {
    const tile=make('div');
    tile.className='file-card';
    if(item.mime.startsWith('image/')){
      const img=make('img');
      img.src=item.url;
      img.alt='';
      tile.append(img);
    } else tile.append(make('strong',item.name.split('.').pop().slice(0,7).toUpperCase()));
    tile.append(make('b',item.name),make('small',Math.ceil(item.file.size/1024)+' KB'));
    const actions=make('div');
    actions.className='suggest';
    const button=make('button','Preview');
    button.type='button';
    button.className='light';
    button.onclick=()=>inspect(item);
    actions.append(button);
    if(editable){
      const remove=make('button','Remove');
      remove.type='button';
      remove.className='light';
      remove.onclick=()=>{
        items.splice(items.indexOf(item),1);
        URL.revokeObjectURL(item.url);
        render();
      };
      actions.append(remove);
    }
    tile.append(actions);
    return tile;
  }
  function render(message=''){
    const list=new DataTransfer();
    items.forEach(i=>list.items.add(i.file));
    input.files=list.files;
    get('file-error').textContent=message;
    get('file-count').textContent=items.length?items.length+' of 8 files':'Optional';
    get('file-list').replaceChildren(...items.map(i=>card(i,true)));
  }
  function add(files){
    const incoming=Array.from(files);
    const total=items.reduce((n,i)=>n+i.file.size,0)+incoming.reduce((n,f)=>n+f.size,0);
    if(items.length+incoming.length>8 || total>50*1024**2 || incoming.some(f=>!f.size || f.size>20*1024**2))
      return render('Selection skipped. Choose up to 8 non-empty files within the size limits.');
    for(const file of incoming){
      const mime=/\.(txt|csv|log|json|md)$/i.test(file.name)?'text/plain':file.type;
      items.push({file,name:file.name,mime,url:URL.createObjectURL(file)});
    }
    render();
  }
  input.onchange=()=>add(input.files);
  zone.ondragover=e=>{e.preventDefault();zone.classList.add('over');};
  zone.ondragleave=()=>zone.classList.remove('over');
  zone.ondrop=e=>{e.preventDefault();zone.classList.remove('over');add(e.dataTransfer.files);};
  form.onsubmit=e=>{
    if(e.submitter===get('submit-report') && review.open){
      e.submitter.disabled=true;
      e.submitter.textContent='Submitting…';
      return;
    }
    e.preventDefault();
    const fields=get('review-fields');
    fields.replaceChildren();
    form.querySelectorAll('.fields input,textarea').forEach(control=>{
      fields.append(make('small',control.labels[0].firstChild.textContent),
                    make('div',control.value.replace(/^(\d{4}-\d\d-\d\d)T/,'$1 ')));
    });
    get('review-files').replaceChildren(...(items.length?items.map(i=>card(i,false)):[make('p','No files attached.')]));
    review.showModal();
  };
})();
