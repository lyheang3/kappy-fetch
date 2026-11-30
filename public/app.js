'use strict';

const $ = (id) => document.getElementById(id);
const csrfHeaders = () => ({'X-CSRFToken': (document.cookie || '').split('; ').find(item => item.startsWith('csrftoken='))?.slice(10) || ''});
const form = $('research-form');
const input = $('inputs');
const locality = $('locality');
const modePill = $('mode-pill');
const modeText = $('mode-text');
const runStatus = $('run-status');
const list = $('results-list');
const exportActions = $('exports');
const demoInputs = [
  'WILD Phnom Penh',
  'WAT Chocolate',
  'https://www.google.com/maps/search/?api=1&query=Nik+the+Greek+Phnom+Penh'
];
const statusNames = {
  matched: 'Branch matched', ambiguous: 'Choose branch', unverified: 'Unverified',
  error: 'Research failed', official: 'Official source', confirmed: 'Confirmed',
  reported: 'Reported', conflicting: 'Conflicting', not_verified: 'Not verified',
  stale: 'Stale', 'not verified': 'Not verified', 'venue-published': 'Venue-published'
};
let config = {mode: null, modelEnabled: false, maxBatch: 10};
let batchMode = null;
let current = [];
let busy = false;
let batchLocality = '';
let reviewOnly = false;

function node(tag, cls, content) {
  const el = document.createElement(tag);
  if (cls) el.className = cls;
  if (content != null && content !== '') el.textContent = text(content);
  return el;
}

function text(value) {
  if (typeof value === 'string') return value;
  if (typeof value === 'number') return String(value);
  if (typeof value === 'boolean') return value ? 'Yes' : 'No';
  if (Array.isArray(value)) return value.map(text).filter(Boolean).join('; ');
  return '';
}

function arr(value) { return Array.isArray(value) ? value.filter((item) => item && typeof item === 'object') : []; }
function slug(value) { return text(value).toLowerCase().trim(); }

function url(value, preview = false) {
  try {
    if (typeof value !== 'string' || !value) return null;
    if (preview && /^\/(?!\/)/.test(value)) {
      const parsed = new URL(value, window.location.origin);
      return parsed.origin === window.location.origin ? parsed.href : null;
    }
    const parsed = new URL(value);
    if (!['http:', 'https:'].includes(parsed.protocol) || parsed.username || parsed.password) return null;
    if (preview && parsed.origin !== window.location.origin) return null;
    return parsed.href;
  } catch { return null; }
}

function link(label, href, cls) {
  const safe = url(href);
  if (!safe) return null;
  const el = node('a', cls, label);
  el.href = safe;
  el.target = '_blank';
  el.rel = 'noopener noreferrer';
  el.referrerPolicy = 'no-referrer';
  return el;
}

function append(parent, ...children) {
  children.filter(Boolean).forEach((child) => parent.append(child));
  return parent;
}

function badge(status) {
  const key = slug(status) || 'unverified';
  const el = node('span', 'status', statusNames[key] || text(status) || statusNames.unverified);
  el.dataset.status = key;
  return el;
}

function setMode(mode, modelEnabled) {
  modePill.dataset.mode = mode || 'offline';
  modeText.textContent = mode === 'demo' ? 'Demo data' : mode === 'live' ? (modelEnabled ? 'Live · Model configured' : 'Live search') : 'Server unavailable';
}

function values() { return [...new Set(input.value.split(/\r?\n/).map((s) => s.trim()).filter(Boolean))]; }
function updateCount() {
  const n = values().length;
  $('input-count').textContent = `${n} ${n === 1 ? 'venue' : 'venues'} · up to ${config.maxBatch}`;
}

function error(message, invalidInput = false) {
  input.setAttribute('aria-invalid', String(invalidInput));
  $('form-error').textContent = message;
  $('form-error').hidden = !message;
}

function loadSample() {
  input.value = demoInputs.join('\n');
  locality.value = 'Phnom Penh';
  error('');
  updateCount();
  input.focus();
}

function setBusy(active) {
  busy = active;
  $('submit-button').disabled = active;
  $('sample-button').disabled = active;
  $('export-csv').disabled = active;
  $('export-json').disabled = active;
  $('submit-label').textContent = active ? 'Researching…' : 'Research venues';
  $('submit-icon').textContent = active ? '' : '→';
  $('submit-icon').className = active ? 'spinner' : '';
  input.readOnly = active;
  locality.readOnly = active;
  $('show-all').disabled = active;
  $('show-review').disabled = active;
  list.setAttribute('aria-busy', String(active));
  list.querySelectorAll('button.candidate-button').forEach((button) => { button.disabled = active; });
}

