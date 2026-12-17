(() => {
  const $ = (selector) => document.querySelector(selector);
  const state = { instances: [], running: new Set(), api: null, refreshBusy: false };
  const castSlots = [['archer1','Archer 1'],['archer2','Archer 2'],...Array.from({length:9},(_,i)=>[`skill${i+1}`,`Skill ${i+1}`])];
  const escapeHTML = (value) => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));

  function makeCastGrid() {
    $('#cast-grid').innerHTML = castSlots.map(([id,label]) => `<label class="cast-slot"><input type="checkbox" data-cast="${id}"><span>${label}</span><input type="text" data-limit="${id}" value="∞" aria-label="Số lần ${label}" disabled></label>`).join('');
    $('#cast-grid').addEventListener('change', (event) => {
      if (event.target.matches('[data-cast]')) {
        const limit = document.querySelector(`[data-limit="${event.target.dataset.cast}"]`);
        limit.disabled = !event.target.checked;
      }
    });
    $('#custom-cast').addEventListener('change', () => {
      document.querySelectorAll('[data-cast],[data-limit]').forEach((el) => {
        el.disabled = !$('#custom-cast').checked || (el.matches('[data-limit]') && !document.querySelector(`[data-cast="${el.dataset.limit}"]`).checked);
      });
    });
  }

  function readConfig() {
    const cast = {};
    for (const [id] of castSlots) {
      const enabled = document.querySelector(`[data-cast="${id}"]`).checked;
      cast[id] = {enabled, count: document.querySelector(`[data-limit="${id}"]`).value.trim() || '∞'};
    }
    return {
      mode: $('#mode').value, seconds: $('#seconds').value, tap: $('#tap').checked,
      captcha: $('#captcha').checked, ads: $('#ads').checked, humanize: $('#humanize').checked,
      upgrade: $('#upgrade').value, upgrade_gems: $('#gems').value, hero_slot: $('#hero-slot').value,
      cast_mode: $('#custom-cast').checked ? 'custom' : 'auto', cast
    };
  }

  function toast(message) {
    const node = $('#toast'); node.textContent = message; node.classList.add('show');
    clearTimeout(toast.timer); toast.timer = setTimeout(() => node.classList.remove('show'), 2800);
  }
  function addLog(message, kind='') {
    const box = $('#log-output');
    const placeholder = box.querySelector('.log-placeholder'); if (placeholder) placeholder.remove();
    const line = document.createElement('div'); line.className = `log-line ${kind}`; line.textContent = message;
    box.appendChild(line); while (box.children.length > 700) box.firstElementChild.remove(); box.scrollTop = box.scrollHeight;
  }

  function renderInstances() {
    $('#instance-count').textContent = state.instances.length;
    const select = $('#target-instance'), previous = select.value;
    select.innerHTML = '<option value="">Chọn instance...</option>' + state.instances.map(i => `<option value="${escapeHTML(i.key)}">${escapeHTML(i.label)}</option>`).join('');
    if (state.instances.some(i => i.key === previous)) select.value = previous;
    const list = $('#instance-list');
    if (!state.instances.length) {
      list.innerHTML = `<div class="empty-state"><span class="empty-icon">✦</span><h3>Chưa tìm thấy instance</h3><p>Kiểm tra BlueStacks đã cài đặt và bật ADB, sau đó làm mới.</p></div>`;
      return;
    }
    list.innerHTML = state.instances.map(inst => {
      const active = state.running.has(inst.key);
      const status = active ? 'running' : (inst.running ? 'online' : '');
      const label = active ? 'AutoGC đang chạy' : (inst.running ? 'Đang mở' : 'Đã tắt');
      return `<article class="instance-card" data-instance="${escapeHTML(inst.key)}">
        <div class="instance-head"><div><h3 class="instance-name">${escapeHTML(inst.label)}</h3><div class="instance-meta">${inst.port ? `ADB · 127.0.0.1:${escapeHTML(inst.port)}` : 'BlueStacks · ADB'}</div></div><span class="instance-state ${status}">${label}</span></div>
        <div class="instance-actions"><button class="button button-primary run-instance" data-key="${escapeHTML(inst.key)}" ${active ? 'disabled' : ''}>▶ Chạy</button><button class="button button-glass stop-instance" data-key="${escapeHTML(inst.key)}" ${active ? '' : 'disabled'}>■ Dừng</button><button class="button button-glass open-instance" data-key="${escapeHTML(inst.key)}" title="Mở BlueStacks">↗</button></div>
      </article>`;
    }).join('');
  }

  async function refreshInstances() {
    if (!state.api || state.refreshBusy) return;
    state.refreshBusy = true; $('#connection').innerHTML = '<i></i> Đang quét';
    try {
      const result = await state.api.scan_instances();
      if (!result.ok) throw new Error(result.error || 'Không quét được instance');
      state.instances = result.instances || [];
      if (result.player_path) $('#player-path').textContent = result.player_path;
      renderInstances(); $('#connection').innerHTML = `<i></i> ${state.instances.length} instance`; $('#connection').classList.remove('busy');
    } catch (error) { $('#connection').innerHTML = '<i></i> Lỗi kết nối'; $('#connection').classList.add('busy'); toast(error.message); }
    finally { state.refreshBusy = false; }
  }

  async function runInstance(key) {
    if (!key) { toast('Chọn một instance trước.'); return; }
    const config = readConfig();
    if (config.tap && !window.confirm(`AutoGC sẽ điều khiển game bằng thao tác chạm thật trên ${key}. Tiếp tục?`)) return;
    if (config.seconds !== '' && (!Number.isFinite(Number(config.seconds)) || Number(config.seconds) < 0)) { toast('Thời gian phải là số từ 0 trở lên.'); return; }
    if (!Number.isInteger(Number(config.upgrade_gems)) || Number(config.upgrade_gems) < 1) { toast('Ngưỡng kim cương phải từ 1 trở lên.'); return; }
    try {
      const result = await state.api.start_instance(key, config);
      if (!result.ok) throw new Error(result.error || 'Không khởi chạy được AutoGC');
      state.running.add(key); renderInstances(); toast(`AutoGC đã chạy trên ${key}`);
    } catch (error) { toast(error.message); addLog(`[${key}] LỖI: ${error.message}`, 'error'); }
  }

  async function stopInstance(key) {
    try { const result = await state.api.stop_instance(key); if (!result.ok) throw new Error(result.error); toast(`Đã gửi yêu cầu dừng ${key}`); }
    catch (error) { toast(error.message); }
  }

  async function poll() {
    if (!state.api) return;
    try {
      const result = await state.api.poll_events();
      state.running = new Set(result.running || []);
      (result.events || []).forEach(event => {
        if (event.type === 'log') addLog(event.message, /LỖI|ERROR/i.test(event.message) ? 'error' : (/khởi chạy|nhận diện|kết thúc/i.test(event.message) ? 'system' : ''));
      });
      renderInstances();
      const active = state.running.size;
      $('#log-state').innerHTML = `<i></i> ${active ? `${active} ĐANG CHẠY` : 'LIVE'}`;
      $('#connection').innerHTML = `<i></i> ${active ? `${active} phiên hoạt động` : 'Sẵn sàng'}`;
      $('#connection').classList.toggle('busy', active > 0);
    } catch (_) { /* window may be closing */ }
  }

  async function boot() {
    makeCastGrid();
    for (let i=1;i<=12;i++) $('#hero-slot').insertAdjacentHTML('beforeend', `<option value="${i}" ${i===3?'selected':''}>${i}</option>`);
    if (!window.pywebview || !window.pywebview.api) { toast('Không tìm thấy pywebview API.'); return; }
    state.api = window.pywebview.api;
    $('#refresh').addEventListener('click', refreshInstances);
    $('#open-player').addEventListener('click', async () => { const result = await state.api.choose_player(); if(result.ok) $('#player-path').textContent = result.path; else if(result.error) toast(result.error); });
    $('#open-bs').addEventListener('click', async () => { const key=$('#target-instance').value; if(!key) return toast('Chọn instance muốn mở.'); const r=await state.api.open_bluestacks(key); if(!r.ok) toast(r.error); });
    $('#run-selected').addEventListener('click', () => runInstance($('#target-instance').value));
    $('#stop-all').addEventListener('click', async () => { const r=await state.api.stop_all(); toast(`Đã gửi yêu cầu dừng ${r.stopped} phiên.`); });
    $('#instance-list').addEventListener('click', event => {
      const run=event.target.closest('.run-instance'), stop=event.target.closest('.stop-instance'), open=event.target.closest('.open-instance');
      if(run) runInstance(run.dataset.key);
      if(stop) stopInstance(stop.dataset.key);
      if(open) state.api.open_bluestacks(open.dataset.key).then(r=>{if(!r.ok)toast(r.error)});
    });
    $('#clear-log').addEventListener('click', () => { $('#log-output').innerHTML='<div class="log-placeholder">Log đã được xóa.</div>'; });
    await refreshInstances(); await poll(); setInterval(poll, 850);
  }
  window.addEventListener('pywebviewready', boot);
  if (window.pywebview && window.pywebview.api) boot();
})();
