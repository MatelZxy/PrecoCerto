/* Progressive UI: the server keeps the original routes, payloads and pricing. */
const sidebar = document.querySelector('.sidebar');
// The server decides password strength; JavaScript only presents its warning.
const passwordNotice=document.querySelector('[data-password-warning]');
const passwordDialog=document.querySelector('#password-warning');
if(passwordNotice&&passwordDialog&&typeof passwordDialog.showModal==='function'){
  passwordDialog.querySelector('[data-password-message]').textContent=passwordNotice.querySelector('span').textContent;
  passwordNotice.hidden=true;
  passwordDialog.showModal();
  passwordDialog.querySelector('[data-close-password-warning]').focus();
  passwordDialog.querySelector('[data-close-password-warning]').addEventListener('click',()=>passwordDialog.close());
  passwordDialog.addEventListener('close',()=>document.querySelector('input[type=password]')?.focus());
}
const toggle = document.querySelector('.menu-toggle');
const scrim = document.querySelector('.menu-scrim');
function menu(open) {
  sidebar?.classList.toggle('is-open',open);
  document.body.classList.toggle('menu-open',open);
  const workspace=document.querySelector('.workspace');
  if(workspace)workspace.inert=open;
  if(sidebar){
    if(open){sidebar.setAttribute('role','dialog');sidebar.setAttribute('aria-modal','true');sidebar.setAttribute('aria-label','Navegação');}
    else{sidebar.removeAttribute('role');sidebar.removeAttribute('aria-modal');sidebar.removeAttribute('aria-label');}
  }
  toggle?.setAttribute('aria-expanded',String(open));
  if (scrim) scrim.hidden = !open;
  (open ? sidebar?.querySelector('.close-menu') : toggle)?.focus();
}
toggle?.addEventListener('click',()=>menu(!sidebar.classList.contains('is-open')));
document.querySelector('.close-menu')?.addEventListener('click',()=>menu(false));
scrim?.addEventListener('click',()=>menu(false));
document.addEventListener('keydown',event=>{
  if (event.key==='Escape') {
    if (sidebar?.classList.contains('is-open')) menu(false);
    document.querySelectorAll('.profile-menu[open]').forEach(item=>{item.open=false;item.querySelector('summary').focus();});
  }
  if (event.key==='Tab' && sidebar?.classList.contains('is-open')) {
    const links=[...sidebar.querySelectorAll('a,button')], first=links[0], last=links.at(-1);
    if (event.shiftKey && document.activeElement===first) {event.preventDefault();last.focus();}
    else if (!event.shiftKey && document.activeElement===last) {event.preventDefault();first.focus();}
  }
});
matchMedia('(max-width:767px)').addEventListener('change',()=>{
  sidebar?.classList.remove('is-open');document.body.classList.remove('menu-open');
  const workspace=document.querySelector('.workspace');if(workspace)workspace.inert=false;
  if(sidebar){sidebar.removeAttribute('role');sidebar.removeAttribute('aria-modal');sidebar.removeAttribute('aria-label');}
  toggle?.setAttribute('aria-expanded','false');if(scrim)scrim.hidden=true;
});
document.addEventListener('click',event=>document.querySelectorAll('.profile-menu[open]').forEach(item=>{if(!item.contains(event.target))item.open=false;}));
document.querySelectorAll('.notice-close').forEach(button=>button.addEventListener('click',()=>button.closest('.notice').remove()));