function detail(title, content) {
  const d = node('details', 'details-block');
  append(d, node('summary', '', title), content);
  return d;
}

function structuredList(items, builder) {
  const ul = node('ul', 'data-list');
  items.forEach((item) => append(ul, builder(item)));
  return ul;
}

function renderFields(fields) {
  if (!fields.length) return null;
  const ul = structuredList(fields, (field) => {
    const item = node('li', 'data-item');
    const heading = node('div', 'field-top');
    append(heading, node('strong', '', field.label || 'Detail'), badge(field.status));
    append(item, heading, node('p', '', text(field.value) || 'Not verified'), link('Evidence ↗', field.sourceUrl, 'tiny-link'));
    return item;
  });
  return detail(`Venue details (${fields.length})`, append(node('div', 'details-content'), ul));
}

function renderContacts(contacts) {
  if (!contacts.length) return node('p', 'detail-empty', 'No verified business contacts.');
  const note = 'Only publicly listed professional names and official business contact channels.';
  const content = append(node('div', 'details-content'), node('p', 'subtle', note));
  append(content, structuredList(contacts, (contact) => {
    const item = node('li', 'data-item');
    const person = [text(contact.name), text(contact.role)].filter(Boolean).join(' · ');
    const channel = [text(contact.channel), text(contact.value)].filter(Boolean).join(': ');
    append(item, person && node('strong', '', person), channel && node('p', '', channel), link('Contact source ↗', contact.sourceUrl, 'tiny-link'));
    return item;
  }));
  return detail(`Business contacts (${contacts.length})`, content);
}

function renderPhotos(photos) {
  if (!photos.length) return node('p', 'detail-empty', 'No verified photo source.');
  const content = node('div', 'details-content');
  append(content, structuredList(photos, (photo) => {
    const item = node('li', 'data-item');
    const previewUrl = url(photo.previewUrl, true);
    if (previewUrl) {
      const img = node('img', 'preview');
      img.src = previewUrl;
      img.alt = text(photo.alt) || 'Venue photo preview';
      img.loading = 'lazy';
      img.referrerPolicy = 'no-referrer';
      img.addEventListener('error', () => img.remove(), {once: true});
      item.append(img);
    }
    append(item, node('p', 'photo-rights', text(photo.rights) || 'Link only. Reuse rights not verified.'),
      photo.url !== photo.sourceUrl && link('View image ↗', photo.url, 'photo-link tiny-link'),
      link('Photo source ↗', photo.sourceUrl, 'tiny-link'));
    return item;
  }));
  return detail(`Photo references (${photos.length})`, content);
}

function googleImage(value) {
  const safe = url(value);
  if (!safe) return '';
  try {
    const candidate = new URL(safe);
    return candidate.protocol === 'https:' && !candidate.port &&
      /^lh[3-6]\.googleusercontent\.com$/.test(candidate.hostname) ? safe : '';
  } catch { return ''; }
}

