/* General (player) mode. Three actions: pick a partner, pick items, decide.
   Everything the buddy says comes from the server (/api/game/*); this file only shows it.
   No score, weight or report is rendered here: those live in the technical demo mode (/tech). */
(function () {
  'use strict';

  const $ = (selector, root = document) => root.querySelector(selector);
  const el = (tag, attrs = {}, ...kids) => {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(attrs)) {
      if (value === false || value == null) continue;
      if (key === 'class') node.className = value;
      else if (key === 'text') node.textContent = value;
      else if (key.startsWith('data-') || key.startsWith('aria-') || key === 'role' || key === 'title' || key === 'type') node.setAttribute(key, value);
      else node[key] = value;
    }
    for (const kid of kids.flat()) if (kid != null && kid !== false) node.append(kid);
    return node;
  };

  const ICONS = [
    ['island_tree', '🌳'], ['island_background', '🌄'], ['island_rumble', '🧸'], ['island_ceiling', '🎏'],
    ['island_rug', '🧶'], ['island_ambient', '🎵'], ['island_bgm', '🎵'], ['island_front', '🪆'], ['island_deco', '🪴'],
    ['hom_hair', '💇'], ['hom_makeup_eyebrow', '✏️'], ['hom_makeup', '👁️'], ['hom_onepiece', '👗'], ['hom_tops', '👕'],
    ['hom_bottoms', '👖'], ['hom_outer', '🧥'], ['hom_acc_head', '🎩'], ['hom_acc_body', '🎒'], ['hom_acc', '🎈'],
    ['livly', '🎀'],
  ];
  const icon = key => (ICONS.find(([prefix]) => String(key || '').startsWith(prefix)) || [, '🎁'])[1];
  const TONE = {sorry: 'stop', oops: 'stop', worried: 'care', curious: 'care', happy: 'good', excited: 'good',
                cheer: 'good', hello: 'good'};

  const S = {
    boot: null, partner: null, mine: [], intro: null,
    give: new Map(), receive: new Map(),      // item_id -> quantity
    advice: null, status: 'idle',             // idle | draft | sent | done
    seq: 0, timer: null, pet: null, more: [], ask: null, tab: 'mine',
  };
  const channel = 'BroadcastChannel' in window ? new BroadcastChannel('livly-trade') : null;
  const notify = () => { try { channel && channel.postMessage({type: 'changed', at: Date.now()}); } catch { /* optional */ } };

  async function api(path, body) {
    const init = body === undefined ? {credentials: 'same-origin'}
      : {method: 'POST', credentials: 'same-origin', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)};
    const response = await fetch(path, init);
    let data = null;
    try { data = await response.json(); } catch { /* not JSON */ }
    if (!response.ok) {
      const text = data && (typeof data.detail === 'string' && response.status !== 502 ? data.detail : data.message);
      const error = new Error(text || '');
      error.status = response.status;
      throw error;
    }
    return data;
  }

  // ---- the buddy -----------------------------------------------------------
  function say(line, options = {}) {
    if (!line) return;
    $('#buddy').dataset.tone = options.tone || TONE[line.mood] || 'calm';
    $('#bubble-name').textContent = line.name || (S.boot && S.boot.character.name) || '도우미';
    $('#bubble-lines').replaceChildren(...line.lines.map(text => el('p', {text})));
    S.more = options.more || [];
    $('#bubble-more').hidden = true;
    $('#bubble-more').replaceChildren();
    if (S.pet) {
      S.pet.setState(line.base || 'idle');
      if (line.play) S.pet.play(line.play);
    }
    renderChips();
  }

  function fail(error) {
    const fallback = S.boot ? S.boot.character.lines.error : {mood: 'oops', base: 'error', play: 'surprise', lines: ['앗, 잠깐 문제가 생겼어요.', '조금 뒤에 다시 해 볼까요?']};
    say(error && error.message && error.status && error.status < 500 ? {...fallback, lines: [error.message]} : fallback);
  }

  function renderChips() {
    const chips = $('#chips');
    chips.replaceChildren();
    if (S.ask) {
      for (const option of S.ask.options) {
        chips.append(el('button', {type: 'button', class: 'chip answer', 'data-answer': option.id, text: option.label,
                                   onclick: () => answer(option.id)}));
      }
      return;
    }
    if (S.more.length && S.status === 'draft') {
      const open = !$('#bubble-more').hidden;
      chips.append(el('button', {type: 'button', class: 'chip', id: 'more-chip', 'aria-expanded': String(open),
                                 text: open ? '접기' : '조금 더 알려 줘', onclick: toggleMore}));
    }
  }

  function toggleMore() {
    const box = $('#bubble-more');
    if (box.hidden) box.replaceChildren(...S.more.map(text => el('li', {text})));
    box.hidden = !box.hidden;
    renderChips();
  }

  // ---- friends -------------------------------------------------------------
  function renderFriends() {
    const me = S.boot.me;
    $('#me').replaceChildren(
      el('span', {class: 'avatar', 'aria-hidden': 'true', text: me.avatar || '🐾'}),
      el('div', {}, el('strong', {text: `${me.nickname}님의 섬`}),
         el('span', {class: 'me-meta', text: `호무 Lv ${me.hom_level} · 가방 ${me.inventory.length}종 · ${me.gp_balance} GP`})));
    $('#friend-grid').replaceChildren(...S.boot.partners.map(friend => {
      const tags = [];
      if (friend.is_friend === false) tags.push(el('span', {class: 'tag off', text: '친구 아님'}));
      if (friend.hom_level != null && friend.hom_level < 10) tags.push(el('span', {class: 'tag off', text: 'Lv 10 미만'}));
      if (friend.wishlist_count) tags.push(el('span', {class: 'tag wish', text: `위시 ${friend.wishlist_count}`}));
      if (friend.has_myrule) tags.push(el('span', {class: 'tag', text: '마이룰'}));
      return el('button', {type: 'button', class: 'friend', 'data-partner': friend.user_id, onclick: () => choosePartner(friend.user_id)},
        el('span', {class: 'avatar', 'aria-hidden': 'true', text: friend.avatar || '🙂'}),
        el('span', {class: 'friend-name', text: friend.nickname}),
        el('span', {class: 'friend-level', text: `Lv ${friend.hom_level}`}),
        el('span', {class: 'tags'}, tags));
    }));
  }

  function showFriends() {
    clearTimeout(S.timer);
    S.seq++;
    Object.assign(S, {partner: null, advice: null, status: 'idle', ask: null});
    S.give.clear(); S.receive.clear();
    $('#app').dataset.phase = 'friends';
    $('#friends').hidden = false;
    $('#table').hidden = true;
    for (const id of ['actions', 'after', 'outcome']) $('#' + id).hidden = true;
    say(S.boot.character.lines.greeting);
    window.scrollTo({top: 0});
  }

  async function choosePartner(id) {
    try {
      const data = await api('/api/game/partners/' + encodeURIComponent(id));
      Object.assign(S, {partner: data.partner, mine: data.my_inventory, intro: data.companion,
                        advice: null, status: 'draft', ask: null, tab: 'mine'});
      S.give.clear(); S.receive.clear();
      $('#app').dataset.phase = 'table';
      $('#friends').hidden = true;
      $('#table').hidden = false;
      renderPartner(); renderTray(); renderBags(); renderActions();
      say(data.companion);
      window.scrollTo({top: 0});
    } catch (error) { fail(error); }
  }

  // ---- partner card --------------------------------------------------------
  function renderPartner() {
    const p = S.partner;
    $('#partner-avatar').textContent = p.avatar || '🙂';
    $('#partner-name').textContent = `${p.nickname}님`;
    $('#partner-meta').textContent = [`호무 Lv ${p.hom_level}`, p.is_friend === false ? '친구 아님' : p.is_friend ? '친구' : null]
      .filter(Boolean).join(' · ');
    $('#tray-receive-title').textContent = `${p.nickname}님에게 받을 것`;
    $('#bag-theirs-title').textContent = `${p.nickname}님의 가방`;
    $('#tab-theirs').textContent = `${p.nickname}님 가방`;
    $('#outcome-nick').textContent = p.nickname;

    const rule = $('#myrule');
    rule.classList.toggle('empty', !p.myrule.text.trim());
    if (!p.myrule.provided) rule.replaceChildren('마이룰을 불러오지 못했어요.');
    else if (!p.myrule.text.trim()) rule.replaceChildren('적어 둔 마이룰이 없어요.');
    else rule.replaceChildren(...clauseNodes(p.myrule));

    const chips = $('#wish-chips');
    const list = p.wishlist;
    if (!list.known) chips.replaceChildren(el('span', {class: 'muted', text: '위시리스트를 불러오지 못했어요.'}));
    else if (!list.items.length && !list.unresolved.length) chips.replaceChildren(el('span', {class: 'muted', text: '비어 있어요.'}));
    else {
      chips.replaceChildren(
        ...list.items.map(item => item.held
          ? el('button', {type: 'button', class: 'wish-chip held', 'data-wish': item.item_id, title: '내 가방에 있는 아이템이에요',
                          onclick: () => toggle('give', item.item_id)},
               el('span', {'aria-hidden': 'true', text: icon(item.category_key)}), item.name, el('b', {text: '보유'}))
          : el('span', {class: 'wish-chip'}, el('span', {'aria-hidden': 'true', text: icon(item.category_key)}), item.name)),
        ...list.unresolved.map(entry => el('span', {class: 'wish-chip unsure',
          title: entry.status === 'ambiguous' ? '이름이 여러 아이템과 겹쳐서 하나로 정하지 않았어요' : '어떤 아이템인지 찾지 못했어요'},
          entry.name, el('b', {text: '?'}))));
    }
  }

  function clauseNodes(myrule) {
    // The text exactly as the partner wrote it; each understood sentence becomes a span the buddy can point at.
    const text = myrule.text;
    const nodes = [];
    let cursor = 0;
    for (const clause of myrule.clauses) {
      const at = text.indexOf(clause.text, cursor);
      if (at < 0) return myrule.clauses.map(c => el('span', {class: 'clause line', 'data-rules': c.rule_ids.join(' '), text: c.text}));
      if (at > cursor) nodes.push(text.slice(cursor, at));
      nodes.push(el('span', {class: 'clause', 'data-rules': clause.rule_ids.join(' '), text: clause.text}));
      cursor = at + clause.text.length;
    }
    if (cursor < text.length) nodes.push(text.slice(cursor));
    return nodes;
  }

  function highlightRules(ids) {
    const wanted = new Set(ids || []);
    for (const node of document.querySelectorAll('#myrule .clause')) {
      node.classList.toggle('pointed', node.dataset.rules.split(' ').some(id => wanted.has(id)));
    }
  }

  // ---- tray and bags -------------------------------------------------------
  const bagOf = side => side === 'give' ? S.mine : S.partner.inventory;
  const find = (side, id) => bagOf(side).find(item => item.item_id === id);

  function toggle(side, id) {
    if (S.status !== 'draft') return;
    const map = S[side];
    if (map.has(id)) map.delete(id); else map.set(id, 1);
    if (side === 'give' && map.size === 1 && !S.receive.size) setTab('theirs');
    changed();
  }

  function step(side, id, delta) {
    if (S.status !== 'draft') return;
    const item = find(side, id);
    const next = Math.min(item.quantity, Math.max(1, S[side].get(id) + delta));
    S[side].set(id, next);
    changed();
  }

  function changed() {
    renderTray(); renderBags();
    clearTimeout(S.timer);
    S.seq++;
    S.advice = null; S.ask = null;
    highlightRules([]);
    renderActions();
    const lines = S.boot.character.lines;
    if (!S.give.size && !S.receive.size) return say(S.intro);
    if (!S.give.size) return say(lines.pick_give);
    if (!S.receive.size) return say(lines.pick_receive);
    const seq = S.seq;
    S.timer = setTimeout(() => advise(seq), 320);
  }

  const linesOf = map => [...map].map(([item_id, quantity]) => ({item_id, quantity}));

  async function advise(seq) {
    const thinking = setTimeout(() => { if (seq === S.seq) say(S.boot.character.lines.thinking); }, 350);
    try {
      const data = await api('/api/game/advice', {partner_id: S.partner.user_id, give: linesOf(S.give), receive: linesOf(S.receive)});
      if (seq !== S.seq) return;          // the tray changed while we were asking
      S.advice = data;
      say(data.companion, {tone: data.companion.tone, more: data.companion.more});
      highlightRules(data.companion.highlight_rules);
      renderActions();
      notify();
    } catch (error) {
      if (seq === S.seq) fail(error);
    } finally {
      clearTimeout(thinking);
    }
  }

  function renderTray() {
    $('#tray').dataset.status = S.status;
    for (const side of ['give', 'receive']) {
      const box = $('#tray-' + side);
      if (!S[side].size) {
        box.replaceChildren(el('p', {class: 'tray-empty', text: side === 'give' ? '내 가방에서 골라 주세요' : '상대 가방에서 골라 주세요'}));
        continue;
      }
      box.replaceChildren(...[...S[side]].map(([id, quantity]) => {
        const item = find(side, id);
        const locked = S.status !== 'draft';
        return el('div', {class: 'tray-item', 'data-item': id, 'data-rarity': item.rarity || ''},
          el('span', {class: 'tile-icon', 'aria-hidden': 'true', text: icon(item.category_key)}),
          el('span', {class: 'tray-name', text: item.name}),
          el('span', {class: 'stepper'},
            el('button', {type: 'button', 'aria-label': `${item.name} 하나 줄이기`, disabled: locked || quantity <= 1, text: '−', onclick: () => step(side, id, -1)}),
            el('span', {class: 'qty', 'aria-label': `${quantity}개`, text: String(quantity)}),
            el('button', {type: 'button', 'aria-label': `${item.name} 하나 늘리기`, disabled: locked || quantity >= item.quantity, text: '+', onclick: () => step(side, id, 1)})),
          el('button', {type: 'button', class: 'remove', 'aria-label': `${item.name} 빼기`, disabled: locked, text: '×', onclick: () => toggle(side, id)}));
      }));
    }
  }

  function renderBags() {
    const locked = S.status !== 'draft';
    for (const [side, target, wishLabel, wishTitle] of [
      ['give', '#tiles-mine', '상대 위시', `${S.partner.nickname}님 위시리스트에 있어요`],
      ['receive', '#tiles-theirs', '내 위시', '내 위시리스트에 있어요']]) {
      $(target).replaceChildren(...bagOf(side).map(item => {
        const picked = S[side].has(item.item_id);
        return el('button', {type: 'button', class: 'tile', 'data-item': item.item_id, 'data-rarity': item.rarity || '',
                             'aria-pressed': String(picked), disabled: locked, title: item.category || '',
                             onclick: () => toggle(side, item.item_id)},
          el('span', {class: 'tile-icon', 'aria-hidden': 'true', text: icon(item.category_key)}),
          el('span', {class: 'tile-name', text: item.name}),
          el('span', {class: 'tile-meta'},
            item.rarity ? el('span', {class: 'rarity', text: item.rarity}) : null,
            el('span', {class: 'count', text: `×${item.quantity}`})),
          item.wished ? el('span', {class: 'heart', title: wishTitle, text: `♥ ${wishLabel}`}) : null,
          item.tradeable === false ? el('span', {class: 'lock', text: '교환 불가'}) : null);
      }));
    }
    $('#bags').dataset.tab = S.tab;
    $('#bags').hidden = locked;
  }

  function setTab(tab) {
    S.tab = tab;
    $('#bags').dataset.tab = tab;
    $('#tab-mine').setAttribute('aria-selected', String(tab === 'mine'));
    $('#tab-theirs').setAttribute('aria-selected', String(tab === 'theirs'));
  }

  function renderActions() {
    const table = Boolean(S.partner);
    $('#actions').hidden = !table || S.status !== 'draft';
    $('#outcome').hidden = S.status !== 'sent';
    $('#after').hidden = S.status !== 'done';
    $('#send').disabled = !(S.advice && S.advice.can_send);
    $('#clear').disabled = !S.give.size && !S.receive.size;
  }

  // ---- decide --------------------------------------------------------------
  async function send() {
    if (!S.advice || !S.advice.can_send) return;
    const tradeId = S.advice.trade_id;
    $('#send').disabled = true;
    try {
      const data = await api('/api/game/send', {trade_id: tradeId});
      S.status = 'sent';
      renderTray(); renderBags(); renderActions();
      highlightRules([]);
      say(data.companion);
      notify();
      if (data.ask) {
        setTimeout(() => {
          if (S.status !== 'sent' || !S.advice || S.advice.trade_id !== tradeId) return;
          S.ask = data.ask;
          say(data.ask);
        }, 1300);
      }
    } catch (error) {
      if (error.status === 409) return changed();      // the composition is stale: look at it again
      fail(error);
      renderActions();
    }
  }

  async function answer(id) {
    const tradeId = S.advice && S.advice.trade_id;
    S.ask = null;
    renderChips();
    try {
      const data = await api('/api/game/preference', {trade_id: tradeId, answer: id});
      say(data.companion);
      notify();
    } catch (error) { fail(error); }
  }

  async function finish(result) {
    const tradeId = S.advice && S.advice.trade_id;
    for (const button of document.querySelectorAll('#outcome button')) button.disabled = true;
    try {
      const data = await api('/api/game/result', {trade_id: tradeId, result});
      S.status = 'done';
      S.ask = null;
      renderActions();
      say(data.companion);
      notify();
    } catch (error) {
      fail(error);
    } finally {
      for (const button of document.querySelectorAll('#outcome button')) button.disabled = false;
    }
  }

  function again() {
    S.status = 'draft';
    S.give.clear(); S.receive.clear();
    setTab('mine');
    changed();
  }

  // ---- start ---------------------------------------------------------------
  async function start() {
    try { S.pet = Mascot.create($('#stage'), {assets: 'mascot/assets/'}); } catch { /* the page works without the mascot */ }
    $('#demo-pill').addEventListener('click', () => {
      const note = $('#demo-note');
      note.hidden = !note.hidden;
      $('#demo-pill').setAttribute('aria-expanded', String(!note.hidden));
    });
    $('#back').addEventListener('click', showFriends);
    $('#to-friends').addEventListener('click', showFriends);
    $('#again').addEventListener('click', again);
    $('#clear').addEventListener('click', again);
    $('#send').addEventListener('click', send);
    $('#tab-mine').addEventListener('click', () => setTab('mine'));
    $('#tab-theirs').addEventListener('click', () => setTab('theirs'));
    for (const button of document.querySelectorAll('#outcome button')) {
      button.addEventListener('click', () => finish(button.dataset.result));
    }
    try {
      S.boot = await api('/api/game/bootstrap');
      $('#demo-note').textContent = S.boot.notice;
      renderFriends();
      showFriends();
    } catch (error) {
      $('#app').dataset.phase = 'error';
      fail(error);
    }
  }

  start();
})();
