// Conferma prima di eliminare
document.querySelectorAll('form[data-conferma]').forEach(f =>
  f.addEventListener('submit', e => { if (!confirm(f.dataset.conferma)) e.preventDefault(); }));

// Filtri: le tendine applicano subito
document.querySelectorAll('form[data-filtri] select').forEach(s =>
  s.addEventListener('change', () => s.form.submit()));

// La canotta è solo per gli atleti
const tipo = document.getElementById('id_tipo');
const canotta = document.querySelector('[data-solo-atleti] select');
if (tipo && canotta) {
  const aggiorna = () => {
    const atleta = tipo.value.startsWith('atleta');
    canotta.disabled = !atleta;
    if (!atleta) canotta.value = '';
  };
  tipo.addEventListener('change', aggiorna);
  aggiorna();
}

// Cerca nell'elenco dei giocatori
document.querySelectorAll('[data-cerca]').forEach(input =>
  input.addEventListener('input', () => {
    const testo = input.value.toLowerCase();
    document.querySelectorAll(input.dataset.cerca + ' label').forEach(l => {
      l.style.display = l.textContent.toLowerCase().includes(testo) ? '' : 'none';
    });
  }));

// Voci libere: aggiungi e togli righe
document.querySelectorAll('[data-voci]').forEach(blocco => {
  const totale = blocco.querySelector('[name$=-TOTAL_FORMS]');
  blocco.querySelector('[data-aggiungi]').addEventListener('click', () => {
    const html = blocco.querySelector('template').innerHTML.replaceAll('__prefix__', totale.value);
    blocco.querySelector('[data-righe]').insertAdjacentHTML('beforeend', html);
    totale.value = Number(totale.value) + 1;
    blocco.querySelector('[data-righe]').lastElementChild.querySelector('input[type=text]').focus();
  });
  blocco.addEventListener('click', e => {
    const togli = e.target.closest('[data-togli]');
    if (!togli) return;
    const riga = togli.closest('.voce');
    riga.querySelector('[name$=-DELETE]').checked = true;
    riga.classList.add('d-none');
  });
});