function googlePhotoPanel(venue) {
  if (!config.googlePhotos?.enabled) return null;
  const section = node('div', 'google-photo-panel');
  const title = node('strong', 'google-attribution', 'Google Maps');
  title.setAttribute('translate', 'no');
  append(section, title);
  const controls = node('div', 'google-photo-controls');
  const requestButton = node('button', 'outline-button', 'Load Google Maps photos');
  requestButton.type = 'button';
  const clear = node('button', 'plain-button', 'Hide photos');
  clear.type = 'button';
  clear.hidden = true;
  const status = node('p', 'subtle', 'Fetch up to two photos for this exact branch. Google Maps API charges may apply.');
  status.setAttribute('role', 'status');
  const grid = node('div', 'google-photo-grid');
  const policy = append(node('div','google-photo-controls'),
    link('Terms ↗', config.googlePhotos.termsUrl, 'tiny-link'),
    link('Privacy ↗', config.googlePhotos.privacyUrl, 'tiny-link'));
  let active = 0;
  let pending = false;
  clear.addEventListener('click', () => {
    active++;
    pending = false;
    grid.replaceChildren();
    clear.hidden = true;
    requestButton.disabled = false;
    status.textContent = 'Photos hidden. Load again to fetch fresh photos.';
  });
  requestButton.addEventListener('click', async () => {
    if (pending) return;
    const seq = ++active;
    pending = true;
    requestButton.disabled = true;
    clear.hidden = false;
    grid.replaceChildren();
    status.textContent = 'Checking the branch in Google Maps…';
    try {
      const response = await fetch('/api/google-photos', {
        method: 'POST', headers: {'Content-Type': 'application/json', 'Accept': 'application/json', ...csrfHeaders()},
        cache: 'no-store', body: JSON.stringify({name: venue.name, address: venue.address})
      });
      const result = await readResponse(response);
      if (seq !== active) return;
      let shown = 0;
      for (const photo of arr(result.photos)) {
        const src = googleImage(photo.imageUrl);
        const source = link('View this photo on Google Maps ↗', photo.sourceUrl, 'tiny-link');
        if (!src || !source) continue;
        const image = node('img','google-photo');
        image.src = src;
        image.alt = 'Google Maps photo of ' + text(venue.name);
        image.referrerPolicy = 'no-referrer';
        image.addEventListener('error', () => {
          image.remove();
          status.textContent = 'A preview did not load. Use its Google Maps source link instead.';
        }, {once: true});
        const box = append(node('figure', 'google-photo-figure'), image);
        const caption = node('figcaption', 'google-photo-caption');
        for (const author of arr(photo.authors)) {
          const authorLine = node('div', 'google-photo-author');
          const avatar = googleImage(author.avatarUrl);
          if (avatar) {
            const img = node('img', 'google-author-avatar');
            img.src = avatar;
            img.alt = '';
            img.referrerPolicy = 'no-referrer';
            img.addEventListener('error', () => img.remove(), {once:true});
            append(authorLine, img);
          }
          append(authorLine, link(text(author.name), author.url, 'tiny-link') || node('span', '', author.name));
          append(caption, authorLine);
        }
        append(caption, source, link('Report photo ↗', photo.reportUrl, 'tiny-link'));
        append(box, caption);
        append(grid, box);
        shown++;
      }
      status.textContent = shown ? 'View only. These photos may be old or user-submitted. Not included in exports.'
        : text(result.message) || 'No exact-branch photos loaded. Check the Maps listing.';
      clear.hidden = !shown;
      requestButton.disabled = Boolean(shown);
    } catch (err) {
      if (seq !== active) return;
      status.textContent = text(err?.message) || 'Could not load photos. Check the Maps listing.';
      requestButton.disabled = false;
      clear.hidden = true;
    } finally {
      if (seq === active) pending = false;
    }
  });
  append(controls, requestButton, clear);
  append(section, controls, status, grid, policy);
  return section;
}

function renderSources(sources, checkedAt, leads = false) {
  const ul = structuredList(sources, (source) => {
    const anchor = link(text(source.title) || 'Open source ↗', source.url, 'tiny-link');
    return anchor ? append(node('li', 'data-item'), anchor) : null;
  });
  const content = node('div', 'details-content');
  if (leads) append(content, node('p', 'subtle', 'Possible source matches, not confirmation of a branch or its details.'));
  if (checkedAt) append(content, node('p', 'subtle', 'Checked: ' + text(checkedAt)));
  if (ul.children.length) content.append(ul);
  else append(content, node('p', 'subtle', 'No verified source links.'));
  return detail(`${leads ? 'Research leads' : 'Sources'} (${ul.children.length})`, content);
}