document.querySelectorAll('table').forEach((table,index)=>{
  const headings=[...table.querySelectorAll('thead th')].map(th=>th.textContent.trim());
  table.classList.add('mobile-cards');table.setAttribute('role','table');
  table.querySelectorAll('thead,tbody').forEach(group=>group.setAttribute('role','rowgroup'));
  table.querySelectorAll('tr').forEach(row=>row.setAttribute('role','row'));
  table.querySelectorAll('th').forEach(th=>{
    th.scope='col';th.setAttribute('role','columnheader');
    if(/custo|preço|estoque|quantidade|margem|lucro|acréscimo/i.test(th.textContent))th.classList.add('numeric');
  });
  table.querySelectorAll('tbody tr').forEach(row=>[...row.cells].forEach((cell,i)=>{
    cell.dataset.label=headings[i]||'';cell.setAttribute('role','cell');
    if(/^Ações?$|^Ação$/i.test(headings[i]||''))cell.classList.add('actions-cell');
    if(/custo|preço|estoque|quantidade|margem|lucro|acréscimo/i.test(headings[i]||''))cell.classList.add('numeric');
  }));
  if(!table.querySelector('caption')){const caption=table.createCaption();caption.className='sr-only';caption.textContent=table.closest('section')?.querySelector('h2')?.textContent||document.querySelector('h1')?.textContent||'Dados';}
  if(!document.body.matches('.page-lista_insumos,.page-lista_produtos'))return;
  const toolbar=document.createElement('div');toolbar.className='filter-toolbar';
  const field=document.createElement('div');field.className='field';
  const label=document.createElement('label');label.htmlFor=`table-search-${index}`;label.textContent='Pesquisar por nome';
  const search=document.createElement('input');search.type='search';search.id=label.htmlFor;search.placeholder='Digite para filtrar';search.autocomplete='off';
  const status=document.createElement('span');status.className='filter-status';status.setAttribute('role','status');
  const empty=document.createElement('p');empty.className='no-results';empty.hidden=true;empty.textContent='Nenhum resultado. Tente outro nome.';
  field.append(label,search);toolbar.append(field,status);
  const wrapper=table.closest('.tabela-responsiva,.table-region')||table;wrapper.before(toolbar);wrapper.after(empty);
  const rows=[...table.querySelectorAll('tbody tr')];
  const normalize=value=>value.normalize('NFD').replace(/[\u0300-\u036f]/g,'').toLocaleLowerCase('pt-BR');
  function filter(){const query=normalize(search.value.trim());let visible=0;rows.forEach(row=>{row.hidden=!normalize(row.cells[0].textContent).includes(query);if(!row.hidden)visible++;});status.textContent=`${visible} de ${rows.length} registros`;empty.hidden=visible!==0;}
  search.addEventListener('input',filter);filter();
});
const dialog=document.querySelector('#confirm-delete');let pending=null;
dialog?.querySelector('[data-cancel-delete]')?.addEventListener('click',()=>{pending=null;dialog.close();});
dialog?.querySelector('[data-confirm-delete]')?.addEventListener('click',()=>{const form=pending;pending=null;dialog.close();if(form){form.dataset.confirmed='true';form.requestSubmit();}});
dialog?.addEventListener('cancel',()=>{pending=null;});
document.querySelectorAll('form').forEach(form=>form.addEventListener('submit',event=>{
  if(form.action.includes('/deletar_')&&form.dataset.confirmed!=='true'){
    if(dialog&&typeof dialog.showModal==='function'){event.preventDefault();pending=form;dialog.showModal();dialog.querySelector('[data-cancel-delete]').focus();return;}
    if(!confirm('Excluir este registro? Esta ação não pode ser desfeita.')){event.preventDefault();return;}
  }
  if(!event.defaultPrevented&&form.method.toLowerCase()==='post')form.querySelectorAll('button[type=submit]').forEach(button=>{button.setAttribute('aria-busy','true');setTimeout(()=>{button.disabled=true;},0);});
}));
addEventListener('pageshow',()=>document.querySelectorAll('button[aria-busy=true]').forEach(button=>{button.disabled=false;button.removeAttribute('aria-busy');}));
document.querySelectorAll('input,select,textarea').forEach(input=>{
  if(input.name==='email')input.autocomplete='email';
  if(input.name==='nome')input.autocomplete=document.body.classList.contains('mode-auth')?'name':'off';
  if(['custo_unitario','estoque','preco','lucro','quantidade','mao-de-obra','mao_obra'].includes(input.name))input.inputMode='decimal';
  input.addEventListener('invalid',()=>{
    input.setAttribute('aria-invalid','true');const parent=input.closest('.field');if(!parent)return;
    let error=parent.querySelector('.field-error');if(!error){error=document.createElement('span');error.className='field-error';error.id=`${input.id}-error`;parent.append(error);}
    error.textContent=input.validationMessage;
    const ids=new Set((input.getAttribute('aria-describedby')||'').split(' ').filter(Boolean));ids.add(error.id);input.setAttribute('aria-describedby',[...ids].join(' '));
  });
  input.addEventListener('input',()=>{if(input.validity.valid){input.removeAttribute('aria-invalid');const error=input.closest('.field')?.querySelector('.field-error');if(error){input.setAttribute('aria-describedby',(input.getAttribute('aria-describedby')||'').split(' ').filter(id=>id!==error.id).join(' '));error.remove();}}});
});
document.querySelectorAll('img[src*="/uploads/"]').forEach(img=>img.addEventListener('error',()=>{const filename=img.src.includes('perfil')?'icone_perfil_aqua.png':'imagem-produto-sem.jpg';img.src=new URL('../img/'+filename,img.src).href;},{once:true}));
