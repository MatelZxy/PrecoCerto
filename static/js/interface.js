/* Complementos progressivos; formulários continuam funcionando sem JavaScript. */
document.querySelectorAll('.barra-botoes a.ativo, .barra-botoes a.selecionado').forEach(link => {
  link.setAttribute('aria-current', 'page');
});
document.querySelectorAll('table').forEach(table => {
  if (!table.parentElement.matches('.tabela-responsiva, .pc-table-wrap')) {
    const wrap = document.createElement('div');
    wrap.className = 'pc-table-wrap';
    wrap.tabIndex = 0;
    wrap.setAttribute('role', 'region');
    wrap.setAttribute('aria-label', 'Tabela com rolagem horizontal quando necessário');
    table.before(wrap);
    wrap.append(table);
  }
});
document.querySelectorAll('th').forEach(th => th.setAttribute('scope', 'col'));
document.querySelectorAll('form').forEach(form => {
  if (form.action.includes('/deletar_')) {
    form.addEventListener('submit', event => {
      if (!window.confirm('Deseja excluir este registro? Esta ação não pode ser desfeita.')) event.preventDefault();
    });
  }
});
document.querySelectorAll('input').forEach(input => {
  if (input.name === 'email') input.autocomplete = 'email';
  if (input.name === 'nome') input.autocomplete = input.closest('.pc-auth') ? 'name' : 'off';
  if (input.type === 'password' && !input.autocomplete) input.autocomplete = document.body.classList.contains('page-login') ? 'current-password' : 'new-password';
  if (['custo_unitario', 'estoque', 'preco', 'lucro', 'quantidade', 'mao-de-obra', 'mao_obra'].includes(input.name)) {
    input.inputMode = 'decimal';
    if (input.type === 'number') input.min = ['preco','custo_unitario','quantidade'].includes(input.name) ? '0.01' : '0';
  }
  if (input.type === 'file' && !input.id) {
    input.id = input.name;
    const label = document.createElement('label');
    label.htmlFor = input.id;
    label.textContent = input.name === 'foto_perfil' ? 'Foto do perfil (até 4 MB)' : 'Foto do produto (até 4 MB)';
    input.before(label);
  }
});
document.querySelectorAll('img[src*="/uploads/"]').forEach(img => {
  img.addEventListener('error', () => {
    const filename = img.src.includes('perfil') ? 'icone_perfil.png' : 'imagem-produto-sem.jpg';
    img.src = new URL('../img/' + filename, img.src).href;
  }, { once: true });
});