function renderResult(result, index) {
  const card = node('article', 'card result-card');
  card.dataset.status = result.status;
  const top = node('div', 'result-top');
  const title = node('div');
  const venue = result.venue && typeof result.venue === 'object' ? result.venue : null;
  append(title, node('h3', 'result-title', text(venue?.name) || text(result.input) || 'Venue'));
  if (venue?.address || venue?.category) {
    append(title, node('p', 'result-address', [text(venue.category), text(venue.address)].filter(Boolean).join(' · ')));
  }
  const status = badge(result.status);
  if (batchMode === 'demo' && result.status === 'matched') status.textContent = 'Demo match';
  append(top, title, status);
  append(card, top);
  if (result.message && !(batchMode === 'demo' && result.status === 'matched')) {
    append(card, node('p', 'result-copy', result.message));
  }
  if (venue?.summary) append(card, node('p', 'result-copy', venue.summary));
  if (venue) {
    const links = append(node('div', 'result-links'), link('Venue website ↗', venue.website), link('Google Maps ↗', venue.mapsUrl));
    if (links.children.length) append(card, links);
    const fields = renderFields(arr(venue.fields));
    append(card, append(node('div', 'details-grid'), fields, renderContacts(arr(venue.contacts)), renderPhotos(arr(venue.photos)),
      renderSources(arr(venue.sources), venue.checkedAt)));
    if (result.status === 'matched' && venue.address) append(card, googlePhotoPanel(venue));
  }
  const choices = arr(result.candidates);
  if (choices.length) {
    const ul = node('ul', 'candidate-actions');
    choices.forEach((choice) => {
      const candidateQuery = text(choice.query).trim() || [text(choice.name), text(choice.address)].filter(Boolean).join(' ');
      if (!candidateQuery) return;
      const button = append(node('button', 'candidate-button'), node('strong', '', choice.name || candidateQuery),
        choice.address && node('span', '', choice.address));
      button.type = 'button';
      button.disabled = busy;
      button.addEventListener('click', () => research([candidateQuery], index));
      append(ul, append(node('li'), button));
    });
    append(card, ul);
  }
  const leads = venue ? [] : arr(result.sources);
  if (leads.length) append(card, append(node('div', 'details-grid'), renderSources(leads, '', true)));
  return card;
}

function updateResults() {
  const matched = current.filter(result => result.status === 'matched' && result.venue).length;
  const remaining = current.length - matched;
  if (!remaining || !matched) reviewOnly = false;
  $('empty-state').hidden = current.length > 0 || busy;
  exportActions.hidden = !matched;
  $('result-filters').hidden = !matched || !remaining;
  $('show-all').setAttribute('aria-pressed', String(!reviewOnly));
  $('show-review').setAttribute('aria-pressed', String(reviewOnly));
  $('show-review').textContent = `Unresolved branches (${remaining})`;
  Array.from(list.children).forEach((card, index) => {
    card.hidden = reviewOnly && current[index].status === 'matched';
  });
  runStatus.textContent = current.length ? `${matched} of ${current.length} matched${remaining ? ` · ${remaining} unresolved` : ''}${batchMode === 'demo' ? ' · Demo fixtures, not checked live' : ''}` : '';
}

async function readResponse(response) {
  if (response.status === 401) {
    window.location.replace('/login?expired=1');
    throw new Error('Your session has ended. Sign in again to continue.');
  }
  let payload;
  try { payload = await response.json(); }
  catch { throw new Error('The research server returned an unreadable response.'); }
  if (!response.ok) throw new Error(text(payload?.message) || text(payload?.error) || text(payload?.detail) || `Research failed (HTTP ${response.status}).`);
  return payload;
}

async function research(queries, slot = null) {
  if (busy) return;
  error('');
  if (!queries.length) { error('Enter at least one venue name or Maps link.', true); input.focus(); return; }
  if (queries.length > config.maxBatch) { error(`Research up to ${config.maxBatch} venues per batch.`, true); input.focus(); return; }
  if (queries.some((q) => [...q].length > 2048)) { error('One entry is over 2,048 characters. Try a shorter Maps link or a venue name.', true); input.focus(); return; }
  const place = slot === null ? locality.value.trim() || 'Phnom Penh' : batchLocality;
  setBusy(true);
  $('empty-state').hidden = true;
  runStatus.textContent = slot === null ? `Researching ${queries.length} ${queries.length === 1 ? 'venue' : 'venues'}…` : 'Checking that branch…';
  let succeeded = false;
  try {
    const response = await fetch('/api/research', {
      method: 'POST',
      headers: {'Content-Type': 'application/json', 'Accept': 'application/json', ...csrfHeaders()},
      signal: AbortSignal.timeout(120000),
      body: JSON.stringify({inputs: queries, locality: place})
    });
    const payload = await readResponse(response);
    if (!Array.isArray(payload?.results) || payload.results.length < 1) throw new Error('The server did not return venue results.');
    if (!['live', 'demo'].includes(payload.mode)) throw new Error('The server did not identify the research mode.');
    if (slot !== null && payload.mode !== batchMode) throw new Error('The research mode changed. Run the full list again to check this branch.');
    setMode(payload.mode, config.modelEnabled);
    const results = arr(payload.results);
    if (!results.length) throw new Error('The server did not return readable venue results.');
    if (slot === null) {
      current = results;
      batchMode = payload.mode;
      batchLocality = place;
      reviewOnly = false;
      list.replaceChildren(...current.map(renderResult));
    } else {
      current[slot] = results[0];
      list.children[slot].replaceWith(renderResult(results[0], slot));
    }
    succeeded = true;
  } catch (err) {
    const message = err.name === 'TimeoutError' ? 'Research timed out. Try again with fewer venues.'
      : err instanceof TypeError ? 'Could not reach the server. Check your connection and try again.'
      : err.message || 'Research failed. Please try again.';
    error(message);
  } finally {
    setBusy(false);
    updateResults();
    if (succeeded && slot === null) {
      $('results-title').focus({preventScroll: true});
      if (window.matchMedia('(max-width: 720px)').matches) {
        $('results-section').scrollIntoView({block: 'start'});
      }
    }
    if (!succeeded && slot === null) $('form-error').focus();
    if (slot !== null) {
      const card = list.children[slot];
      if (succeeded && !card.hidden) {
        const title = card.querySelector('.result-title');
        title.tabIndex = -1;
        title.focus();
      } else if (succeeded) {
        $('show-review').focus();
      } else {
        card.querySelector('button')?.focus();
        runStatus.textContent = $('form-error').textContent;
      }
    }
  }
}

