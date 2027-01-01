(() => {
  const $ = (selector) => document.querySelector(selector);
  const state = { instances: [], running: new Set(), api: null, refreshBusy: false, configs: new Map(), savedDefaults: null, lastKey: '', currentConfigKey: '', saveTimer: null };
  const castSlots = [['archer1','Archer 1'],['archer2','Archer 2'],...[1,2,3].map(i=>[`hero${i}`,`Hero ô ${i}`]),...Array.from({length:9},(_,i)=>[`skill${i+1}`,`Skill ${i+1}`])];
  const defaultConfig = () => ({mode:'wave',dragon:'legendary',dungeon:'beginner',salvage_every:'10',salvage_count:'10',salvage_purple:false,seconds:'0',tap:false,captcha:true,ads:true,humanize:true,upgrade:'Không nâng cấp',upgrade_gems:'50',hero_slot:'3',smith_hp_threshold:'50',skip_close_cast:'',cast_mode:'auto',cast:Object.fromEntries(castSlots.map(([id])=>[id,{enabled:false,count:'∞'}])),boss_cast_enabled:false,boss_cast:Object.fromEntries(castSlots.map(([id])=>[id,false])),boss_only_slot9:false});
  const escapeHTML = (value) => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  // Saved settings are merged over the built-in defaults, so a settings file
  // written by an older build still opens with sensible values.
  const mergeConfig = (base, override) => {
    if (!override) return base;
    const cast = {};
    for (const [id] of castSlots) cast[id] = { ...(base.cast || {})[id], ...((override.cast || {})[id] || {}) };
    return { ...base, ...override, cast, boss_cast: { ...base.boss_cast, ...(override.boss_cast || {}) } };
  };
  const configFor = (key) => mergeConfig(mergeConfig(defaultConfig(), state.savedDefaults), key ? state.configs.get(key) : null);
  const setSaveState = (text, kind='') => {
    const node = $('#save-state'); if (!node) return;
    node.textContent = text; node.classList.remove('saving','error');
    if (kind) node.classList.add(kind);
  };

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
    $('#boss-cast-grid').innerHTML = castSlots.map(([id,label]) => `<label class="cast-slot boss-slot"><input type="checkbox" data-boss="${id}" disabled><span>${label}</span></label>`).join('');
    $('#boss-cast-enabled').addEventListener('change', () => {
      document.querySelectorAll('[data-boss]').forEach(el => { el.disabled = !$('#boss-cast-enabled').checked; });
    });
  }

  const syncDragonPanel = () => { for (const mode of ['dragon', 'dungeon']) $(`#${mode}-panel`).hidden = $('#mode').value !== mode; };

  function readConfig() {
    const cast = {};
    const bossCast = {};
    for (const [id] of castSlots) {
      const enabled = document.querySelector(`[data-cast="${id}"]`).checked;
      cast[id] = {enabled, count: document.querySelector(`[data-limit="${id}"]`).value.trim() || '∞'};
      bossCast[id] = document.querySelector(`[data-boss="${id}"]`).checked;
    }
    return {
      mode: $('#mode').value, dragon: $('#dragon').value, dungeon: $('#dungeon').value, salvage_every: $('#salvage-every').value,
      salvage_count: $('#salvage-count').value, salvage_purple: $('#salvage-purple').checked, seconds: $('#seconds').value, tap: $('#tap').checked,
      captcha: $('#captcha').checked, ads: $('#ads').checked, humanize: $('#humanize').checked,
      upgrade: $('#upgrade').value, upgrade_gems: $('#gems').value, hero_slot: $('#hero-slot').value,
      smith_hp_threshold: $('#smith-hp-threshold').value,
      skip_close_cast: $('#skip-close-cast').value,
      cast_mode: $('#custom-cast').checked ? 'custom' : 'auto', cast,
      boss_cast_enabled: $('#boss-cast-enabled').checked,
      boss_only_slot9: $('#boss-only-slot9').checked,
      boss_cast: bossCast
    };
  }

  function saveCurrentConfig() {
    if (state.currentConfigKey) state.configs.set(state.currentConfigKey, readConfig());
  }

  // Settings are written to disk (debounced) so the next launch opens with the
  // same values, and the last configuration becomes the default for new instances.
  function schedulePersist(delay = 500) {
    if (!state.api) return;
    clearTimeout(state.saveTimer);
    state.saveTimer = setTimeout(() => persistSettings(), delay);
  }

  async function persistSettings(defaultsOverride) {
    if (!state.api) return;
    saveCurrentConfig();
    const defaults = defaultsOverride || (state.currentConfigKey ? readConfig() : (state.savedDefaults || readConfig()));
    const payload = { defaults, instances: Object.fromEntries(state.configs), last_key: state.currentConfigKey };
    setSaveState('Đang lưu thiết lập...', 'saving');
    try {
      const result = await state.api.save_settings(payload);
      if (!result || !result.ok) throw new Error((result && result.error) || 'Không lưu được thiết lập');
      state.savedDefaults = defaults;
      setSaveState(`Đã lưu thiết lập · ${new Date().toLocaleTimeString('vi-VN')} · dùng làm mặc định lần sau`);
    } catch (error) {
      setSaveState(`Chưa lưu được thiết lập: ${error.message}`, 'error');
    }
  }

  async function loadSavedSettings() {
    if (!state.api) return false;
    try {
      const saved = await state.api.load_settings();
      if (!saved || !saved.ok) return false;
      state.savedDefaults = saved.defaults && Object.keys(saved.defaults).length ? saved.defaults : null;
      state.configs = new Map(Object.entries(saved.instances || {}));
      state.lastKey = saved.last_key || '';
      return Boolean(state.savedDefaults || state.configs.size);
    } catch (_) { return false; }
  }

  function loadConfigFor(key, savePrevious=true) {
    if (savePrevious) saveCurrentConfig();
    state.currentConfigKey = key || '';
    const config = configFor(state.currentConfigKey);
    $('#mode').value = config.mode;
    $('#dragon').value = config.dragon;
    $('#dungeon').value = config.dungeon;
    $('#salvage-every').value = config.salvage_every;
    $('#salvage-count').value = config.salvage_count;
    $('#salvage-purple').checked = !!config.salvage_purple;
    syncDragonPanel();
    $('#seconds').value = config.seconds;
    $('#tap').checked = !!config.tap;
    $('#captcha').checked = !!config.captcha;
    $('#ads').checked = !!config.ads;
    $('#humanize').checked = !!config.humanize;
    $('#upgrade').value = config.upgrade;
    $('#gems').value = config.upgrade_gems;
    $('#hero-slot').value = config.hero_slot;
    $('#smith-hp-threshold').value = config.smith_hp_threshold ?? '50';
    $('#skip-close-cast').value = config.skip_close_cast ?? '';
    $('#custom-cast').checked = config.cast_mode === 'custom';
    $('#boss-cast-enabled').checked = !!config.boss_cast_enabled;
    $('#boss-only-slot9').checked = !!config.boss_only_slot9;
    for (const [id] of castSlots) {
      const slot = (config.cast || {})[id] || {enabled:false,count:'∞'};
      const checkbox = document.querySelector(`[data-cast="${id}"]`);
      const limit = document.querySelector(`[data-limit="${id}"]`);
      checkbox.checked = !!slot.enabled;
      checkbox.disabled = config.cast_mode !== 'custom';
      limit.value = slot.count || '∞';
      limit.disabled = config.cast_mode !== 'custom' || !slot.enabled;
      const bossCheckbox = document.querySelector(`[data-boss="${id}"]`);
      bossCheckbox.checked = !!((config.boss_cast || {})[id]);
      bossCheckbox.disabled = !config.boss_cast_enabled;
    }
    if (state.currentConfigKey) state.configs.set(state.currentConfigKey, config);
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
    const configSelect = $('#config-instance'), configPrevious = configSelect.value;
    configSelect.innerHTML = '<option value="">Chọn instance...</option>' + state.instances.map(i => `<option value="${escapeHTML(i.key)}">${escapeHTML(i.label)}</option>`).join('');
    if (state.instances.some(i => i.key === configPrevious)) configSelect.value = configPrevious;
    else if (state.instances.some(i => i.key === state.currentConfigKey)) configSelect.value = state.currentConfigKey;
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
        <div class="instance-actions"><button class="button button-primary run-instance" data-key="${escapeHTML(inst.key)}" ${active ? 'disabled' : ''}>▶ Chạy</button><button class="button button-glass stop-instance" data-key="${escapeHTML(inst.key)}" ${active ? '' : 'disabled'}>■ Dừng</button><button class="button button-glass configure-instance" data-key="${escapeHTML(inst.key)}" title="Chỉnh cấu hình riêng">⚙</button><button class="button button-glass open-instance" data-key="${escapeHTML(inst.key)}" title="Mở BlueStacks">↗</button></div>
      </article>`;
    }).join('');
  }

  async function refreshInstances() {
    if (!state.api || state.refreshBusy) return;
    state.refreshBusy = true; $('#connection').innerHTML = '<i></i> Đang quét';
    try {
      const result = await state.api.scan_instances();
      if (!result.ok) throw new Error(result.error || 'Không quét được instance');
      saveCurrentConfig();
      state.instances = result.instances || [];
      state.instances.forEach(instance => { if (!state.configs.has(instance.key)) state.configs.set(instance.key, configFor(instance.key)); });
      if (!state.instances.some(instance => instance.key === state.currentConfigKey)) {
        state.currentConfigKey = state.instances.some(instance => instance.key === state.lastKey)
          ? state.lastKey : (state.instances[0]?.key || '');
      }
      if (result.player_path) $('#player-path').textContent = result.player_path;
      renderInstances();
      $('#config-instance').value = state.currentConfigKey;
      loadConfigFor(state.currentConfigKey, false);
      $('#connection').innerHTML = `<i></i> ${state.instances.length} instance`; $('#connection').classList.remove('busy');
    } catch (error) { $('#connection').innerHTML = '<i></i> Lỗi kết nối'; $('#connection').classList.add('busy'); toast(error.message); }
    finally { state.refreshBusy = false; }
  }

  async function runInstance(key) {
    if (!key) { toast('Chọn một instance trước.'); return; }
    saveCurrentConfig();
    const config = configFor(key);
    if (config.tap && !window.confirm(`AutoGC sẽ điều khiển game bằng thao tác chạm thật trên ${key}. Tiếp tục?`)) return;
    if (config.seconds !== '' && (!Number.isFinite(Number(config.seconds)) || Number(config.seconds) < 0)) { toast('Thời gian phải là số từ 0 trở lên.'); return; }
    if (!Number.isInteger(Number(config.upgrade_gems)) || Number(config.upgrade_gems) < 1) { toast('Ngưỡng kim cương phải từ 1 trở lên.'); return; }
    try {
      const result = await state.api.start_instance(key, config);
      if (!result.ok) throw new Error(result.error || 'Không khởi chạy được AutoGC');
      state.running.add(key); renderInstances(); toast(`AutoGC đã chạy trên ${key}`);
      await persistSettings(config);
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
    const restored = await loadSavedSettings();
    if (restored) { setSaveState('Đã khôi phục thiết lập đã lưu · áp dụng làm mặc định'); toast('Đã khôi phục thiết lập đã lưu.'); }
    // Every change is written back to disk shortly after, so nothing is lost
    // when the window closes without pressing a Save button.
    document.addEventListener('change', () => schedulePersist());
    document.addEventListener('input', () => schedulePersist(800));
    window.addEventListener('beforeunload', () => { clearTimeout(state.saveTimer); persistSettings(); });
    $('#mode').addEventListener('change', syncDragonPanel);
    $('#refresh').addEventListener('click', refreshInstances);
    $('#config-instance').addEventListener('change', event => loadConfigFor(event.target.value));
    $('#open-player').addEventListener('click', async () => { const result = await state.api.choose_player(); if(result.ok) $('#player-path').textContent = result.path; else if(result.error) toast(result.error); });
    $('#open-bs').addEventListener('click', async () => { const key=$('#target-instance').value; if(!key) return toast('Chọn instance muốn mở.'); const r=await state.api.open_bluestacks(key); if(!r.ok) toast(r.error); });
    $('#run-selected').addEventListener('click', () => runInstance($('#target-instance').value));
    $('#stop-all').addEventListener('click', async () => { const r=await state.api.stop_all(); toast(`Đã gửi yêu cầu dừng ${r.stopped} phiên.`); });
    $('#instance-list').addEventListener('click', event => {
      const run=event.target.closest('.run-instance'), stop=event.target.closest('.stop-instance'), open=event.target.closest('.open-instance'), configure=event.target.closest('.configure-instance');
      if(run) runInstance(run.dataset.key);
      if(configure) { $('#config-instance').value=configure.dataset.key; loadConfigFor(configure.dataset.key); toast(`Đang chỉnh cấu hình riêng cho ${configure.dataset.key}`); }
      if(stop) stopInstance(stop.dataset.key);
      if(open) state.api.open_bluestacks(open.dataset.key).then(r=>{if(!r.ok)toast(r.error)});
    });
    $('#clear-log').addEventListener('click', () => { $('#log-output').innerHTML='<div class="log-placeholder">Log đã được xóa.</div>'; });
    await refreshInstances(); await poll(); setInterval(poll, 850);
  }
  window.addEventListener('pywebviewready', boot);
  if (window.pywebview && window.pywebview.api) boot();
})();
