/* Livly trade helper frontend. Vanilla JS, no build step.
   Form state <-> TradeRequest v1.1; everything shown comes from POST api/analyze. */
(() => {
'use strict';
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const h = v => String(v ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const num = v => (v === '' || v == null || Number.isNaN(Number(v))) ? null : Math.trunc(Number(v));
const tri = v => v === 'true' ? true : v === 'false' ? false : null;
const fmt = n => n == null ? '미확인' : Number(n).toLocaleString('ko-KR');
const ICON = {'Island - 나무':'🌳','Island - 배경':'🖼️','Island - 기타 장식':'🪴','Hom - 의상':'👗','Hom - 헤어':'💇','Hom - 얼굴':'👁️','Hom - 액세서리':'🎀','Livly - 액세서리':'🐾'};
const STATUS = {pass:'확인됨', fail:'어긋남', unknown:'미확인', not_applicable:'해당 없음', preference_mismatch:'선호와 다름', caution:'살펴볼 점', context:'참고'};
const OUTCOMES = [['pending','대기 중'],['accepted','수락'],['rejected','거절'],['completed','교환 완료'],['cancelled','취소'],['expired','만료']];
const SALE_LABEL = {on_sale:'판매 중', ended:'판매 종료', upcoming:'판매 예정', not_applicable:'판매 기간 없음'};

const blankProfile = () => ({level:'', gp:'', transfer:'', inv:{}, trade:{}});
const blankForm = () => ({give:[], receive:[], wishMode:'unknown', wishlist:[], rulesMode:'unknown',
  rules:{same_rarity:{on:false,strength:'required'}, same_quantity:{on:false,strength:'required'}, wishlist_only:{on:false,strength:'required'}},
  forbid:[], freeText:'', freeStrength:'required', friends:'', state:'draft', sent:'',
  user:blankProfile(), cp:blankProfile(), origin:'user_reported', presetId:null});

const S = {items:new Map(), list:[], meta:null, presets:[], form:blankForm(), view:null, prev:null,
  busy:false, stale:false, picker:{mode:null, rarity:'', category:'', swap:null}, outcomes:[], lastResult:null, pet:null, lastSay:null};

/* ---------- api ---------- */
async function api(path, body) {
  let res;
  try { res = await fetch(path, body ? {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)} : undefined); }
  catch { const e = new Error('서버에 연결하지 못했어요. 네트워크 상태를 확인한 뒤 다시 시도해 주세요.'); e.network = true; throw e; }
  let data = null;
  try { data = await res.json(); } catch { /* non-JSON error page */ }
  if (!res.ok) { const e = new Error(data?.message || '서버가 응답하지 못했어요.'); e.detail = data?.detail; e.status = res.status; throw e; }
  return data;
}

/* ---------- character ---------- */
function say(c, extraHTML = '') {
  const card = $('#buddy-card');
  if (c.state) { card.dataset.state = c.state; $('#state-chip').textContent = c.label || ''; }
  if (S.pet) {
    try { if (c.base) S.pet.setState(c.base); if (c.play) S.pet.play(c.play); } catch { /* unknown clip: keep current */ }
  }
  $('#bubble-name').textContent = c.name || S.meta?.character.name || '도우미';
  $('#bubble-lines').innerHTML = c.lines.map(l => `<p>${h(l)}</p>`).join('');
  $('#bubble-extra').innerHTML = extraHTML;
  S.lastSay = c.lines.join(' ');
  $('#mini-text').textContent = S.lastSay;
  $('#mini').hidden = bubbleOnScreen();
}
function bubbleOnScreen() {
  const r = $('#bubble').getBoundingClientRect();
  return r.bottom > 90 && r.top < innerHeight - 60;
}
addEventListener('scroll', () => { if (!$('#mini').hidden && bubbleOnScreen()) $('#mini').hidden = true; }, {passive:true});
const toBuddy = () => $('#buddy').scrollIntoView({behavior:'smooth', block:'start'});
$('#mini-text').onclick = toBuddy;
$('#mini-x').onclick = () => { $('#mini').hidden = true; };

/* ---------- items ---------- */
const item = id => S.items.get(id);
function saleState(it) {
  if (it.snapshot_sale_status === 'not_applicable') return 'not_applicable';
  if (it.sale_start_date && it.sale_end_date) {
    const today = new Date(Date.now() + 9 * 3600e3).toISOString().slice(0, 10);   // KST day
    return today < it.sale_start_date ? 'upcoming' : today <= it.sale_end_date ? 'on_sale' : 'ended';
  }
  return null;
}
function badges(it, sale = it.sale_state !== undefined ? it.sale_state : saleState(it)) {
  return `<span class="b ${h(it.rarity)}">${h(it.rarity || '?')}</span>`
    + `<span class="b wish">위시 ${fmt(it.wish_count)}</span>`
    + `<span class="b route">${h(it.route_label)}</span>`
    + `<span class="b ${h(sale || '')}">${h(SALE_LABEL[sale] || '판매 상태 미확인')}</span>`;
}
const tile = it => `<span class="tile" data-r="${h(it.rarity)}" aria-hidden="true">${ICON[it.category] || '🎁'}</span>`;

/* ---------- form rendering ---------- */
function renderLines(side) {
  $('#lines-' + side).innerHTML = S.form[side].map((l, i) => {
    const it = item(l.item_id);
    return `<div class="line">${tile(it)}<div><div class="iname">${h(it.name)}</div><div class="badges">${badges(it)}</div></div>
      <div class="qty"><button type="button" data-q="-1" data-side="${side}" data-i="${i}" aria-label="수량 줄이기">−</button>
      <output aria-label="수량">${l.quantity}</output>
      <button type="button" data-q="1" data-side="${side}" data-i="${i}" aria-label="수량 늘리기">+</button>
      <button type="button" class="x" data-del="${side}" data-i="${i}" aria-label="${h(it.name)} 빼기">×</button></div></div>`;
  }).join('');
}
function renderPerItems() {
  for (const [key, side, box] of [['user','give','#u-items'], ['cp','receive','#c-items']]) {
    const p = S.form[key];
    $(box).innerHTML = S.form[side].map(l => {
      const it = item(l.item_id);
      return `<div class="per-item"><span class="pname">${h(it.name)}</span>
        <label>보유 수량<input type="number" min="0" max="1000000" inputmode="numeric" placeholder="모름" data-inv="${key}" data-id="${h(l.item_id)}" value="${h(p.inv[l.item_id] ?? '')}"></label>
        <label>교환 가능 표시<select data-trade="${key}" data-id="${h(l.item_id)}">
          ${[['','몰라요'],['true','가능'],['false','불가']].map(([v, t]) => `<option value="${v}" ${(p.trade[l.item_id] ?? '') === v ? 'selected' : ''}>${t}</option>`).join('')}
        </select></label></div>`;
    }).join('') || '<p class="fine">아이템을 고르면 보유 수량과 교환 가능 표시를 적을 수 있어요.</p>';
  }
}
function renderChips(box, ids, kind) {
  $(box).innerHTML = ids.map(id => `<span class="chip"><span class="b ${h(item(id).rarity)}">${h(item(id).rarity)}</span>${h(item(id).name)}<button type="button" data-unchip="${kind}" data-id="${h(id)}" aria-label="빼기">×</button></span>`).join('');
}
function renderForm() {
  const f = S.form;
  renderLines('give'); renderLines('receive'); renderPerItems();
  for (const [name, mode] of [['wishlist', f.wishMode], ['rules', f.rulesMode]]) {
    $$(`[data-tri=${name}] button`).forEach(b => b.setAttribute('aria-pressed', String(b.dataset.v === mode)));
  }
  $('#wishlist-box').hidden = f.wishMode !== 'list';
  $('#rules-box').hidden = f.rulesMode !== 'list';
  renderChips('#wishlist-chips', f.wishlist, 'wishlist');
  renderChips('#forbid-chips', f.forbid, 'forbid');
  for (const el of $$('.rule[data-rule]')) {
    const r = f.rules[el.dataset.rule];
    $('input', el).checked = r.on; $('select', el).value = r.strength;
  }
  $('#free-text').value = f.freeText; $('#free-strength').value = f.freeStrength;
  $('#f-friends').value = f.friends; $('#f-state').value = f.state; $('#f-sent').value = f.sent;
  $('#f-sent-wrap').hidden = f.state !== 'awaiting_recipient';
  $('#u-level').value = f.user.level; $('#u-gp').value = f.user.gp; $('#u-transfer').value = f.user.transfer;
  $('#c-level').value = f.cp.level; $('#c-gp').value = f.cp.gp; $('#c-transfer').value = f.cp.transfer;
  $$('.preset').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.id === f.presetId)));
}
function setStale(on) {   // the result cards describe an earlier proposal than the form
  S.stale = on;
  const box = $('#results'), note = $('#stale-note');
  box.classList.toggle('stale', on);
  if (on && !note) box.insertAdjacentHTML('afterbegin', '<div class="card stale-note" id="stale-note" role="status">입력이 바뀌었어요. 아래는 <b>바꾸기 전 구성</b>을 살펴본 결과예요. <b>도우미와 살펴보기</b>를 다시 눌러 주세요.</div>');
  else if (!on && note) box.removeChild(note);
}
const touched = () => { S.form.origin = 'user_reported'; S.form.presetId = null; $$('.preset').forEach(b => b.setAttribute('aria-pressed', 'false'));
  if (document.body.classList.contains('has-view')) setStale(true); };