function download(data, type, filename) {
  const a = document.createElement('a');
  const blob = new Blob([data], {type});
  a.href = URL.createObjectURL(blob);
  a.download = filename;
  a.hidden = true;
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}

function csv(value) {
  let s = text(value);
  if (/^[\s]*[=+\-@]/.test(s) || /^[\t\r\n]/.test(s)) s = "'" + s;
  return '"' + s.replace(/"/g, '""') + '"';
}

function exportResearch(format) {
  const results = current.filter((result) => result.status === 'matched' && result.venue);
  if (!results.length) return;
  const filename = `kappy-research-${batchMode}-${new Date().toISOString().slice(0, 10)}`;
  if (format === 'json') {
    download(JSON.stringify({mode: batchMode, status: 'research only', locality: batchLocality, results}, null, 2), 'application/json', filename + '.json');
    return;
  }
  const headers = ['Mode', 'Review status', 'Branch ID', 'Venue', 'Address', 'Category', 'Summary', 'Website', 'Maps link',
    'Checked', 'Fields (label / value / evidence / source)', 'Public business contacts and sources', 'Photo references and rights', 'Sources'];
  const rows = results.map((result) => {
    const v = result.venue;
    return [batchMode, 'Research only', v.id, v.name, v.address, v.category, v.summary, v.website, v.mapsUrl, v.checkedAt,
      arr(v.fields).map((item) => [item.label, item.value, item.status, item.sourceUrl].map(text).filter(Boolean).join(' / ')),
      arr(v.contacts).map((item) => [item.name, item.role, item.channel, item.value, item.sourceUrl].map(text).filter(Boolean).join(' / ')),
      arr(v.photos).map((item) => [item.url, item.rights, item.sourceUrl].map(text).filter(Boolean).join(' / ')),
      arr(v.sources).map((item) => text(item.url))];
  });
  download('\uFEFF' + [headers, ...rows].map((r) => r.map(csv).join(',')).join('\r\n'), 'text/csv;charset=utf-8', filename + '.csv');
}

form.addEventListener('submit', (event) => { event.preventDefault(); research(values()); });
input.addEventListener('input', () => { error(''); updateCount(); });
$('sample-button').addEventListener('click', loadSample);
$('show-all').addEventListener('click', () => { reviewOnly = false; updateResults(); });
$('show-review').addEventListener('click', () => { reviewOnly = true; updateResults(); });
$('export-csv').addEventListener('click', () => exportResearch('csv'));
$('export-json').addEventListener('click', () => exportResearch('json'));

updateCount();
(async () => {
  try {
    const response = await fetch('/api/config', {headers: {'Accept':'application/json'}});
    const payload = await readResponse(response);
    if (!['live', 'demo'].includes(payload?.mode)) throw new Error('Unknown service mode.');
    config = {
      mode: payload.mode,
      modelEnabled: Boolean(payload.modelEnabled),
      googlePhotos: payload.googlePhotos,
      maxBatch: Number.isSafeInteger(payload.maxBatch) && payload.maxBatch > 0 ? payload.maxBatch : config.maxBatch
    };
    setMode(config.mode, config.modelEnabled);
    updateCount();
  } catch { setMode(null); }
})();
