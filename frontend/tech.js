/* Technical demo mode. Reads the record of the analysis that the general mode just ran
   (GET /api/tech/trace, same browser session) and shows every stage. It never runs a
   separate analysis path: the scenario buttons call the same /api/game/advice. */
(function () {
  'use strict';

  const $ = (selector, root = document) => root.querySelector(selector);
  const el = (tag, attrs = {}, ...kids) => {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(attrs)) {
      if (value === false || value == null) continue;
      if (key === 'class') node.className = value;
      else if (key === 'text') node.textContent = value;
      else if (key.startsWith('data-') || key.startsWith('aria-') || ['role', 'title', 'type', 'scope', 'style', 'tabindex'].includes(key)) node.setAttribute(key, value);
      else node[key] = value;
    }
    for (const kid of kids.flat(Infinity)) if (kid != null && kid !== false) node.append(kid);
    return node;
  };

  const STATUS = {pass: ['✓', '통과'], fail: ['✕', '불충족'], unknown: ['?', '미확인'], not_applicable: ['–', '해당 없음'],
                  preference_mismatch: ['△', '선호와 다름']};
  const SUMMARY = {blocked: '불충족 항목 있음', unknown: '미확인 항목 있음', passed_on_inputs: '입력 기준 통과',
                   required_mismatch: '필수 조건 위반', preference_mismatch: '선호와 다름', matched: '어긋나지 않음',
                   none_provided: '마이룰 없음'};
  const TOPIC = {official_fail: '공식 조건 불충족', required_conflict: '필수 마이룰 위반', official_unknown: '공식 조건 미확인',
                 mutual_wish: '서로의 위시템', partner_wish: '상대 위시템', partner_wish_some: '상대 위시템(일부)', my_wish: '내 위시템',
                 wishlist_ambiguous: '위시리스트 이름 모호', preferred_mismatch: '선호 마이룰과 다름', unparsed_rule: '해석하지 못한 마이룰',
                 rules_unknown: '마이룰 미제공', info_scarce: '상대 정보 부족', give_higher_rarity: '보내는 쪽 희귀도가 높음',
                 give_higher_wish: '보내는 쪽 위시 수가 많음', styles_positive: '성향 판단이 대체로 수락 방향',
                 styles_mixed: '성향 판단이 엇갈림', styles_hesitant: '성향 판단이 대체로 거절 방향',
                 balance: '양쪽의 차이(사실만)', side_facts: '양쪽의 차이(요청 시에만)', all_clear: '특이 사항 없음',
                 taste_like: '취향 질문(마음에 든 교환과 닮음)', taste_dislike: '취향 질문(취향이 아니던 교환과 닮음)'};
  // How the analysis was turned into one sentence (companion.read).
  const READ_KIND = {tension: '양쪽으로 엇갈리는 차이 + 관점에 따른 엇갈림', reason: '한쪽 차이 + 관점에 따른 엇갈림',
                     differ: '관점에 따른 엇갈림(이유로 댈 차이 없음)', hesitant_reason: '망설일 수 있음 + 그 이유',
                     hesitant: '망설일 수 있음', heads_up: '보내는 쪽이 더 큰 차이(사실만)', both_ways: '양쪽의 차이를 나란히(사실만)',
                     welcome: '양쪽 입장 모두 걸리는 데 없음'};
  const VIEW_STATE = {differ: '엇갈림', welcome: '대체로 수락 방향', hesitant: '대체로 거절 방향', unclear: '뚜렷하지 않음'};
  const DIMENSION = {rarity: '희귀도', supply: '한정·판매 상태', demand: '위시 수'};
  const SIDE = {give: '보내는 쪽이 큼', receive: '받는 쪽이 큼'};
  const SEAT = {favorable: '긍정', neutral: '중립', unfavorable: '부정', unknown: '판단 불가'};
  const CLAUSE = {parsed: '규칙으로 해석', partial: '일부만 해석', unparsed: '미확인', note: '인사·소개', no_constraint: '제한 없음', exception: '예외 조건'};
  const VIA = {contract: '계약 규칙', extension: '확장 규칙', unresolved: '미해석(unparsed)'};
  const MATCH = {item_id: '아이템 ID', exact_name: '이름 완전 일치', unique_partial_name: '이름 일부(후보 1개)',
                 partial_name: '이름 일부(후보 여러 개)', name: '이름'};
  const WISH = {matched: '일치', ambiguous: '모호 · 선택 안 함', not_found: '찾지 못함'};
  const ANSWER = {like: '마음에 들어요!', dislike: '제 취향은 아니에요.', unsure: '아직 잘 모르겠어요.'};
  const EVENT = {advice: '조언', sent: '신청', ask: '취향 질문', answer: '응답 반응', result: '결과 반응'};
  const RESULT = {pending: '응답 대기', accepted: '상대 수락', completed: '교환 성사', rejected: '거절', cancelled: '신청 취소', expired: '만료'};
  const CLASSES = [['accept', '수락', 'var(--series-1)'], ['reject', '거절', 'var(--series-2)'], ['abstain', '보류', 'var(--series-3)']];
  const EXAMPLES = ['같은 레어도끼리 교환해요!', '위시템 우선이에요~', '위시템만 받아요', '나무는 나무끼리 부탁드려요', '1:1 교환만 해요',
                    '같은 레어도끼리 교환해요. 단, 위시템이면 레어도 상관없어요!', '레어도는 상관없어요', '분위기 맞는 아이템이면 환영이에요',
                    // Two negations that must not become the opposite rule (both stay 미확인),
                    // and a compound sentence whose second half must not be lost.
                    '위시템은 안 받아요', '레어도가 다르면 좋아요', '레어도는 상관없지만 수량은 맞춰 주세요'];

  const S = {trace: null, selected: null, personas: {}};

  async function api(path, body) {
    const init = body === undefined ? {credentials: 'same-origin'}
      : {method: 'POST', credentials: 'same-origin', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)};
    const response = await fetch(path, init);
    const data = await response.json().catch(() => null);
    if (!response.ok) throw new Error((data && (typeof data.detail === 'string' ? data.detail : data.message)) || `요청 실패 (${response.status})`);
    return data;
  }

  // ---- small builders --------------------------------------------------------
  const put = (node, ...kids) => node.replaceChildren(...kids.flat(Infinity).filter(kid => kid != null && kid !== false));
  const two = n => String(n).padStart(2, '0');
  const time = iso => {
    if (!iso) return '';
    const d = new Date(iso);
    return `${two(d.getHours())}:${two(d.getMinutes())}:${two(d.getSeconds())}`;
  };
  const when = iso => el('span', {class: 'nowrap', text: time(iso)});
  const num = (value, digits = 3) => Number(value).toFixed(digits);
  const pct = value => (value * 100).toFixed(1) + '%';
  const signed = value => (value > 0 ? '+' : value < 0 ? '−' : '±') + Math.abs(value).toFixed(3);
  const code = text => el('code', {text: String(text)});
  const note = text => el('p', {class: 'note', text});
  const status = s => {
    const [mark, label] = STATUS[s] || ['·', s];
    return el('span', {class: 'status', 'data-s': s}, el('span', {'aria-hidden': 'true', text: mark}), label);
  };
  const tag = (text, kind) => el('span', {class: 'tag' + (kind ? ' ' + kind : ''), text});

  function table(headers, rows, caption) {
    return el('div', {class: 'table-wrap'}, el('table', {},
      caption ? el('caption', {text: caption}) : null,
      el('thead', {}, el('tr', {}, headers.map(h => el('th', {scope: 'col', text: h})))),
      el('tbody', {}, rows.length ? rows.map(row => el('tr', {}, row.map(cell => el('td', {}, cell))))
        : el('tr', {}, el('td', {colSpan: headers.length, class: 'none', text: '해당하는 항목이 없습니다.'})))));
  }

  function facts(pairs) {
    return el('dl', {class: 'facts'}, pairs.filter(Boolean).map(([k, v]) => el('div', {}, el('dt', {text: k}), el('dd', {}, v))));
  }

  function json(title, value) {
    return el('details', {class: 'json'}, el('summary', {text: title}), el('pre', {text: JSON.stringify(value, null, 2)}));
  }

  // ---- sections --------------------------------------------------------------
  function renderFlow(t, trace) {
    const w = t.wishlist.partner.summary, m = t.myrule.summary || {rules: 0, unresolved_rules: 0};
    const model = trace.model || {};
    const score = t.analysis.suitability_score;
    const steps = [
      ['프로필 로드', `${t.partner} · ${trace.source.label || trace.source.kind}`],
      ['위시리스트 매칭', `일치 ${w.matched} · 모호 ${w.ambiguous} · 못 찾음 ${w.not_found}`],
      ['마이룰 해석', t.myrule.status === 'not_provided' ? '마이룰 미제공(미확인)' : `규칙 ${m.rules} · 미해석 ${m.unresolved_rules}`],
      ['공통 계약', 'TradeRequest v1.1 검증 통과'],
      ['규칙 검사', `공식 ${SUMMARY[t.official.status]} · 마이룰 ${SUMMARY[t.personal.status]}`],
      ['ML 모델', trace.mode.kind === 'model' ? `${model.name || '모델'} ${model.version || ''} · ${score == null ? '판단 보류' : score + '점'}` : 'Mock (미연동)'],
      ['개인화', trace.personalization_enabled ? `명시적 응답 ${(t.personalization.current || {}).observations || 0}건 반영` : '미연결'],
      ['캐릭터 대사', TOPIC[t.companion.trace.chosen] || t.companion.trace.chosen],
    ];
    $('#flow-lead').textContent = `${t.partner}님과의 교환 · ${t.give.join(', ')} ⇄ ${t.receive.join(', ')} · ${time(t.at)} 분석`;
    $('#flow').replaceChildren(...steps.map(([title, text], i) =>
      el('li', {}, el('span', {class: 'step-no', text: String(i + 1)}), el('strong', {text: title}), el('span', {text}))));
  }

  function renderReading(reading) {
    // Returns the blocks themselves, not a wrapper: each must be a direct child of the card's grid,
    // so that on a phone the wide table scrolls inside its own frame instead of widening the card.
    if (!reading) return [note('모델이 연결되지 않았거나 공식 조건·필수 마이룰 위반이 있어, 분석을 문장으로 옮기지 않았습니다.')];
    const names = ids => ids.length ? ids.map(id => (S.personas[id] || {name: id}).name).join(', ') : '없음';
    const views = reading.views;
    return [
      facts([
        ['8개 성향의 방향', `${VIEW_STATE[views.state] || views.state} · 수락 쪽 ${views.accept.length}개(${names(views.accept)}) · 거절 쪽 ${views.reject.length}개(${names(views.reject)})`],
        ['내 입장에서 본 집계', views.player_side ? `${SEAT[views.player_side] || views.player_side} (방향을 뒤집은 외삽)` : '없음'],
        ['문장 유형', reading.kind ? el('span', {}, tag(READ_KIND[reading.kind] || reading.kind, 'on'), ' ', code(reading.kind)) : '덧붙일 것이 없어 가벼운 반응만'],
        ['일반 화면 반영', reading.said],
      ]),
      table(['차이', '데이터의 사실', '이 차이를 먼저 보는 성향', '그 성향의 방향 (수락 − 거절)', '이유로 인정', '대사'],
        reading.contrasts.map(c => [
          `${DIMENSION[c.dimension] || c.dimension} · ${SIDE[c.side] || c.side}`, c.fact, names(c.camp),
          c.camp_lean == null ? '–' : signed(c.camp_lean),
          c.backed ? tag('방향 일치', 'on') : tag('불일치'),
          c.spoken ? tag('사용', 'on') : tag('요청 시에만')]),
        `방향이 ±${views.margin} 이상일 때만 기울었다고 봅니다. 상대는 내가 보내는 것을 받으므로, 보내는 쪽이 클 때는 수락(+), 받는 쪽이 클 때는 거절(−) 방향이어야 일치입니다.`),
      note(reading.note)];
  }

  function renderVoice(t) {
    const spoken = t.companion.spoken, trace = t.companion.trace;
    $('#voice').replaceChildren(
      el('div', {class: 'said'},
        el('div', {class: 'said-name', text: `${spoken.name} · 일반 모드 화면에 나간 말`}),
        spoken.lines.map(text => el('p', {text}))),
      facts([
        ['고른 주제', el('span', {}, tag(TOPIC[trace.chosen] || trace.chosen, 'on'), ' ', code(trace.chosen))],
        ['말투·표정', `${trace.tone} · ${trace.mood} (애니메이션 ${spoken.base}${spoken.play ? ' + ' + spoken.play : ''})`],
        ['문장 변형', `${trace.variant + 1} / ${trace.variant_count} (교환 구성으로 고정 선택)`],
        ['덧붙인 한마디', trace.aside ? (TOPIC[trace.aside] || trace.aside) : '없음'],
        ['신청 가능 여부', trace.can_send ? '가능' : '불가 (공식 조건 불충족)'],
        ['취향 언급', trace.taste.reason],
      ]),
      note(trace.policy),
      el('h3', {text: '분석을 한 문장으로 옮긴 근거'}),
      ...renderReading(trace.reading),
      el('h3', {text: '후보 주제와 우선순위'}),
      table(['순위', '주제', '근거', '처리'], trace.candidates.map(c => [
        String(c.rank), el('span', {}, TOPIC[c.topic] || c.topic, el('br'), code(c.topic)), c.reason,
        c.spoken ? tag('말함', 'on') : c.added ? tag('덧붙임', 'on') : c.skipped ? tag('이미 말해서 건너뜀') : tag('요청 시에만')])),
      el('h3', {text: '‘조금 더 알려 줘’를 눌렀을 때만 나오는 말'}),
      spoken.more.length ? el('ul', {class: 'plain'}, spoken.more.map(text => el('li', {text}))) : note('없습니다.'),
      el('h3', {text: '이 교환에서 캐릭터가 한 말 전체'}),
      table(['시각', '종류', '대사', '주제'], t.companion.events.map(e => [
        when(e.at), EVENT[e.kind] || e.kind, e.lines.join(' '), code(e.topic || '')])));
  }

  function renderProfile(t, trace) {
    const raw = t.profile.partner_raw;
    $('#profile').replaceChildren(
      el('p', {class: 'warn-line', text: trace.notice}),
      facts([
        ['프로필 출처', `${trace.source.label || ''} (${trace.source.kind}) · 게임 연동 ${trace.source.connected_to_game ? '있음' : '없음'}`],
        ['닉네임 / ID', `${raw.nickname} / ${raw.user_id}`],
        ['호무 레벨', String(raw.hom_level)],
        ['친구 관계', t.profile.are_friends === true ? '친구' : t.profile.are_friends === false ? '친구 아님' : '미확인'],
        ['GP / 인계 ID', `${raw.gp_balance} GP / ${raw.transfer_id_registered ? '등록' : '미등록'}`],
        ['가방', `${Object.keys(raw.inventory || {}).length}종 (교환 불가 표시 ${(raw.not_tradeable || []).length}종)`],
      ]),
      note('아래 원본이 그대로 파이프라인에 들어갑니다. 이용자가 상대의 위시리스트나 마이룰을 다시 입력하지 않습니다.'),
      json('상대 프로필 원본 JSON', raw),
      json('내 프로필 원본 JSON', t.profile.viewer_raw));
  }

  function wishTable(resolved) {
    return table(['프로필에 적힌 값', '매칭 방법', '결과', '연결된 아이템 / 후보'], resolved.entries.map(e => [
      e.input.item_id ? code(e.input.item_id) : e.input.name,
      MATCH[e.method] || e.method || '',
      tag(WISH[e.status], e.status === 'matched' ? 'on' : 'off'),
      e.status === 'matched' ? el('span', {}, e.name, ' ', code(e.item_id))
        : e.status === 'ambiguous' ? `후보 ${e.candidates.length}개: ${e.candidate_names.join(', ')}` : (e.note || '')]));
  }

  function renderWishlist(t) {
    const p = t.wishlist.partner;
    $('#wishlist').replaceChildren(
      p.known ? facts([['상대 위시리스트', `일치 ${p.summary.matched} · 모호 ${p.summary.ambiguous} · 못 찾음 ${p.summary.not_found}`],
                       ['계약에 실린 아이템 ID', p.item_ids.length ? el('span', {}, p.item_ids.map(id => [code(id), ' '])) : '없음(빈 위시리스트)'],
                       ['후보로만 남긴 아이템', p.uncertain.length ? el('span', {}, p.uncertain.map(id => [code(id), ' '])) : '없음']])
        : note('프로필 출처가 위시리스트를 주지 않았습니다. 빈 목록이 아니라 미확인(null)으로 전달합니다.'),
      wishTable(p),
      note('ID → 이름 완전 일치 → 후보가 하나뿐인 이름 일부 순서로 찾습니다. 여러 아이템과 겹치는 이름은 자동으로 고르지 않고, 그 후보를 제안에 넣으면 ‘위시템만’ 조건을 위반이 아니라 미확인으로 판정합니다.'),
      el('details', {class: 'json'}, el('summary', {text: '내 위시리스트 매칭 결과'}), wishTable(t.wishlist.viewer)));
  }

  function ruleTables(parsed) {
    return [
      table(['#', '문장', '판정', '설명', '규칙'], parsed.clauses.map(c => [
        String(c.index + 1), c.text, tag(CLAUSE[c.status] || c.status, ['unparsed', 'partial'].includes(c.status) ? 'off' : c.status === 'parsed' ? 'on' : ''),
        c.reason || '', c.rule_ids.join(', ')]), '문장별 해석'),
      table(['ID', '해석', '강도', '전달 방식', '계약 kind', '값'], parsed.interpretations.map(i => [
        i.rule_id, i.label, tag(i.strength === 'required' ? '필수' : '선호', i.strength === 'required' ? 'req' : ''),
        VIA[i.via] || i.via, code(i.contract_kind || i.kind), i.value == null ? '' : String(i.value)]), '구조화된 규칙'),
    ];
  }

  function renderMyrule(t) {
    const parsed = t.myrule;
    if (parsed.status === 'not_provided') {
      $('#myrule').replaceChildren(note('프로필 출처가 마이룰을 주지 않았습니다. ‘규칙 없음’이 아니라 미확인(rules = null)으로 전달합니다.'));
      return;
    }
    const s = parsed.summary;
    $('#myrule').replaceChildren(
      el('h3', {text: '원문'}),
      el('blockquote', {class: 'source', text: parsed.source_text || '(비어 있음)'}),
      facts([['문장', `${s.clauses}개 (규칙 ${s.parsed} · 일부만 해석 ${s.partial} · 미확인 ${s.unparsed} · 예외 ${s.exceptions} · 제한 없음 ${s.no_constraint} · 인사 ${s.notes})`],
             ['만든 규칙', `${s.rules}개 (그중 미해석 ${s.unresolved_rules}개)`]]),
      ...ruleTables(parsed),
      note('계약 v1.1에 없는 표현(예: “나무는 나무끼리”, 예외 조건)은 계약에는 unparsed로 싣고, 서비스 계층의 확장 규칙으로 기존 규칙 검사기가 판정합니다. ML 모델은 학습 때와 같은 형태의 입력만 받습니다.'),
      json('확장 규칙 JSON (규칙 검사기 전용)', t.extensions));
  }

  function checkTable(checks, personal) {
    const headers = personal ? ['규칙', '강도', '결과', '설명', '판정 방식'] : ['대상', '항목', '결과', '설명'];
    return table(headers, checks.map(c => personal
      ? [el('span', {}, c.title, c.details.rule_id ? el('span', {class: 'dim', text: ` (${c.details.rule_id})`}) : null),
         c.details.strength ? tag(c.details.strength_label, c.details.strength === 'required' ? 'req' : '') : '',
         status(c.status), c.message,
         c.details.extension ? `확장 규칙 (${c.details.interpreted_as})` : c.code === 'unparsed' ? '해석하지 않음' : '계약 규칙']
      : [c.scope_label, c.title, status(c.status), c.message]));
  }

  function renderChecks(t) {
    $('#official').replaceChildren(
      facts([['요약', tag(SUMMARY[t.official.status], t.official.status === 'passed_on_inputs' ? 'on' : 'off')]]),
      checkTable(t.official.checks, false),
      note('공식 조건은 ML과 분리된 결정적 검사입니다. 불충족 항목이 있으면 모델 출력과 관계없이 신청할 수 없습니다.'));
    $('#personal').replaceChildren(
      facts([['요약', tag(SUMMARY[t.personal.status], ['matched', 'none_provided'].includes(t.personal.status) ? 'on' : 'off')]]),
      checkTable(t.personal.checks, true),
      note('필수 마이룰 위반이 확정되면 계약 규칙에 따라 적합도를 0으로 고정합니다. 해석하지 못한 문장은 위반으로도 통과로도 보지 않습니다.'));
  }

  function segments(probabilities, name) {
    return el('div', {class: 'seg', role: 'img', 'aria-label': `${name}: ` + CLASSES.map(([k, label]) => `${label} ${pct(probabilities[k])}`).join(', ')},
      CLASSES.filter(([k]) => probabilities[k] > 0.0005).map(([k, label, color]) =>
        el('span', {style: `flex:${probabilities[k]} 1 0;background:${color}`, 'data-tip': `${name} · ${label} ${pct(probabilities[k])}`, tabindex: '0'})));
  }

  function renderModel(t, trace) {
    const a = t.analysis, box = $('#model');
    if (trace.mode.kind !== 'model') {
      box.replaceChildren(note(trace.mode.notice || 'ML 모델이 연결되지 않은 Mock 모드입니다. 성향별 판단을 만들지 않았습니다.'));
      return;
    }
    const model = trace.model || {};
    const rows = (a.agent_results || []).filter(r => r.probabilities);
    put(box,
      el('p', {class: 'warn-line', text: '가상 교환 성향 8종의 합성 판단을 학습한 모델 출력입니다. 실제 상대의 수락 확률이 아닙니다.'}),
      facts([
        ['모델', `${model.name || ''} · v${model.version || ''}${model.release ? ' · release ' + model.release : ''}`],
        ['집계 적합도', a.suitability_score == null ? '판단 보류 (null)' : `${a.suitability_score} / 100 → ${a.assessment}`],
        ['신뢰도 / 위험', `${a.confidence} / ${a.risk_level}`],
        a.rule_conflicts.length ? ['확정된 조건 위반', el('ul', {class: 'plain'}, a.rule_conflicts.map(text => el('li', {text})))] : null,
      ]),
      a.rule_conflicts.length ? note('확정된 조건 위반이 있어 계약 규칙에 따라 적합도를 0으로 고정했습니다. 아래 분포는 모델이 낸 값 그대로입니다.') : null,
      el('div', {class: 'legend', 'aria-hidden': 'true'}, CLASSES.map(([, label, color]) =>
        el('span', {}, el('i', {style: `background:${color}`}), label))),
      table(['교환 성향', '주로 보는 것', '분포', '수락', '거절', '보류'], rows.map(r => {
        const persona = S.personas[r.persona_id] || {name: r.persona_id, looks_at: []};
        return [el('span', {}, persona.name, el('span', {class: 'dim', text: ` ${r.persona_id}`})), persona.looks_at.slice(0, 3).join(' · '),
                segments(r.probabilities, persona.name), pct(r.probabilities.accept), pct(r.probabilities.reject), pct(r.probabilities.abstain)];
      })),
      t.model_view ? facts([
        ['긍정 요인', t.model_view.positive_factors.join(' / ') || '없음'],
        ['부담 요인', t.model_view.negative_factors.join(' / ') || '없음'],
        ['부족한 정보', t.model_view.missing_information.join(' / ') || '없음']]) : null,
      note('일반 모드의 캐릭터는 이 숫자를 읽지 않습니다. 판단이 어느 쪽으로 기울었는지, 그 방향이 양쪽 아이템의 어떤 차이와 맞는지만 한 문장으로 옮깁니다(‘캐릭터 대사와 선택 근거’의 표).'));
  }

  function weightBars(current, before) {
    const ids = Object.keys(current.weights);
    const top = Math.max(0.25, Math.ceil(Math.max(...ids.map(id => current.weights[id])) * 20) / 20);
    const uniform = 1 / ids.length;
    return el('div', {class: 'bars', style: `--ref:${(uniform / top * 100).toFixed(2)}%`},
      el('div', {class: 'bars-head'}, el('span', {text: '교환 성향'}), el('span', {text: `가중치 (0 – ${top.toFixed(2)})`}),
         el('span', {text: '값'}), el('span', {text: '변화'})),
      ids.map(id => {
        const name = (S.personas[id] || {name: id}).name, value = current.weights[id];
        const delta = before ? value - before.weights[id] : null;
        return el('div', {class: 'bar-row'},
          el('span', {class: 'bar-label', text: name}),
          el('span', {class: 'bar-track', 'data-tip': `${name} · 가중치 ${num(value)}${delta == null ? '' : ' · 변화 ' + signed(delta)}`, tabindex: '0'},
             el('span', {class: 'bar-fill', style: `width:${(value / top * 100).toFixed(2)}%`})),
          el('span', {class: 'bar-value', text: num(value)}),
          el('span', {class: 'bar-delta', text: delta == null || Math.abs(delta) < 0.0005 ? '' : signed(delta)}));
      }),
      el('p', {class: 'bars-ref', text: `점선: 응답이 없을 때의 균등 가중치 ${num(uniform)}`}));
  }

  function topChanges(entry) {
    if (!entry.weights_before || !entry.weights_after) return '';
    const rows = Object.keys(entry.weights_after).map(id => [id, entry.weights_after[id] - entry.weights_before[id]])
      .filter(([, d]) => Math.abs(d) >= 0.0005).sort((a, b) => Math.abs(b[1]) - Math.abs(a[1])).slice(0, 3);
    return rows.length ? rows.map(([id, d]) => `${(S.personas[id] || {name: id}).name} ${signed(d)}`).join(', ') : '가중치 변화 없음';
  }

  function renderBayes(t, trace) {
    const p = t.personalization, box = $('#bayes');
    if (!trace.personalization_enabled || !p.current) {
      box.replaceChildren(note('개인화 모델이 연결되지 않았습니다(Mock 모드). 가중치를 만들지 않았습니다.'));
      return;
    }
    const before = p.after_answer ? p.at_analysis : null;
    box.replaceChildren(
      el('p', {class: 'warn-line', text: '이 브라우저 세션의 명시적 응답만 반영한 값입니다. 검증된 성향 진단이 아닙니다.'}),
      facts([
        ['반영된 응답', `${p.current.observations}건 (합성 프로필 세션)`],
        ['이 교환을 내 관점으로 다시 본 결과', `${(p.after_answer || p.at_analysis).assessment} (일반 화면에는 숫자로 내보내지 않습니다)`],
        ['학습 대상 여부', p.at_analysis.eligible ? '가능' : '제외 (공식 조건 미충족 또는 필수 마이룰 위반)'],
        ['취향 질문', `${p.ask.asked ? '물어봄' : '묻지 않음'} · ${p.ask.reason}`],
        ['이 교환의 응답', p.ask.answer ? ANSWER[p.ask.answer] : '없음 (응답이 없으면 학습하지 않습니다)'],
      ]),
      el('h3', {text: before ? '현재 가중치 (이 교환의 응답 전과 비교)' : '현재 가중치'}),
      weightBars(p.current, before),
      el('h3', {text: '응답 기록과 가중치 변화'}),
      table(['시각', '응답', '학습', '변화가 큰 성향', '비고'], p.history.map(h => [
        when(h.at), ANSWER[h.answer] || h.answer, h.updated ? tag('반영', 'on') : tag('반영 안 함'), topChanges(h), h.note || ''])),
      note('‘마음에 들어요’는 accept, ‘제 취향은 아니에요’는 reject로 Bayesian 갱신에 들어갑니다. ‘아직 잘 모르겠어요’와 무응답, 교환 결과(성사·거절)는 학습에 쓰지 않습니다.'));
  }

  function renderContract(t) {
    $('#contract').replaceChildren(
      note('공통 계약 v1.1 스키마는 수정하지 않았습니다. 프로필에서 만든 요청과 모델이 돌려준 분석이 모두 계약 검증을 통과한 그대로입니다.'),
      json('TradeRequest v1.1', t.trade_request),
      json('TradeAnalysis v1.1', t.analysis));
  }

  function renderResults(t) {
    put($('#results'),
      table(['기록 시각', '결과', '이전 적합도', '시연 여부', '출처'], t.results.map(r => [
        when(r.recorded_at), `${RESULT[r.trade_result.result] || r.trade_result.result} (${r.trade_result.result})`,
        r.trade_result.previous_suitability_score == null ? 'null' : String(r.trade_result.previous_suitability_score),
        r.trade_result.is_simulated ? '시연(is_simulated)' : '실제 보고', r.origin])),
      note('TradeResult v1.1 그대로 기록합니다. 일반 모드의 ‘상대의 응답’은 시연을 위해 이용자가 직접 고른 값입니다.'),
      t.results.length ? json('TradeResult 기록 JSON', t.results) : null);
  }

  // ---- page ------------------------------------------------------------------
  function render(trace) {
    S.trace = trace;
    const model = trace.model || {};
    $('#model-badge').textContent = trace.mode.kind === 'model' ? `ML ${model.release || ''} · ${model.name || ''} ${model.version || ''}` : 'Mock (ML 미연동)';
    $('#model-badge').dataset.kind = trace.mode.kind;
    $('#limits').replaceChildren(...trace.limits.map(text => el('li', {text})));
    $('#recent').replaceChildren(trace.trades.length ? el('h3', {text: '이 브라우저에서 살펴본 교환'}) : '',
      ...trace.trades.map(row => el('button', {type: 'button', class: 'recent-row', 'aria-current': String(trace.trade && row.trade_id === trace.trade.trade_id),
        onclick: () => load(row.trade_id)},
        el('strong', {text: row.partner}), el('span', {text: `${row.give.join(', ')} ⇄ ${row.receive.join(', ')}`}),
        el('span', {class: 'dim', text: `${TOPIC[row.topic] || row.topic} · ${RESULT[row.status] || '신청 전'} · ${time(row.at)}`}))));
    $('#empty').hidden = trace.available;
    $('#detail').hidden = !trace.available;
    if (!trace.available) return;
    const t = trace.trade;
    S.personas = Object.fromEntries(t.perspectives.personas.map(p => [p.persona_id, p]));
    renderFlow(t, trace); renderVoice(t); renderProfile(t, trace); renderWishlist(t); renderMyrule(t);
    renderChecks(t); renderModel(t, trace); renderBayes(t, trace); renderContract(t); renderResults(t);
  }

  async function load(tradeId) {
    S.selected = tradeId || null;
    try {
      render(await api('/api/tech/trace' + (tradeId ? '?trade_id=' + encodeURIComponent(tradeId) : '')));
    } catch (error) {
      $('#recent').replaceChildren(note(error.message));
    }
  }

  async function runScenario(scenario, button) {
    button.disabled = true;
    try {
      await api('/api/game/advice', {partner_id: scenario.partner_id, give: scenario.give, receive: scenario.receive});
      await load();
      $('#sec-flow').scrollIntoView({behavior: 'smooth', block: 'start'});
    } catch (error) {
      $('#recent').replaceChildren(note(error.message));
    } finally {
      button.disabled = false;
    }
  }

  async function runPlayground() {
    const out = $('#rule-out');
    try {
      const parsed = await api('/api/tech/myrule', {text: $('#rule-text').value});
      put(out, ...ruleTables(parsed),
        Object.keys(parsed.extensions).length ? json('확장 규칙 JSON', parsed.extensions) : null,
        json('계약에 실리는 rules', parsed.rules));
    } catch (error) {
      out.replaceChildren(note(error.message));
    }
  }

  function tooltips() {
    const tip = $('#tip');
    const show = event => {
      const target = event.target.closest && event.target.closest('[data-tip]');
      if (!target) return;
      tip.textContent = target.dataset.tip;
      tip.hidden = false;
      const box = target.getBoundingClientRect();
      const left = Math.min(window.innerWidth - tip.offsetWidth - 8, Math.max(8, box.left + box.width / 2 - tip.offsetWidth / 2));
      tip.style.left = `${left + window.scrollX}px`;
      tip.style.top = `${box.top + window.scrollY - tip.offsetHeight - 8}px`;
    };
    const hide = event => { if (event.target.closest && event.target.closest('[data-tip]')) tip.hidden = true; };
    document.addEventListener('mouseover', show);
    document.addEventListener('focusin', show);
    document.addEventListener('mouseout', hide);
    document.addEventListener('focusout', hide);
  }

  async function start() {
    tooltips();
    $('#examples').replaceChildren(...EXAMPLES.map(text => el('button', {type: 'button', class: 'example', text,
      onclick: () => { $('#rule-text').value = text; runPlayground(); }})));
    $('#rule-run').addEventListener('click', runPlayground);
    if ('BroadcastChannel' in window) {
      new BroadcastChannel('livly-trade').addEventListener('message', () => load(null));   // the general mode tab changed something
    }
    document.addEventListener('visibilitychange', () => { if (!document.hidden) load(S.selected); });
    try {
      const data = await api('/api/tech/profiles');
      $('#scenarios').replaceChildren(...data.scenarios.map(s => el('button', {type: 'button', class: 'scenario', 'data-scenario': s.id,
        onclick: event => runScenario(s, event.currentTarget)},
        el('strong', {text: s.title}),
        el('span', {text: `${s.partner} · ${s.give_names.join(', ')} ⇄ ${s.receive_names.join(', ')}`}))));
    } catch (error) {
      $('#scenarios').replaceChildren(note(error.message));
    }
    await load(null);
  }

  start();
})();