/* ---------- TradeRequest <-> form ---------- */
function isoOffset(d) {
  const p = n => String(Math.abs(n)).padStart(2, '0'), o = -d.getTimezoneOffset();
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}${o < 0 ? '-' : '+'}${p(Math.trunc(o / 60))}:${p(o % 60)}`;
}
function profileOut(p, lines) {
  const inv = {}, trade = {};
  for (const l of lines) {
    if (num(p.inv[l.item_id]) !== null) inv[l.item_id] = num(p.inv[l.item_id]);
    if (tri(p.trade[l.item_id]) !== null) trade[l.item_id] = tri(p.trade[l.item_id]);
  }
  return {hom_level:num(p.level), transfer_id_registered:tri(p.transfer), gp_balance:num(p.gp),
    inventory:Object.keys(inv).length ? inv : null, tradeability:Object.keys(trade).length ? trade : null, wishlist:null};
}
const allNull = o => Object.values(o).every(v => v === null);
function buildRequest() {
  const f = S.form, user = profileOut(f.user, f.give), cp = profileOut(f.cp, f.receive);
  cp.wishlist = f.wishMode === 'empty' ? [] : f.wishMode === 'list' && f.wishlist.length ? [...f.wishlist] : null;
  let rules = null; const texts = [];
  if (f.rulesMode === 'empty') rules = [];
  if (f.rulesMode === 'list') {
    const rows = [], LABEL = {same_rarity:'같은 희귀도끼리 교환해요', same_quantity:'같은 수량끼리 교환해요', wishlist_only:'위시리스트에 있는 아이템만 받아요'};
    for (const [kind, r] of Object.entries(f.rules)) if (r.on) rows.push({kind, strength:r.strength, profile_text:LABEL[kind]});
    for (const id of f.forbid) rows.push({kind:'forbid_received_item', strength:'required', value:id, profile_text:`${item(id).name}은(는) 받지 않아요`});
    if (f.freeText.trim()) rows.push({kind:'unparsed', strength:f.freeStrength, profile_text:f.freeText.trim()});
    if (rows.length) { rules = rows.map((r, i) => ({id:'r' + (i + 1), ...r})); texts.push(...rows.map(r => r.profile_text)); }
  }
  cp.rules = rules;
  const now = new Date();
  const engine = {proposal:{give:f.give.map(l => ({...l})), receive:f.receive.map(l => ({...l}))},
    user:allNull(user) ? null : user, counterparty:allNull(cp) ? null : cp,
    profile_origin:f.origin, are_friends:tri(f.friends), evaluated_at:isoOffset(now), request_state:f.state};
  if (f.state === 'awaiting_recipient' && f.sent) engine.requested_at = isoOffset(new Date(f.sent));
  return {trade_id:'web-' + (crypto.randomUUID ? crypto.randomUUID().slice(0, 8) : Date.now().toString(36)),
    engine_request:engine, counterparty_rules_text:texts.length ? texts.join(' / ') : null, counterparty_history:null};
}
function fillForm(tr, presetId = null) {
  const e = tr.engine_request, f = blankForm(), str = v => v == null ? '' : String(v);
  f.give = e.proposal.give.map(l => ({item_id:l.item_id, quantity:l.quantity}));
  f.receive = e.proposal.receive.map(l => ({item_id:l.item_id, quantity:l.quantity}));
  const inP = (src, dst) => { if (!src) return; dst.level = str(src.hom_level); dst.gp = str(src.gp_balance); dst.transfer = str(src.transfer_id_registered);
    for (const [k, v] of Object.entries(src.inventory || {})) dst.inv[k] = str(v);
    for (const [k, v] of Object.entries(src.tradeability || {})) dst.trade[k] = str(v); };
  inP(e.user, f.user); inP(e.counterparty, f.cp);
  const cp = e.counterparty || {};
  if (Array.isArray(cp.wishlist)) { f.wishMode = cp.wishlist.length ? 'list' : 'empty'; f.wishlist = [...cp.wishlist]; }
  if (Array.isArray(cp.rules)) {
    f.rulesMode = cp.rules.length ? 'list' : 'empty';
    for (const r of cp.rules) {
      if (f.rules[r.kind]) f.rules[r.kind] = {on:true, strength:r.strength};
      else if (r.kind === 'forbid_received_item') f.forbid.push(r.value);
      else if (r.kind === 'unparsed') { f.freeText = r.profile_text || ''; f.freeStrength = r.strength; }
    }
  }
  f.friends = str(e.are_friends); f.state = e.request_state || 'draft';
  f.origin = e.profile_origin || 'user_reported'; f.presetId = presetId;
  S.form = f; renderForm();
}

/* ---------- picker ---------- */
const PICK_TITLE = {give:'내가 줄 아이템 고르기', receive:'내가 받을 아이템 고르기', wishlist:'상대 위시리스트에 있는 아이템', forbid:'상대가 받지 않는 아이템', swap:'바꿀 아이템 고르기'};
function openPicker(mode, swap = null) {
  S.picker = {mode, rarity:'', category:'', swap};
  $('#picker-title').textContent = PICK_TITLE[mode];
  $('#picker-q').value = '';
  $('#picker').hidden = false; document.body.style.overflow = 'hidden';
  renderPicker(); setTimeout(() => $('#picker-q').focus(), 50);
}
function closePicker() { $('#picker').hidden = true; document.body.style.overflow = ''; }
function pickBlocked(id) {
  const f = S.form, m = S.picker.mode, has = (side, x) => f[side].some(l => l.item_id === x);
  if (m === 'give') return has('give', id) ? '이미 골랐어요' : has('receive', id) ? '받을 쪽에 있어요' : '';
  if (m === 'receive') return has('receive', id) ? '이미 골랐어요' : has('give', id) ? '줄 쪽에 있어요' : '';
  if (m === 'wishlist') return f.wishlist.includes(id) ? '이미 골랐어요' : '';
  if (m === 'forbid') return f.forbid.includes(id) ? '이미 골랐어요' : '';
  if (m === 'swap') return (has('give', id) || has('receive', id)) ? '제안에 이미 있어요' : '';
  return '';
}
function renderPicker() {
  const p = S.picker, q = $('#picker-q').value.trim().toLowerCase();
  const cats = [...new Set(S.list.map(i => i.category))].sort();
  $('#picker-filters').innerHTML = [['rarity',''], ['rarity','SR'], ['rarity','R'], ['rarity','N']].map(([k, v]) =>
      `<button type="button" data-f="${k}" data-v="${v}" aria-pressed="${p.rarity === v}">${v || '희귀도 전체'}</button>`).join('')
    + cats.map(c => `<button type="button" data-f="category" data-v="${h(c)}" aria-pressed="${p.category === c}">${ICON[c] || ''} ${h(c.split(' - ')[1] || c)}</button>`).join('');
  const rows = S.list.filter(i => (!p.rarity || i.rarity === p.rarity) && (!p.category || i.category === p.category)
    && (!q || [i.name, i.name_ja, i.category, i.route_label, i.source_name, i.item_id].some(t => (t || '').toLowerCase().includes(q))));
  $('#picker-count').textContent = `실제 데이터셋 ${S.list.length}종 중 ${rows.length}종`;
  $('#picker-list').innerHTML = rows.map(i => { const why = pickBlocked(i.item_id);
    return `<button type="button" class="pick" data-pickid="${h(i.item_id)}" ${why ? 'disabled' : ''}>${tile(i)}<span><span class="iname">${h(i.name)}</span>
      <span class="ja"> ${h(i.name_ja || '')}${why ? ' · ' + why : ''}</span><span class="badges">${badges(i)}<span class="b">${h((i.category || '').split(' - ')[1] || '')}</span></span></span></button>`;
  }).join('') || '<p class="none" style="padding:18px 4px">조건에 맞는 아이템이 없어요. 검색어나 필터를 바꿔 보세요.</p>';
}
function picked(id) {
  const f = S.form, m = S.picker.mode;
  if (m === 'give' || m === 'receive') f[m].push({item_id:id, quantity:1});
  else if (m === 'wishlist') f.wishlist.push(id);
  else if (m === 'forbid') f.forbid.push(id);
  else if (m === 'swap') { const {side, index} = S.picker.swap; f[side][index] = {item_id:id, quantity:f[side][index].quantity}; }
  touched(); closePicker(); renderForm();
  if (m === 'swap') analyze({diff:true});
}

/* ---------- analysis ---------- */
function diffViews(prev, next) {
  const key = e => e.group + '|' + e.title, quiet = new Set(['pass', 'not_applicable']), generic = new Set(['signal.wish_observation', 'signal.wish_bundle']);
  const a = new Map(prev.evidence.map(e => [key(e), e])), b = new Map(next.evidence.map(e => [key(e), e]));
  const out = {added:[], removed:[], changed:[]};
  for (const [k, e] of b) { const o = a.get(k);
    if (!o) { if (!quiet.has(e.status) && !generic.has(e.key)) out.added.push(e); } else if (o.status !== e.status) out.changed.push({...e, from:o.status}); }
  for (const [k, e] of a) if (!b.has(k) && !quiet.has(e.status) && !generic.has(e.key)) out.removed.push(e);
  out.total = out.added.length + out.removed.length + out.changed.length;
  return out;
}
async function analyze({diff = false} = {}) {
  if (S.busy || !S.meta) return;
  const f = S.form, err = $('#form-error');
  err.hidden = true;
  if (!f.give.length || !f.receive.length) {
    err.textContent = '주는 아이템과 받는 아이템을 하나 이상씩 골라 주세요.'; err.hidden = false;
    say(S.meta.character.guide); toBuddy(); return;
  }
  S.busy = true; $('#analyze').disabled = true; $('#quick').hidden = true; $('#form').inert = true; $('#preset-card').inert = true;
  say(S.meta.character.analyzing); toBuddy();
  const started = Date.now();
  try {
    const view = await api('api/analyze', buildRequest());
    await new Promise(r => setTimeout(r, Math.max(0, 900 - (Date.now() - started))));   // let the thinking state be seen
    const d = diff && S.view ? diffViews(S.view, view) : null;
    S.prev = S.view; S.view = view; S.outcomes = []; S.lastResult = null;
    setStale(false); renderResults(d);
    const c = {...view.character};
    if (d) c.lines = [d.total ? `구성을 바꾸니 달라진 항목이 ${d.total}가지 있어요. 아래 ‘달라진 점’에 정리해 뒀어요.` : '구성을 바꿨지만 확인 결과에서 달라진 항목은 없어요.', ...c.lines];
    say(c); renderQuick();
  } catch (e) {
    const c = {...S.meta.character.error};
    c.lines = [e.message, e.network ? '연결이 돌아오면 같은 입력으로 다시 살펴볼 수 있어요.' : e.status === 422 ? '입력한 값을 한 번 더 확인해 주세요.' : c.lines[1]];
    if (document.body.classList.contains('has-view')) setStale(true);   // what is still on screen was not produced by this input
    say(c);
    err.textContent = e.message + (typeof e.detail === 'string' ? ` (${e.detail})` : ''); err.hidden = false;
  } finally { S.busy = false; $('#analyze').disabled = false; $('#form').inert = false; $('#preset-card').inert = false; }
}

function renderQuick(active = '') {
  const q = $('#quick');
  q.innerHTML = S.view.character.quick_replies.map(r => `<button type="button" data-reply="${r.id}" aria-pressed="${r.id === active}">${h(r.label)}</button>`).join('');
  q.hidden = false;
}
function proposalChips(action) {
  const v = S.view.trade_request.engine_request.proposal;
  return [['give', '주는'], ['receive', '받는']].flatMap(([side, label]) => v[side].map((l, i) =>
    `<button type="button" class="pickchip" data-act="${action}" data-side="${side}" data-i="${i}">${label} · ${h(item(l.item_id).name)}</button>`)).join('');
}
function reply(id) {
  const r = S.view.character.replies[id], c = S.view.character;
  renderQuick(id);
  if (id === 'remove' || id === 'swap') return say({name:c.name, lines:r.lines}, proposalChips(id));
  say({name:c.name, lines:r.lines});
  const target = {cautions:'#sec-cautions', perspectives:'#sec-perspectives', to_check:'#sec-todo'}[r.focus];
  const el = target && $(target);
  if (el) { el.classList.remove('flash'); void el.offsetWidth; el.classList.add('flash');
    if (matchMedia('(min-width:980px)').matches) el.scrollIntoView({behavior:'smooth', block:'start'}); }
}
function syncFormToView() {   // follow-ups act on the analysed proposal, not on unsent edits
  const p = S.view.trade_request.engine_request.proposal;
  S.form.give = p.give.map(l => ({...l})); S.form.receive = p.receive.map(l => ({...l}));
}
function act(action, side, index) {
  syncFormToView();
  if (action === 'remove') {
    if (S.form[side].length < 2) return say({name:S.view.character.name, lines:['이쪽에는 아이템이 하나뿐이라 뺄 수 없어요.', '‘다른 아이템으로 바꾸면?’으로 바꿔서 살펴볼 수 있어요.']});
    S.form[side].splice(index, 1); touched(); renderForm(); analyze({diff:true});
  } else openPicker('swap', {side, index});
}
function explainSource(id) {
  const s = S.view?.sources[id]; if (!s) return;
  const lines = [`‘${s.kind_label}’에 해당하는 근거예요.`, `${s.title} — ${s.summary}`];
  if (s.verified_on) lines.push(`확인한 날짜는 ${s.verified_on}이에요.`);
  if (s.kind === 'opinion') lines.push('한 사람의 의견이라 모두가 이렇게 본다는 뜻은 아니에요.');
  if (s.kind === 'policy') lines.push('공식 규칙이 아니라 이 프로젝트가 정한 해석이에요.');
  const extra = (s.url ? `<a href="${h(s.url)}" target="_blank" rel="noopener noreferrer">원문 보기 ↗</a>` : '')
    + `<button type="button" class="pickchip" data-goto="src-${h(id)}">출처 목록에서 보기</button>`;
  say({name:S.view.character.name, lines}, extra);
}

/* ---------- results rendering ---------- */
const evChips = ids => `<div class="ev">${ids.filter(id => S.view.sources[id]).map(id => { const s = S.view.sources[id];
  return `<button type="button" class="evb" data-src="${h(id)}" data-kind="${h(s.kind)}" title="${h(s.title)}">${h(s.kind_label)} · ${h(s.title.replace(/^.*? · /, '').slice(0, 22))}</button>`; }).join('')}</div>`;
const checkRow = c => `<div class="chk"><span class="pill ${h(c.status)}">${h(STATUS[c.status])}</span><div><h4>${h(c.title)}${c.details?.strength_label ? ` <span class="opt">${h(c.details.strength_label)}</span>` : ''}</h4><p>${h(c.message)}</p>${evChips(c.source_ids)}</div></div>`;
function itemCard(it) {
  return `<div class="icard"><div class="top-row">${tile(it)}<div><div class="iname">${h(it.name)}</div><div class="badges">${badges(it)}</div></div><b>×${it.quantity}</b></div>
  <dl><dt>카테고리</dt><dd>${h(it.category)}</dd>
  <dt>위시 수</dt><dd>${fmt(it.wish_count)} <span class="opt">${h(it.wish_observed_date || '')} 관측 · ${h(it.wish_trend_label)}${it.wish_delta == null ? '' : ` (${it.wish_delta > 0 ? '+' : ''}${fmt(it.wish_delta)})`}</span></dd>
  <dt>같은 희귀도 안에서</dt><dd>위시 ${h(it.wish_tier_label)} 구간 <span class="opt">전체 후보군 기준</span></dd>
  <dt>획득 경로</dt><dd>${h(it.route_label)}${it.source_name ? ` <span class="opt">${h(it.source_name)}</span>` : ''}</dd>
  <dt>판매 기간</dt><dd>${it.sale_start_date ? `${h(it.sale_start_date)} ~ ${h(it.sale_end_date)}` : '기록 없음'} <span class="opt">${h(it.sale_label)}</span></dd></dl>
  ${evChips([it.source_id])}</div>`;
}
function officialSummary(o) {
  const n = s => o.checks.filter(c => c.status === s).length;
  const head = {blocked:'입력한 정보 기준으로 <b>맞지 않는 공식 조건</b>이 있어요.', unknown:'어긋난 항목은 없지만 <b>확인하지 못한 항목</b>이 있어요.', passed_on_inputs:'입력한 정보 기준으로는 <b>공식 조건에 어긋난 항목이 없어요.</b>'}[o.status];
  return `<div class="summary-line">${head} 확인됨 ${n('pass')} · 어긋남 ${n('fail')} · 미확인 ${n('unknown')}</div>`;
}
function renderDiff(d) {
  if (!d) return '';
  const row = (tag, e, extra = '') => `<li><span class="tag">${tag}</span>${h(e.title)}${extra}</li>`;
  const body = d.total ? `<ul>${d.added.map(e => row('새로 생김', e, ` <span class="opt">${h(STATUS[e.status])}</span>`)).join('')}
    ${d.removed.map(e => row('사라짐', e)).join('')}
    ${d.changed.map(e => row('바뀜', e, ` <span class="opt">${h(STATUS[e.from])} → ${h(STATUS[e.status])}</span>`)).join('')}</ul>`
    : '<p class="none">이전 제안과 비교했을 때 확인 결과에서 달라진 항목은 없어요.</p>';
  return `<div class="card diff" id="sec-diff"><div class="sec-title"><h2>달라진 점</h2><span class="count">${d.total}</span></div><p class="fine">방금 전 제안과 지금 제안의 확인 결과를 근거 단위로 비교했어요.</p>${body}</div>`;
}
function preferencePanel(p) {
  if (!p) return '';
  const names = Object.fromEntries(S.view.perspectives.personas.map(x => [x.persona_id,x.name]));
  const labels = {favorable:'받아들이는 쪽',neutral:'중립적인 쪽',unfavorable:'사양하는 쪽',unknown:'판단을 미루는 쪽'};
  return `<div class="card" id="sec-preference"><div class="sec-title"><h2>나의 교환 성향</h2><span class="count">${p.observations}건</span></div>
    <p class="fine">${p.is_simulated ? '시연용 성향 기록 · 실제 교환 기록과 분리' : '이 브라우저 세션의 본인 선호 기록'} · 상대의 판단과 별개이며 실제 수락 가능성을 뜻하지 않아요.</p>
    <div class="vp"><b>${p.eligible ? '내 성향을 반영한 참고 관점: ' + h(labels[p.assessment] || '미확인') : '이번 제안은 성향 학습 대상에서 제외해요.'}</b><p class="fine">합성 모델 기반의 참고 관점이에요. 본인의 위시리스트 정보는 아직 반영하지 않아요.</p></div>
    <div class="pref-bars">${Object.entries(p.weights).map(([id,w]) => `<div class="pref-row"><span>${h(names[id] || id)}</span><progress max="1" value="${Math.max(0,Math.min(1,Number(w)))}" aria-label="${h(names[id] || id)} 성향 가중치"></progress><span>${(100*w).toFixed(1)}%</span></div>`).join('')}</div>
    <p class="fine">수치는 가상 성향을 혼합하는 실험적 가중치예요. 실제 성향을 정확히 식별하거나 교환 성공 확률을 예측하는 수치가 아니에요.</p>
    <div class="outcomes"><button type="button" data-pref="accept" ${p.eligible ? '' : 'disabled'}>나라면 이 구성을 선택해요</button><button type="button" data-pref="reject" ${p.eligible ? '' : 'disabled'}>나라면 이 구성을 선택하지 않아요</button><button type="button" data-pref="reset">성향 초기화</button></div>
    <p class="fine" id="pref-message" role="status">${h(p.message)}</p>
    <p class="fine">같은 구성은 한 번만 반영해요. 브라우저 세션 또는 서버 재시작 시 초기화될 수 있어요. 교환 결과 버튼은 선호를 학습하지 않아요.</p>
  </div>`;
}
async function recordPreference(decision) {
  const view = S.view, p = view?.personalization;
  if (!p || S.busy) return;
  if (S.stale && decision !== 'reset') { $('#pref-message').textContent = '입력이 바뀌었어요. 다시 살펴본 뒤에 선호를 알려 주세요.'; return; }
  const btns = $$('[data-pref]'); btns.forEach(b => b.disabled = true);
  try {
    const result = await api('api/preferences', {token:p.token, decision});
    if (S.view !== view) return;
    view.personalization = result;
    $('#sec-preference').outerHTML = preferencePanel(result);
  } catch (e) {
    if (S.view === view && $('#pref-message')) $('#pref-message').textContent = typeof e.detail === 'string' ? e.detail : e.message;
    btns.forEach(b => b.disabled = b.dataset.pref !== 'reset' && !p.eligible);
  }
}

function renderResults(d = null) {
  const v = S.view, cmp = v.comparison, context = cmp.signals.filter(s => s.level !== 'caution');
  const used = new Set();
  const collect = ids => ids.forEach(id => v.sources[id] && used.add(id));
  [...v.cautions, ...v.official.checks, ...v.personal.checks, ...cmp.signals, ...v.to_check, ...v.perspectives.viewpoints].forEach(x => collect(x.source_ids));
  [...cmp.give, ...cmp.receive].forEach(i => collect([i.source_id]));
  const order = ['official', 'policy', 'community', 'opinion', 'dataset', 'model', 'input'];
  const srcs = [...used].sort((a, b) => order.indexOf(v.sources[a].kind) - order.indexOf(v.sources[b].kind));
  const mv = v.model_view;
  document.body.classList.add('has-view');
  $('#results').innerHTML = `
  ${renderDiff(d)}
  <div class="card" id="sec-cautions"><div class="sec-title"><h2>주요 살펴볼 점</h2><span class="count">${v.cautions.length}${v.more_cautions ? '+' + v.more_cautions : ''}</span>
    <button type="button" class="link" data-goto="form" style="margin-left:auto">입력 고치기</button></div>
    ${v.cautions.length ? v.cautions.map(c => `<div class="caution" data-kind="${h(c.kind)}"><span class="k">${h(c.kind_label)}</span><h3>${h(c.title)}</h3><p>${h(c.message)}</p>${evChips(c.source_ids)}</div>`).join('')
      : '<p class="none">입력한 범위에서 ‘살펴볼 점’으로 표시한 항목은 없어요. 확인하지 못한 정보는 아래 ‘게임에서 확인할 항목’에 있어요.</p>'}
    ${v.more_cautions ? `<p class="fine">이 밖에 ${v.more_cautions}개는 아래 규칙 확인 목록에서 볼 수 있어요.</p>` : ''}
  </div>

  <div class="card" id="sec-compare"><div class="sec-title"><h2>아이템 비교</h2></div>
    <div class="cmp"><div class="cmp-col"><h3>내가 주는 쪽 · ${cmp.give_quantity}개</h3>${cmp.give.map(itemCard).join('')}</div>
    <div class="cmp-col"><h3>내가 받는 쪽 · ${cmp.receive_quantity}개</h3>${cmp.receive.map(itemCard).join('')}</div></div>
    ${context.map(s => `<div class="sig"><h4><span class="pill ${s.level === 'unknown' ? 'unknown' : 'not_applicable'}">${h(STATUS[s.level])}</span> ${h(s.title)}</h4><p>${h(s.message)}</p>${evChips(s.source_ids)}</div>`).join('')}
    <p class="fine">위시 수는 인기를 살피는 단서이고 가격이나 교환비가 아니에요. 데이터에 없는 시세·dd·복각 여부는 표시하지 않아요.</p>
  </div>

  <div class="card" id="sec-rules"><div class="sec-title"><h2>상대 마이룰 확인</h2><span class="count">${v.personal.checks.length}</span></div>
    ${v.personal.status === 'none_provided' ? '<p class="none">상대에게 마이룰이 없다고 입력했어요.</p>' : v.personal.checks.map(checkRow).join('')}
    <p class="fine">마이룰은 게임의 공식 조건이 아니라 상대가 밝힌 개인 기준이에요.</p>
  </div>

  <div class="card" id="sec-official"><div class="sec-title"><h2>공식 교환 조건</h2></div>
    ${officialSummary(v.official)}
    ${v.official.checks.filter(c => c.status === 'fail').map(checkRow).join('')}
    <details class="more" ${v.official.status === 'blocked' ? '' : ''}><summary>항목별로 보기 (${v.official.checks.length})</summary>${v.official.checks.filter(c => c.status !== 'fail').map(checkRow).join('')}</details>
  </div>

  <div class="card" id="sec-perspectives"><div class="sec-title"><h2>다른 이용자들의 관점</h2></div>
    <p class="fine" style="margin-top:0">교환 기준은 사람마다 달라요. 커뮤니티에서 확인된 서로 다른 관점이에요.</p>
    ${v.perspectives.viewpoints.map(p => `<div class="vp">${h(p.message)}${evChips(p.source_ids)}</div>`).join('')}
    ${mv ? `<div class="vp"><b>모델이 짚은 요인</b><p class="fine">긍정 요인: ${h(mv.positive_factors.join(', ') || '없음')} · 부담 요인: ${h(mv.negative_factors.join(', ') || '없음')}${mv.missing_information.length ? ' · 부족한 정보: ' + h(mv.missing_information.join(', ')) : ''}</p>${evChips(['model.analysis'])}</div>` : ''}
    <details class="more" ${v.perspectives.has_model_results ? 'open' : ''}><summary>성향이 다른 가상 이용자 8종 ${v.perspectives.has_model_results ? '의 판단' : '(설명만)'}</summary>
      <p class="fine">${h(v.perspectives.note)}</p>
      <div class="personas">${v.perspectives.personas.map(p => `<div class="persona"><h4>${h(p.name)}${p.leaning ? `<span class="lean">${h(p.leaning)}</span>` : ''}</h4>
        <div class="looks">주로 보는 것: ${h(p.looks_at.join(' · '))}</div><p>${h(p.reason || p.tendency)}</p></div>`).join('')}</div></details>
  </div>

  ${preferencePanel(v.personalization)}

  <div class="card" id="sec-todo"><div class="sec-title"><h2>게임에서 확인할 항목</h2><span class="count">${v.to_check.length}</span></div>
    ${v.to_check.length ? v.to_check.map((t, i) => `<label class="todo"><input type="checkbox" data-todo="${i}"><span><span class="who">${h(t.scope_label)}</span> <b>${h(t.title)}</b><p>${h(t.message)}</p></span></label>`).join('')
      : '<p class="none">입력한 범위에서는 추가로 확인이 필요한 항목이 없어요.</p>'}
    <p class="fine">확인하지 못한 값은 추측하지 않고 여기에 남겨 뒀어요. 체크 표시는 이 화면에서만 쓰는 메모예요.</p>
  </div>

  <div class="card" id="sec-sources"><div class="sec-title"><h2>근거와 출처</h2><span class="count">${srcs.length}</span></div>
    <p class="fine" style="margin-top:0">공식 규칙, 커뮤니티 관행, 개인 의견, 관측 데이터, 프로젝트 해석을 구분해서 보여 드려요.</p>
    ${srcs.map(id => { const s = v.sources[id]; return `<div class="src" id="src-${h(id)}"><h4><span class="evb" data-kind="${h(s.kind)}">${h(s.kind_label)}</span>${h(s.title)}</h4><p>${h(s.summary)}${s.verified_on ? ` <span class="opt">확인일 ${h(s.verified_on)}</span>` : ''}</p>${s.url ? `<a href="${h(s.url)}" target="_blank" rel="noopener noreferrer">${h(s.url.length > 70 ? s.url.slice(0, 70) + '…' : s.url)}</a>` : ''}</div>`; }).join('')}
  </div>

  <div class="card" id="sec-outcome"><div class="sec-title"><h2>교환 결과 기록</h2></div>
    <p class="fine" style="margin-top:0">실제로 어떻게 됐는지 알려 주시면 이 분석과 함께 기록해요. 결과를 예측해서 채우지 않아요.</p>
    <div class="outcomes">${OUTCOMES.map(([k, t]) => `<button type="button" data-outcome="${k}" aria-pressed="false">${t}</button>`).join('')}</div>
    <label class="check-row"><input type="checkbox" id="simulated" ${v.trade_request.engine_request.profile_origin === 'synthetic' ? 'checked' : ''}> 시연용 합성 이벤트로 기록 (실제 교환 결과가 아님)</label>
    <div id="outcome-log"></div>
  </div>

  <details class="card" id="sec-dev"><summary><b>개발자용 · 공통 계약 원본</b> <span class="opt">trade_id ${h(v.trade_request.trade_id)}</span></summary>
    <p class="dev-note">팀 내부 확인용이에요. 내부 적합도는 실제 수락 가능성이 아니며 이용자 화면의 판단 근거로 쓰지 않아요. 분석 모드: ${h(v.mode.label)}${S.meta.model ? ` · 모델 ${h(S.meta.model.name)} ${h(S.meta.model.version)}${S.meta.model.release ? ' (' + h(S.meta.model.release) + ')' : ''}` : ''}</p>
    <p class="dev-note">TradeRequest v1.1</p><pre class="json">${h(JSON.stringify(v.trade_request, null, 2))}</pre>
    <p class="dev-note">TradeAnalysis v1.1</p><pre class="json">${h(JSON.stringify(v.analysis, null, 2))}</pre>
    <div id="dev-result"></div>
  </details>`;
}

async function recordOutcome(result) {
  if (S.busy || !S.view) return;
  if (S.stale) return say({name:S.meta.character.name, lines:['입력이 바뀌어서 아래 결과와 지금 구성이 달라요.', '다시 살펴본 뒤에 결과를 기록해 주세요.']});
  const v = S.view, btns = $$('[data-outcome]');
  btns.forEach(b => b.disabled = true);
  try {
    const trade_result = {trade_id:v.analysis.trade_id, previous_suitability_score:v.analysis.suitability_score, result, is_simulated:$('#simulated').checked};
    const res = await api('api/results', {trade_result, trade_analysis:v.analysis, trade_request:v.trade_request});
    btns.forEach(b => b.setAttribute('aria-pressed', String(b.dataset.outcome === result)));
    const label = Object.fromEntries(OUTCOMES);
    $('#outcome-log').innerHTML = `<ul class="hist">${res.history.map(e => `<li>${h(label[e.trade_result.result])} · ${e.origin === 'demo_simulated' ? '시연용 합성 이벤트' : '이용자가 알려 준 결과'} · ${h(new Date(e.recorded_at).toLocaleTimeString('ko-KR'))}</li>`).join('')}</ul><p class="fine">${h(res.receipt.personalization_note)}</p>`;
    $('#dev-result').innerHTML = `<p class="dev-note">TradeResult v1.1</p><pre class="json">${h(JSON.stringify(res.trade_result, null, 2))}</pre>`;
    say(res.character);
  } catch (e) {
    const c = {...S.meta.character.error}; c.lines = [e.message, '결과는 기록되지 않았어요.']; say(c);
  } finally { btns.forEach(b => b.disabled = false); }
}

/* ---------- events ---------- */
document.addEventListener('click', e => {
  const t = e.target.closest('button, [data-goto]'); if (!t) return;
  const d = t.dataset;
  if (d.retry) return location.reload();
  if (!S.meta) return;   // the first load failed: only "retry" does anything
  if (d.pick) return openPicker(d.pick);
  if (d.q) { const l = S.form[d.side][+d.i]; l.quantity = Math.min(1000, Math.max(1, l.quantity + Number(d.q))); touched(); return renderForm(); }
  if (d.del) { S.form[d.del].splice(+d.i, 1); touched(); return renderForm(); }
  if (d.unchip) { const k = d.unchip === 'wishlist' ? 'wishlist' : 'forbid'; S.form[k] = S.form[k].filter(x => x !== d.id); touched(); return renderForm(); }
  if (d.v && t.parentElement.dataset.tri) { S.form[t.parentElement.dataset.tri === 'wishlist' ? 'wishMode' : 'rulesMode'] = d.v; touched(); return renderForm(); }
  if (d.f) { S.picker[d.f] = S.picker[d.f] === d.v ? '' : d.v; return renderPicker(); }
  if (d.pickid) return picked(d.pickid);
  if (d.preset) { if (S.busy || !S.meta) return; const p = S.presets.find(x => x.id === d.preset); fillForm(structuredClone(p.trade_request), p.id); S.view = null; return analyze(); }
  if (d.reply) return reply(d.reply);
  if (d.act) return act(d.act, d.side, +d.i);
  if (d.src) return explainSource(d.src);
  if (d.outcome) return recordOutcome(d.outcome);
  if (d.pref) return recordPreference(d.pref);
  if (d.goto) { const el = d.goto === 'form' ? $('#form') : document.getElementById(d.goto); if (el) { el.scrollIntoView({behavior:'smooth', block:'start'}); el.classList.remove('flash'); void el.offsetWidth; el.classList.add('flash'); } return; }
});
$('#form').addEventListener('submit', e => { e.preventDefault(); analyze({diff:Boolean(S.view)}); });
$('#form').addEventListener('input', e => {
  const t = e.target, f = S.form, d = t.dataset;
  if (d.inv) f[d.inv].inv[d.id] = t.value;
  else if (d.trade) f[d.trade].trade[d.id] = t.value;
  else if (t.closest('.rule[data-rule]')) { const r = f.rules[t.closest('.rule').dataset.rule]; if (t.type === 'checkbox') r.on = t.checked; else r.strength = t.value; }
  else ({'free-text':() => f.freeText = t.value, 'free-strength':() => f.freeStrength = t.value, 'f-friends':() => f.friends = t.value,
    'f-state':() => { f.state = t.value; $('#f-sent-wrap').hidden = t.value !== 'awaiting_recipient'; }, 'f-sent':() => f.sent = t.value,
    'u-level':() => f.user.level = t.value, 'u-gp':() => f.user.gp = t.value, 'u-transfer':() => f.user.transfer = t.value,
    'c-level':() => f.cp.level = t.value, 'c-gp':() => f.cp.gp = t.value, 'c-transfer':() => f.cp.transfer = t.value}[t.id] || (() => {}))();
  touched();
});
$('#reset').onclick = () => { if (S.busy || !S.meta) return; S.form = blankForm(); S.view = S.prev = null; setStale(false); renderForm(); document.body.classList.remove('has-view');
  $('#results').innerHTML = '<div class="card empty"><p>아이템을 고르고 <b>도우미와 살펴보기</b>를 누르면, 규칙 확인과 아이템 비교, 근거를 여기에 정리해 드려요.</p></div>';
  $('#quick').hidden = true; $('#form-error').hidden = true; say(S.meta.character.guide); };
$('#free-mode').onclick = () => S.meta && say({name:S.meta.character.name, lines:['자유 교환은 지금의 공통 계약(v1.1)으로 표현할 방법이 없어서 살펴보지 못해요.', '없는 규칙을 만들어 적용하지 않으려고 비워 뒀어요. 아이템을 정한 제안으로 살펴봐 주세요.']});
$('#picker-close').onclick = closePicker;
$('#picker').addEventListener('click', e => { if (e.target.id === 'picker') closePicker(); });
$('#picker-q').addEventListener('input', renderPicker);
document.addEventListener('keydown', e => { if (e.key === 'Escape' && !$('#picker').hidden) closePicker(); });
$('#mode-badge').onclick = () => { if (S.meta) say({name:S.meta.character.name, lines:[S.meta.mode.kind === 'mock' ? S.meta.mode.notice : 'ML 모델이 연결되어 있어요. 모델 출력은 합성 판단을 학습한 결과이고 실제 이용자의 응답이 아니에요.']}); };

/* ---------- boot ---------- */
(async function boot() {
  try { S.pet = Mascot.create($('#stage'), {assets:'mascot/assets/'}); } catch { /* the page works without the mascot */ }
  $('#free-mode').setAttribute('aria-disabled', 'true');
  try {
    const [meta, items, presets] = await Promise.all([api('api/meta'), api('api/items'), api('api/presets')]);
    S.meta = meta; S.list = items.items; S.items = new Map(S.list.map(i => [i.item_id, i])); S.presets = presets.presets;
    const badge = $('#mode-badge'); badge.dataset.kind = meta.mode.kind; badge.textContent = meta.mode.kind === 'mock' ? 'Mock 모드 · ML 미연동' : 'ML 모델 연결됨';
    if (meta.mode.kind === 'mock') { $('#mode-notice').textContent = meta.mode.notice; $('#mode-notice').hidden = false; }
    $('#mode-fine').textContent = meta.trade_mode.note;
    $('#foot-observed').textContent = '위시 관측일 ' + meta.wish_observed_dates.join(', ');
    $('#preset-note').textContent = presets.note;
    $('#presets').innerHTML = S.presets.map(p => `<button type="button" class="preset" data-preset="${h(p.id)}" data-id="${h(p.id)}" aria-pressed="false"><b>${h(p.title)}</b><span>${h(p.summary)}</span></button>`).join('');
    renderForm(); say(meta.character.greeting);
    setTimeout(() => { if (!S.view && !S.busy && !S.form.give.length) say(meta.character.guide); }, 6000);
  } catch (e) {
    say({state:'error', label:'문제가 생겼어요', base:'error', lines:['서버에 연결하지 못했어요.', '잠시 뒤에 다시 시도해 주세요.']},
      '<button type="button" class="pickchip" data-retry="1">다시 시도</button>');
    $('#analyze').disabled = true;
  }
})();
})();
