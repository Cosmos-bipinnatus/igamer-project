/* Week 10–11: opt-in, tab-scoped event tracking; never store form values. */
(() => {
  const KEY = 'igamer-tracker-v2';
  const fresh = () => ({enabled:false, session_id:'', seq:0, phase:'peer_test', events:[], pending:[]});
  let state = fresh();
  try { const saved = JSON.parse(sessionStorage.getItem(KEY)); if (saved && Array.isArray(saved.events) && Array.isArray(saved.pending)) state = saved; } catch (_) {}
  let visibleStart = null, sending = false, searchTimer, authInvalidTimer;
  const page = () => window.IGAMER_PAGE || 'home';
  const uuid = () => globalThis.crypto?.randomUUID?.() || `${Date.now()}-${Math.random().toString(36).slice(2)}-${Math.random().toString(36).slice(2)}`;
  const csrf = () => decodeURIComponent((document.cookie.match(/(?:^|; )csrftoken=([^;]*)/) || [])[1] || '');
  function save() { try { sessionStorage.setItem(KEY, JSON.stringify(state)); } catch (_) { status('本機儲存空間不足，請匯出紀錄。'); } }
  function status(message) {
    const el = document.getElementById('trackStatus');
    if (el) el.textContent = message || `${state.enabled?'記錄中':'已停止'}｜本機 ${state.events.length} 筆｜待確認 ${state.pending.length} 筆`;
    const start = document.getElementById('trackStart'), stop = document.getElementById('trackStop'), phase = document.getElementById('trackPhase');
    if (start) start.disabled = state.enabled;
    if (stop) stop.disabled = !state.enabled;
    if (phase) { phase.disabled = state.enabled; phase.value=state.phase; }
  }
  async function sendEvent(event) {
    const response = await fetch('/api/events/', {method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-CSRFToken':csrf()},body:JSON.stringify(event),keepalive:true});
    if (response.status === 400 || response.status === 409) {
      return {drop: true, status: response.status};
    }
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const result = await response.json();
    if (!result.success || result.event_id !== event.event_id) throw new Error('API 未確認事件');
    return {drop: false};
  }
  async function flush() {
    if (sending || !state.pending.length) return;
    sending=true;
    try {
      while (state.pending.length) {
        const event=state.pending[0];
        const res = await sendEvent(event);
        if (res && res.drop) {
          console.warn('[UITracker] 捨棄不可重試事件', res.status, event.event_id);
        }
        state.pending=state.pending.filter(e=>e.event_id!==event.event_id); save(); status();
      }
    } catch (_) {status('尚有未確認事件，連線恢復後會重試。');}
    finally {sending=false;}
  }
  function track(event_type,target_id='',data={}) {
    if (!state.enabled) return;
    // Only the allowed fields can enter local storage or the server.
    const allowed = ['game_id','keyword_length','result_count','visible_ms','reason','field','mode','rating','sort','category'];
    const safe = Object.fromEntries(Object.entries(data).filter(([key])=>allowed.includes(key)));
    const event={event_id:uuid(),session_id:state.session_id,seq:++state.seq,event_type,page_id:page(),target_id,occurred_at:new Date().toISOString(),ui_version:'v2',test_phase:state.phase,data:safe};
    state.events.push(event); state.pending.push(event); save(); status(); console.debug('[UITracker]',event); flush(); return event;
  }
  function begin() { if (state.enabled && !document.hidden && visibleStart===null) visibleStart=performance.now(); }
  function settle(reason) {
    if (visibleStart===null) return;
    const ms=Math.round(performance.now()-visibleStart); visibleStart=null;
    if (ms>0) return track('page_duration','page',{visible_ms:ms,reason});
  }
  function pageView() { track('page_view','page',window.IGAMER_GAME_ID?{game_id:window.IGAMER_GAME_ID}:{}); }
  function start(phase='peer_test') {
    if (state.enabled) return;
    state.enabled=true;state.session_id=uuid();state.seq=0;state.phase=phase==='self_test'?'self_test':'peer_test';save();pageView();begin();status();
  }
  function stop() { if (!state.enabled) return; clearTimeout(searchTimer); settle('stop');state.enabled=false;save();status();flush(); }
  function reset() { if (state.enabled) stop(); state.events=[]; save(); status('已清除本機歷史；雲端紀錄及待傳送佇列保留。'); }
  function exportJSON() {
    settle('export');begin();const url=URL.createObjectURL(new Blob([JSON.stringify(state.events,null,2)],{type:'application/json'}));
    const link=document.createElement('a');link.href=url;link.download='igamer-events.json';link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
  }
  window.UITracker={start,stop,isEnabled:()=>state.enabled,getPhase:()=>state.enabled?state.phase:'',track,read:()=>JSON.parse(JSON.stringify(state.events)),reset,exportJSON};
  document.addEventListener('visibilitychange',()=>{if(document.hidden) settle('hidden'); else {begin();flush();}});
  window.addEventListener('pagehide',()=>{settle('pagehide');});
  window.addEventListener('pageshow',e=>{if(e.persisted && state.enabled){pageView();begin();flush();}});
  window.addEventListener('online',flush);
  setInterval(flush,10000);
  document.addEventListener('DOMContentLoaded',()=>{
    document.getElementById('trackStart').onclick=()=>start(document.getElementById('trackPhase').value);
    document.getElementById('trackStop').onclick=stop;
    document.getElementById('trackReset').onclick=()=>{if(confirm('清除本機歷史？雲端資料不會刪除。'))reset();};
    document.getElementById('trackExport').onclick=exportJSON;
    document.getElementById('trackRead').onclick=()=>{const out=document.getElementById('trackRecords');out.hidden=!out.hidden;out.textContent=JSON.stringify(state.events,null,2);};
    document.getElementById('searchInput').addEventListener('input',()=>{
      clearTimeout(searchTimer);
      if(state.enabled){
        searchTimer=setTimeout(()=>{
          const len = document.getElementById('searchInput').value.trim().length;
          if (len > 0) track('search','game_search',{keyword_length:len,result_count:filteredGames.length});
        },500);
      }
    });
    document.getElementById('sortSelect').addEventListener('change',e=>track('filter_change','game_sort',{sort:e.target.value,result_count:filteredGames.length}));
    document.getElementById('authForm').addEventListener('invalid',()=>{
      clearTimeout(authInvalidTimer);
      authInvalidTimer=setTimeout(()=>track('form_invalid','auth_form',{field:'auth'}),50);
    },true);
    if(state.enabled){pageView();begin();} status();flush();
  });
})();
