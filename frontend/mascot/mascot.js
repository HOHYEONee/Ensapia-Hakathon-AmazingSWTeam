/* Standalone interaction component; no framework, API or network dependency. */
(function (global) {
  'use strict';
  const baseURL = new URL('./assets/', document.currentScript.src);
  const frames = (...pairs) => pairs;
  const walk = direction => [1, 2, 3, 4].map(i => ['walk-'+direction+'-'+i, 115]);
  const clips = Object.freeze({
    idle: frames(['neutral', 2360], ['blink', 170], ['neutral', 1550], ['smile', 310]),
    greet: frames(['neutral', 100], ['hello', 180], ['excited', 280], ['smile', 210]),
    jump: frames(['surprised', 145], ['excited', 280], ['smile', 295]),
    surprise: frames(['surprised', 430], ['neutral', 180]),
    waiting: frames(['thinking', 1280], ['neutral', 550], ['blink', 140]),
    thinking: frames(['thinking', 1250], ['blink', 170], ['thinking', 840]),
    working: frames(['thinking', 850], ['neutral', 240], ['hello', 250], ['neutral', 280]),
    success: frames(['sparkle', 520], ['excited', 280], ['smile', 390]),
    error: frames(['sad', 1500], ['blink', 170], ['sad', 1000]),
    sleep: frames(['sleep', 1730], ['blink', 240]),
    'walk-left': walk('left'), 'walk-right': walk('right'), 'walk-front': walk('front'), 'walk-back': walk('back')
  });
  const labels = {
    idle:'대기', greet:'인사', jump:'점프', surprise:'놀람', waiting:'입력 대기', thinking:'생각 중',
    working:'처리 중', success:'완료', error:'오류', sleep:'잠들기', look:'시선 추적',
    'walk-left':'왼쪽으로 이동', 'walk-right':'오른쪽으로 이동', 'walk-front':'앞으로 이동', 'walk-back':'뒤로 이동'
  };
  const still = {
    idle:'neutral', greet:'excited', jump:'surprised', surprise:'surprised', waiting:'thinking', thinking:'thinking',
    working:'thinking', success:'sparkle', error:'sad', sleep:'sleep',
    'walk-left':'pose-left', 'walk-right':'pose-right', 'walk-front':'pose-front', 'walk-back':'pose-back'
  };
  const views = ['pose-back','pose-backthreequarter','pose-right','front-quarter','pose-front','~front-quarter','pose-left','~pose-backthreequarter'];
  const directions = ['back','back-right','right','front-right','front','front-left','left','back-left'];
  const transient = new Set(['greet','jump','success','surprise']);
  const normalize = state => ({failed:'error', review:'success', running:'working', waving:'greet', jumping:'jump'}[state] || state);
  const clamp = (n, a, b) => Math.min(b, Math.max(a, n));
  const assetURL = (frame, root) => new URL('frames/' + frame + '.png', root).href;

  function create(stage, options = {}) {
    if (!(stage instanceof HTMLElement)) throw new TypeError('A mascot stage element is required');
    const assetRoot = options.assets ? new URL(String(options.assets).replace(/\/?$/, '/'), document.baseURI) : baseURL;
    const pet = document.createElement('button');
    pet.type = 'button'; pet.className = 'mascot-hit';
    pet.setAttribute('aria-label','캐릭터 반응 보기. 방향키로 방향을 바꿀 수 있습니다.');
    const visual = document.createElement('span'); visual.className = 'mascot-visual'; visual.setAttribute('aria-hidden','true');
    const img = document.createElement('img'); img.alt = ''; img.draggable = false;
    img.decoding = 'async';
    const shadow = document.createElement('span'); shadow.className = 'mascot-shadow'; shadow.setAttribute('aria-hidden','true');
    visual.append(img); pet.append(shadow,visual); stage.append(pet); stage.classList.add('mascot-stage');
    const controller = new AbortController();
    const listen = (el,type,fn,opts) => el.addEventListener(type,fn,{...opts,signal:controller.signal});
    const reduced = global.matchMedia('(prefers-reduced-motion: reduce)');
    let base = 'idle', forced = null, forcedEnd = 0, active = '', start = performance.now(), pixels = '';
    let x = 0, y = 0, tx = 0, ty = 0, sector = 4, followUntil = 0, movingUntil = 0, moveState = '';
    let oldPosition = '';
    let clock, dead = false, captured = null, press = null, suppressClick = false;
    let follow = options.follow !== false;
    function show(frame) {
      if (pixels === frame) return;
      pixels = frame;
      img.src = assetURL(frame.replace(/^~/,''), assetRoot);
      img.classList.toggle('mascot-mirrored',frame.startsWith('~'));
      stage.dataset.frame = frame;
    }
    function draw(now) {
      const isReduced = reduced.matches;
      if (forced && now >= forcedEnd) forced = null;
      const followActive = now < followUntil;
      if (!followActive) { tx = 0; ty = 0; }
      x = isReduced ? 0 : x + (tx-x)*.24;
      y = isReduced ? 0 : y + (ty-y)*.24;
      if (Math.abs(x)<.2 && !tx) x=0;
      if (Math.abs(y)<.2 && !ty) y=0;
      const newPosition=x.toFixed(2)+','+y.toFixed(2);
      if (newPosition!==oldPosition) {
        oldPosition=newPosition; pet.style.setProperty('--mx',x.toFixed(2)+'px'); pet.style.setProperty('--my',y.toFixed(2)+'px');
      }
      const mode = forced || (base === 'idle' && followActive
        ? (!isReduced && now < movingUntil ? moveState : 'look') : base);
      if (mode !== active) {
        active = mode; start = now; stage.dataset.animation = mode;
        stage.dispatchEvent(new CustomEvent('mascot:animation',{detail:{mode,label:labels[mode]}}));
      }
      if (mode === 'look') return show(views[sector]);
      if (isReduced) return show(still[mode]);
      const clip = clips[mode];
      const runFor = clip.reduce((ms, [,t])=>ms+t,0);
      let t = transient.has(mode) ? Math.min(now-start,runFor-1) : (now-start)%runFor;
      for (const [f,ms] of clip) { if (t < ms) return show(f); t -= ms; }
    }
    function loop(now) {
      clock = undefined;
      if (dead || document.hidden) return;
      draw(now); clock = requestAnimationFrame(loop);
    }
    function resume() { if (clock === undefined && !dead && !document.hidden) clock = requestAnimationFrame(loop); }
    function clearFollow() { followUntil = movingUntil = 0; tx = ty = 0; }
    function lookAt(dx,dy,settings = {}) {
      if (!Number.isFinite(dx) || !Number.isFinite(dy)) return;
      const now = performance.now();
      if (Math.hypot(dx,dy) > 6) {
        sector = Math.round((Math.atan2(dx,-dy)*180/Math.PI+360)/45)%8;
        stage.dataset.direction = directions[sector];
        if (settings.move !== false) {
          const r=stage.getBoundingClientRect(), w=pet.offsetWidth, h=pet.offsetHeight;
          const maxX=Math.max(0,(r.width-w)/2-8), maxY=Math.max(0,(r.height-h)/2-12);
          const strength=settings.dragging ? 1 : .29;
          const nx=clamp(dx*strength,-maxX,maxX), ny=clamp(dy*strength,-maxY,maxY);
          const mx=nx-x, my=ny-y;
          if (Math.hypot(mx,my)>8) {
            moveState='walk-'+(Math.abs(mx)>Math.abs(my) ? mx>0?'right':'left' : my>0?'front':'back');
            movingUntil=now+220;
          }
          tx=nx; ty=ny;
        }
      }
      followUntil=now+(settings.hold ?? 1500);
      resume();
    }
    function setState(state) {
      state=normalize(state);
      if (!Object.prototype.hasOwnProperty.call(clips,state)) throw new RangeError('Unknown mascot state: '+state);
      base=state; forced=null; active=''; clearFollow(); stage.dataset.state=state;
      draw(performance.now()); resume();
    }
    function play(state, duration) {
      state=normalize(state);
      if (!Object.prototype.hasOwnProperty.call(clips,state)) throw new RangeError('Unknown mascot state: '+state);
      if (active===state) { delete stage.dataset.animation; void pet.offsetWidth; }
      forced=state; active='';
      forcedEnd=performance.now()+(duration ?? clips[state].reduce((s,[,ms])=>s+ms,0));
      draw(performance.now()); resume();
    }
    function localLook(e,dragging) {
      const r=stage.getBoundingClientRect();
      lookAt(e.clientX-r.left-r.width/2,e.clientY-r.top-r.height/2,{dragging});
    }
    listen(stage,'pointermove',e=>{
      if (!follow && e.pointerId!==captured) return;
      if (e.pointerType==='touch' && e.pointerId!==captured) return;
      const dragging=e.pointerId===captured && press && Math.hypot(e.clientX-press[0],e.clientY-press[1])>9;
      if (dragging) suppressClick=true;
      if (e.pointerType!=='touch' || dragging) localLook(e,dragging);
    },{passive:true});
    listen(stage,'pointerleave',()=>{if(captured===null) clearFollow();});
    listen(pet,'pointerdown',e=>{
      if (e.button!==0) return;
      suppressClick=false; press=[e.clientX,e.clientY]; captured=e.pointerId;
      pet.setPointerCapture?.(e.pointerId);
    });
    const release = () => {captured=null; press=null;};
    listen(pet,'pointerup',release); listen(pet,'pointercancel',release); listen(pet,'lostpointercapture',release);
    listen(pet,'click',e=>{
      if(suppressClick && e.detail!==0){suppressClick=false;return;}
      if (forced==='jump') play('greet');
      else if (e.detail===0) play('greet');
      else play('jump');
    });
    listen(pet,'keydown',e=>{
      const keys={ArrowUp:[0,-70],ArrowRight:[70,0],ArrowDown:[0,70],ArrowLeft:[-70,0]};
      if (!keys[e.key]) return; e.preventDefault(); base='idle'; forced=null; stage.dataset.state=base;
      lookAt(...keys[e.key],{move:false,hold:1800});
    });
    listen(document,'visibilitychange',()=>{
      if (document.hidden) { cancelAnimationFrame(clock); clock=undefined; }
      else resume();
    });
    listen(reduced,'change',()=>{draw(performance.now());resume();});
    setState(options.state ?? 'idle');
    const preload = new Set([...Object.values(clips).flatMap(clip=>clip.map(([f])=>f)),...views.map(v=>v.replace(/^~/,'')),...Object.values(still)]);
    const loaded=Promise.allSettled([...preload].map(f=>{const asset=new Image();asset.src=assetURL(f,assetRoot);return asset.decode();}));
    return Object.freeze({setState,play,lookAt,loaded,setFollow(value){follow=Boolean(value);if(!follow)clearFollow();},reset(){sector=4;stage.dataset.direction='front';setState('idle');},destroy(){
      if(dead)return;dead=true;controller.abort();cancelAnimationFrame(clock);pet.remove();
      stage.classList.remove('mascot-stage');
      for(const k of ['state','animation','frame','direction']) delete stage.dataset[k];
    }});
  }
  global.Mascot = Object.freeze({create,states:Object.freeze(Object.keys(clips))});
})(window);
