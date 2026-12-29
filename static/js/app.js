// Per cercare senza badare a maiuscole e accenti
const semplice = t => t.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase().trim();

// Conferma prima di eliminare
document.querySelectorAll('form[data-conferma]').forEach(f =>
  f.addEventListener('submit', e => { if (!confirm(f.dataset.conferma)) e.preventDefault(); }));

// Tabelle ordinabili: clic sull'intestazione, un altro clic inverte. I valori vuoti restano in fondo
const confronta = new Intl.Collator('it', { numeric: true, sensitivity: 'base' }).compare;
document.querySelectorAll('table[data-ordinabile]').forEach(tabella => {
  const corpo = tabella.tBodies[0];
  const originali = [...corpo.rows].filter(r => !('vuota' in r.dataset));
  const colonne = [...tabella.tHead.rows[0].cells];
  const valore = (riga, i) => riga.cells[i].dataset.v ?? riga.cells[i].textContent.trim();
  colonne.forEach((th, i) => {
    const tasto = document.createElement('button');
    tasto.type = 'button';
    tasto.textContent = th.textContent;
    th.replaceChildren(tasto);
    tasto.addEventListener('click', () => {
      const verso = th.ariaSort === 'ascending' ? -1 : 1;
      colonne.forEach(c => c.removeAttribute('aria-sort'));
      th.setAttribute('aria-sort', verso === 1 ? 'ascending' : 'descending');
      const righe = originali.map(r => [r, valore(r, i)]);
      const numeri = righe.every(([, v]) => v === '' || !isNaN(v));
      righe.sort(([, a], [, b]) => {
        if (a === '' || b === '') return (a === '') - (b === '');
        return verso * (numeri ? a - b : confronta(a, b));
      });
      corpo.prepend(...righe.map(([r]) => r));
    });
  });
});

// Ricerca e filtri in tempo reale: ogni campo si confronta con il data-* omonimo della riga
document.querySelectorAll('form[data-filtri]').forEach(form => {
  const righe = [...document.querySelectorAll(form.dataset.filtri + ' tbody tr')];
  const vuota = righe.find(r => 'vuota' in r.dataset);
  const persone = righe.filter(r => r !== vuota);
  const euro = new Intl.NumberFormat('it-IT', { minimumFractionDigits: 2, maximumFractionDigits: 2, useGrouping: 'always' });
  const applica = () => {
    const filtri = [...new FormData(form)].filter(([, v]) => v.trim());
    let n = 0, centesimi = 0;
    persone.forEach(r => {
      const ok = filtri.every(([k, v]) => k === 'q' ? semplice(r.dataset.q).includes(semplice(v)) : r.dataset[k] === v);
      r.hidden = !ok;
      if (ok) { n++; centesimi += Math.round(r.dataset.totale * 100); }
    });
    vuota.hidden = n > 0;
    document.querySelector('[data-conteggio]').textContent = filtri.length ? `${n} su ${persone.length}` : n;
    document.querySelector('[data-somma]').textContent = euro.format(centesimi / 100) + ' €';
    form.querySelector('[type=reset]').hidden = !filtri.length;
    // I filtri restano nell'indirizzo: tornando indietro da una scheda si ritrovano
    history.replaceState(null, '', filtri.length ? '?' + new URLSearchParams(filtri) : location.pathname);
  };
  const daIndirizzo = new URLSearchParams(location.search);
  [...form.elements].filter(c => c.name).forEach(c => {
    c.value = daIndirizzo.get(c.name) ?? '';
    if (c.selectedIndex === -1) c.value = '';
  });
  form.addEventListener('input', applica);
  form.addEventListener('submit', e => e.preventDefault());
  form.addEventListener('reset', () => setTimeout(applica));
  applica();
});

// Live: il cognome filtra le casette; se è di un ospite, l'elenco si apre da solo
const cercaLive = document.getElementById('cerca-live');
if (cercaLive) {
  const case_ = [...document.querySelectorAll('[data-casa]')];
  const applica = () => {
    const testo = semplice(cercaLive.value);
    let viste = 0;
    case_.forEach(c => {
      const nomi = [...c.querySelectorAll('[data-cognome]')];
      nomi.forEach(n => n.classList.toggle('trovato', !!testo && semplice(n.dataset.cognome).includes(testo)));
      c.hidden = !!testo && !nomi.some(n => n.classList.contains('trovato'));
      if (!c.hidden) viste++;
      const ospiti = c.querySelector('.ospiti');
      if (ospiti) ospiti.open = !!ospiti.querySelector('.trovato');
    });
    document.getElementById('live-vuoto').hidden = viste > 0 || !case_.length;
    // La ricerca resta passando da "Tutte" a "Da consegnare" ecc.
    const con = url => { const u = new URL(url); testo ? u.searchParams.set('q', cercaLive.value.trim()) : u.searchParams.delete('q'); return u; };
    document.querySelectorAll('.filtri-live a').forEach(a => { a.href = con(a.href); });
    history.replaceState(null, '', con(location.href));
  };
  cercaLive.value = new URLSearchParams(location.search).get('q') ?? '';
  cercaLive.addEventListener('input', applica);
  if (cercaLive.value) applica();
}

// Pop-up "Registra pagamento": lo stesso per tutte le casette
const registra = document.getElementById('registra');
if (registra) {
  const form = registra.querySelector('form');
  registra.addEventListener('show.bs.modal', e => {
    form.reset();
    form.action = e.relatedTarget.dataset.url;
    registra.querySelector('.modal-title').textContent = e.relatedTarget.dataset.titolo;
  });
  registra.addEventListener('shown.bs.modal', () => form.elements.importo.focus());
}

// Un doppio clic non deve registrare due volte
document.querySelectorAll('form[data-una-volta]').forEach(f =>
  f.addEventListener('submit', () => { f.querySelector('button.btn-primary').disabled = true; }));
window.addEventListener('pageshow', () =>
  document.querySelectorAll('form[data-una-volta] button.btn-primary').forEach(b => { b.disabled = false; }));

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
