const state = {
  options: null,
  activeJobId: null,
  activeJob: null,
  pollTimer: null,
  publishMode: 'now',
};

const $ = (id) => document.getElementById(id);

function toast(msg, type = 'auto') {
  const el = $('toast');
  const m = String(msg || '');
  let kind = type;
  if (kind === 'auto') {
    const low = m.toLowerCase();
    if (/fail|error|invalid|missing|not found|denied|rejected|unable|could not|cannot|401|403|429|500/.test(low)) {
      kind = 'error';
    } else if (/warn|fallback|queue|cancel|please |select |first|no |preview|disconnect|signed out|verify|dismiss/.test(low)) {
      kind = 'warn';
    } else {
      kind = 'success';
    }
  }
  const icon = kind === 'error' ? '✕ ' : (kind === 'warn' ? '⚠ ' : '✓ ');
  el.textContent = icon + m;
  el.className = `toast toast-${kind}`;
  el.classList.remove('hidden');
  clearTimeout(window._toastTimer);
  window._toastTimer = setTimeout(() => el.classList.add('hidden'), kind === 'error' ? 4800 : 3400);
}

function confirmYouTubePost(channelId, actionText, videoTitle = '') {
  return new Promise((resolve) => {
    const ch = (state.channels || []).find((c) => c.id === channelId);
    const chName = ch?.name || channelId || 'Selected Channel';
    $('cp-channel-name').textContent = chName;
    $('cp-action-text').textContent = actionText;
    $('cp-video-title').textContent = videoTitle ? `Video: "${videoTitle}"` : '';
    $('btn-cp-confirm').textContent = `✓ Yes, post to ${chName}`;
    $('confirm-post-modal').classList.remove('hidden');

    const cleanup = (ok) => {
      $('confirm-post-modal').classList.add('hidden');
      $('btn-cp-confirm').onclick = null;
      $('btn-cp-cancel').onclick = null;
      resolve(ok);
    };
    $('btn-cp-confirm').onclick = () => cleanup(true);
    $('btn-cp-cancel').onclick = () => cleanup(false);
  });
}

async function api(url, opts = {}) {
  const res = await fetch(url, { credentials: 'same-origin', ...opts });
  if (res.status === 401 && !url.startsWith('/api/auth/')) {
    showAuthOverlay(false);
    throw new Error('Please sign in to continue.');
  }
  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    try {
      const data = await res.json();
      detail = data.detail || detail;
    } catch (_) {}
    throw new Error(detail);
  }
  return res.json();
}

function updateClipPlanLabel(duration) {
  const maxClip = state.options?.max_clip_seconds || 10;
  const count = Math.ceil(duration / maxClip);
  const base = Math.floor(duration / count);
  const rem = duration % count;
  const parts = Array.from({ length: count }, (_, i) => `${base + (i < rem ? 1 : 0)}s`);
  $('duration-display').textContent = `${duration}s`;
  $('clip-plan-label').textContent =
    count === 1
      ? `1 × ${parts[0]} Veo clip`
      : `Auto-splits into ${count} clips (${parts.join(' + ')}) ≤${maxClip}s each`;
}

function renderStatusPills(opts) {
  const g = $('pill-gemini');
  g.textContent = opts.gemini_configured ? 'Gemini Live' : 'Gemini Preview';
  g.className = `badge ${opts.gemini_configured ? 'badge-ok' : 'badge-warn'}`;

  const f = $('pill-ffmpeg');
  f.textContent = opts.ffmpeg_available ? 'FFmpeg Ready' : 'FFmpeg Missing (Fallback)';
  f.className = `badge ${opts.ffmpeg_available ? 'badge-ok' : 'badge-warn'}`;

  const activeId = $('pill-youtube-select')?.value || localStorage.getItem('veoshorts_active_channel') || '';
  updateHeaderYouTubePill(activeId);
}

function updateHeaderYouTubePill(channelId) {
  const sel = $('pill-youtube-select');
  if (!sel) return;
  const ch = (state.channels || []).find((c) => c.id === channelId);
  if (ch) {
    sel.className = `badge cursor-pointer outline-none ${
      ch.youtube_connected ? 'badge-ok' : (ch.youtube_secret_present ? 'badge-violet' : 'badge-warn')
    }`;
    sel.style.backgroundColor = '#0f172a';
  } else {
    sel.className = 'badge badge-warn cursor-pointer outline-none';
    sel.style.backgroundColor = '#0f172a';
  }
}

function populateChannelSelects(channels) {
  state.channels = channels || [];
  const savedActive = localStorage.getItem('veoshorts_active_channel') || '';
  const prevStudio = $('channel-select').value || savedActive;
  const chHtml = state.channels.length
    ? state.channels.map((c) => `<option value="${c.id}">${c.name}</option>`).join('')
    : `<option value="">No channels yet — add one in 📺 Channels</option>`;
  const pillHtml = state.channels.length
    ? state.channels
        .map((c) => {
          const prefix = c.youtube_connected ? 'YT: ' : (c.youtube_secret_present ? 'Sign In: ' : 'Unlinked: ');
          return `<option value="${c.id}">${prefix}${c.name}</option>`;
        })
        .join('')
    : `<option value="">YouTube: Add Channel</option>`;

  if ($('pill-youtube-select')) $('pill-youtube-select').innerHTML = pillHtml;
  ['channel-select', 'ul-channel-select', 'bp-channel-select'].forEach((id) => {
    if ($(id)) $(id).innerHTML = chHtml;
  });
  const activeId = (prevStudio && state.channels.some((c) => c.id === prevStudio))
    ? prevStudio
    : (state.channels[0]?.id || '');
  ['pill-youtube-select', 'channel-select', 'ul-channel-select', 'bp-channel-select'].forEach((id) => {
    if ($(id)) $(id).value = activeId;
  });
  if (activeId) localStorage.setItem('veoshorts_active_channel', activeId);
  updateHeaderYouTubePill(activeId);
  renderChannelsList();
}

async function loadOptions() {
  const opts = await api('/api/options');
  state.options = opts;
  populateChannelSelects(opts.channels);
  const aesHtml = opts.aesthetics
    .map((a) => `<option value="${a.id}">${a.name}</option>`)
    .join('');
  const trHtml = opts.transitions
    .map((t) => `<option value="${t.id}">${t.name}</option>`)
    .join('');
  $('aesthetic-select').innerHTML = aesHtml;
  $('up-aesthetic-select').innerHTML = aesHtml;
  $('transition-select').innerHTML = trHtml;
  $('up-transition-select').innerHTML = trHtml;
  $('hook-select').innerHTML = opts.hooks
    .map((h) => `<option value="${h.id}">${h.name}</option>`)
    .join('');

  renderStatusPills(opts);
  updateClipPlanLabel(parseInt($('duration-slider').value, 10));
}

function closeMobileSidebar() {
  $('mobile-sidebar')?.classList.remove('open');
  $('mobile-sidebar-backdrop')?.classList.add('hidden');
}

function openMobileSidebar() {
  $('mobile-sidebar')?.classList.add('open');
  $('mobile-sidebar-backdrop')?.classList.remove('hidden');
}

function switchTab(tab) {
  ['studio', 'unlisted', 'public', 'channels', 'schedule', 'library'].forEach((t) => {
    $(`tab-${t}`).classList.toggle('hidden', t !== tab);
  });
  document.querySelectorAll('nav .tab-btn, .sidebar-tab-btn').forEach((btn) => {
    btn.classList.toggle('active', btn.dataset.tab === tab);
  });
  closeMobileSidebar();
  if (tab === 'unlisted') loadUnlistedVideos();
  if (tab === 'public') loadPublicVideos();
  if (tab === 'channels') renderChannelsList();
  if (tab === 'schedule') loadSchedule();
  if (tab === 'library') loadLibrary();
}

function updatePipelineUI(job) {
  const order = ['storyboard', 'rendering', 'stitching', 'research_seo', 'thumbnail'];
  const currentIdx = job.stage === 'done' ? order.length : order.indexOf(job.stage);

  $('pipeline-pct').textContent = `${job.progress || 0}%`;
  $('pipeline-bar').style.width = `${job.progress || 0}%`;
  $('pipeline-msg').textContent = job.message || '';

  document.querySelectorAll('#pipeline-steps .step-row').forEach((row) => {
    const idx = order.indexOf(row.dataset.step);
    row.classList.remove('active', 'done');
    if (job.stage === 'done' || (currentIdx >= 0 && idx < currentIdx)) {
      row.classList.add('done');
    } else if (idx === currentIdx && job.status === 'running') {
      row.classList.add('active');
    }
  });
}

function renderJobWorkspace(job) {
  state.activeJob = job;
  state.activeJobId = job.id;
  if (job.id) localStorage.setItem('veoshorts_active_job', job.id);
  updatePipelineUI(job);

  if (job.status !== 'completed') return;

  $('result-empty').classList.add('hidden');
  $('result-workspace').classList.remove('hidden');

  $('result-subtitle').textContent = `${job.channel_name} • ${job.target_duration}s (${job.clip_count} clips stitched)${job.is_simulation ? ' • Preview Mode' : ''}`;
  const v = $('result-video');
  if (job.video_url) {
    v.src = job.video_url + '?t=' + Date.now();
    $('download-video-link').href = job.video_url;
  }
  if (job.thumbnail_url) {
    $('result-thumbnail').src = job.thumbnail_url + '?t=' + Date.now();
    $('download-thumb-link').href = job.thumbnail_url;
  }

  const pubBadge = $('result-publish-badge');
  const map = {
    draft: ['Draft', 'badge-violet'],
    needs_review: ['Needs Review', 'badge-warn'],
    scheduled: ['Scheduled (Local)', 'badge-warn'],
    scheduled_youtube: ['Scheduled (YouTube)', 'badge-ok'],
    publishing: ['Publishing...', 'badge-violet'],
    published: ['Published Live', 'badge-ok'],
    published_sim: ['Published (Preview)', 'badge-warn'],
    failed: ['Publish Failed', 'badge-err'],
  };
  const [label, cls] = map[job.publish_status] || ['Draft', 'badge-violet'];
  pubBadge.textContent = label;
  pubBadge.className = `badge ${cls}`;

  // Research & Visual Insight
  const r = job.research || {};
  $('result-viral-score').textContent = `Viral Score: ${r.viral_probability_score || 92}%`;
  const vis = r.visual_analysis?.summary ? `Visuals: ${r.visual_analysis.summary} — ` : '';
  $('research-summary').textContent = `${vis}${r.niche_analysis || ''} ${r.retention_psychology || ''}`.trim();

  // Music Recommendation
  const mus = r.music_recommendation;
  if (mus && (mus.genre || mus.youtube_audio_library_query)) {
    $('music-card').classList.remove('hidden');
    $('music-bpm-badge').textContent = `${mus.bpm || 120} BPM • ${mus.mix_volume_percent || 22}% vol`;
    const sfx = (mus.sfx_cues || []).length ? ` | SFX: ${mus.sfx_cues.join(', ')}` : '';
    $('music-summary').textContent = `${mus.genre || ''} — Mood: ${mus.mood || ''}${sfx}`;
    $('music-query').textContent = mus.youtube_audio_library_query
      ? `YouTube Audio Library search: "${mus.youtube_audio_library_query}"`
      : '';
    $('copy-music-query').onclick = () => {
      navigator.clipboard.writeText(mus.youtube_audio_library_query || '');
      toast('Copied YouTube Audio Library search query!');
    };
  } else {
    $('music-card').classList.add('hidden');
  }
  const times = r.recommended_posting_windows || ['12:00', '18:00', '21:00'];
  $('best-times-chips').innerHTML =
    `<span class="text-slate-400 mr-1">Best posting times:</span>` +
    times.map((t) => `<span class="chip" data-time="${t}">${t}</span>`).join('');
  document.querySelectorAll('#best-times-chips .chip').forEach((chip) => {
    chip.onclick = () => {
      setPublishMode('schedule');
      const d = new Date();
      const [hh, mm] = chip.dataset.time.split(':');
      d.setHours(parseInt(hh, 10), parseInt(mm, 10), 0, 0);
      if (d < new Date()) d.setDate(d.getDate() + 1);
      const localIso = new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
      $('pub-datetime').value = localIso;
      toast(`Schedule set to recommended window ${chip.dataset.time}`);
    };
  });

  // Storyboard timeline
  const sb = job.storyboard || { clips: [], style_bible: {} };
  $('style-bpm-pill').textContent = `${sb.style_bible?.audio_bpm || 120} BPM Locked`;
  $('style-bible-summary').textContent = sb.style_bible?.color_palette
    ? `Locked Style Bible: ${sb.style_bible.color_palette} • ${sb.style_bible.camera_lens || ''}`
    : '';
  $('storyboard-clips').innerHTML = (sb.clips || [])
    .map(
      (c) => `
      <div class="p-3 rounded-xl bg-white/5 border border-white/10 text-xs space-y-1">
        <div class="flex items-center justify-between">
          <span class="font-bold text-violet-300">Clip ${c.index} • ${c.role.replace('_', ' ')}</span>
          <span class="badge badge-violet">${c.duration_seconds}s</span>
        </div>
        <p class="text-slate-300">${c.beat_summary || ''}</p>
        <p class="text-[11px] text-slate-400">Transition → ${c.transition_after === 'none' ? 'Loop to Clip 1' : c.transition_after}</p>
      </div>`
    )
    .join('');

  // Metadata
  const m = job.metadata || {};
  $('meta-title').value = m.title || '';
  $('title-char-count').textContent = `${(m.title || '').length}/60`;
  $('meta-description').value = m.description || '';
  $('meta-hashtags').value = (m.hashtags || []).map((h) => h.toLowerCase()).join(' ');
  $('meta-tags').value = (m.tags || []).join(', ');
  $('meta-pinned').value = m.pinned_comment || '';
}

function pollJob(jobId) {
  clearInterval(state.pollTimer);
  state.pollTimer = setInterval(async () => {
    try {
      const job = await api(`/api/jobs/${jobId}`);
      renderJobWorkspace(job);
      if (job.status === 'completed' || job.status === 'failed') {
        clearInterval(state.pollTimer);
        $('btn-generate').disabled = false;
        $('btn-generate').textContent = '🚀 Generate Seamless Multi-Clip Short';
        $('btn-upload-analyze').disabled = false;
        $('btn-upload-analyze').textContent = '✨ Stitch, Analyze with Gemini 4 Hydrogen & Optimize';
        if (job.status === 'completed') toast('Your Short, SEO & thumbnail are ready!');
        else toast(`Failed: ${job.error || 'Unknown error'}`);
        updateScheduleBadge();
      }
    } catch (e) {
      clearInterval(state.pollTimer);
      $('btn-generate').disabled = false;
      $('btn-generate').textContent = '🚀 Generate Seamless Multi-Clip Short';
    }
  }, 1500);
}

function setPublishMode(mode) {
  state.publishMode = mode;
  $('pub-mode-now').classList.toggle('active', mode === 'now');
  $('pub-mode-schedule').classList.toggle('active', mode === 'schedule');
  $('schedule-controls').classList.toggle('hidden', mode !== 'schedule');
  $('btn-publish-action').textContent =
    mode === 'schedule' ? '📅 Schedule Short on Channel' : '⚡ Publish Short to YouTube';
}

function collectMetadataInputs() {
  const hashtags = $('meta-hashtags')
    .value.split(/[\s,]+/)
    .map((h) => h.trim().toLowerCase())
    .filter(Boolean)
    .map((h) => (h.startsWith('#') ? h : `#${h}`));
  const tags = $('meta-tags')
    .value.split(',')
    .map((t) => t.trim())
    .filter(Boolean);
  return {
    title: $('meta-title').value.trim(),
    description: $('meta-description').value.trim(),
    hashtags,
    tags,
    pinned_comment: $('meta-pinned').value.trim(),
  };
}

async function updateScheduleBadge() {
  try {
    const data = await api('/api/tasks');
    const tasks = data.tasks || [];
    const b = $('nav-sched-count');
    if (tasks.length > 0) {
      b.textContent = tasks.length;
      b.classList.remove('hidden');
    } else {
      b.classList.add('hidden');
    }
  } catch (_) {}
}

async function loadSchedule() {
  const el = $('schedule-list');
  try {
    const data = await api('/api/tasks');
    const tasks = data.tasks || [];
    state.activeTasks = tasks;
    const b = $('nav-sched-count');
    if (tasks.length > 0) {
      b.textContent = tasks.length;
      b.classList.remove('hidden');
    } else {
      b.classList.add('hidden');
    }
    if (!tasks.length) {
      el.innerHTML = `<div class="text-center text-sm text-slate-400 py-10">No active notifications. Any AI analysis, unlisted SEO, or boost task runs here in the background (1 at a time) even if you close the browser.</div>`;
      return;
    }
    el.innerHTML = tasks
      .map((t, i) => {
        const cls = t.status === 'failed'
          ? 'badge-err'
          : (t.status === 'needs_action' ? 'badge-ok' : (t.status === 'running' ? 'badge-violet' : 'badge-warn'));
        const label = t.status === 'needs_action' ? 'Ready — Next Step' : t.status.toUpperCase();
        const typeLabel = t.task_type === 'public_analyze' ? 'Boost Public' : 'Optimize Unlisted';
        return `
        <div class="p-4 rounded-xl bg-white/5 border border-white/10 hover:border-violet-500/40 flex flex-wrap items-center justify-between gap-3 transition">
          <div class="min-w-0 flex-1 cursor-pointer" onclick="openTaskNotification(${i})">
            <div class="flex flex-wrap items-center gap-2 mb-1">
              <span class="badge ${cls}">${label}</span>
              <span class="badge badge-violet">${typeLabel}</span>
              <span class="text-[11px] text-slate-400">${t.channel_name || ''}</span>
            </div>
            <div class="font-bold text-sm truncate">${t.title || 'AI Task'}</div>
            <div class="text-xs text-slate-300 mt-0.5">${t.message || ''}</div>
          </div>
          <div class="flex gap-2 shrink-0">
            ${t.status === 'needs_action' ? `<button class="btn-primary text-xs py-1.5 px-3" onclick="openTaskNotification(${i})">Open &amp; Apply</button>` : ''}
            <button class="btn-secondary text-xs py-1.5 px-2.5 text-rose-300" onclick="dismissTaskNotification('${t.id}')" title="${(t.status === 'running' || t.status === 'queued') ? 'Stop & Delete' : 'Dismiss'}">${(t.status === 'running' || t.status === 'queued') ? '⏹ Stop &amp; Delete' : '✕'}</button>
          </div>
        </div>`;
      })
      .join('');
    clearTimeout(window._taskPollTimer);
  } catch (err) {
    el.innerHTML = `<div class="text-center text-xs text-amber-300 py-8">${err.message}</div>`;
  }
}

window.dismissTaskNotification = async (taskId) => {
  await api(`/api/tasks/${taskId}`, { method: 'DELETE' });
  toast('Stopped & deleted task.', 'warn');
  loadSchedule();
  updateScheduleBadge();
};

window.openTaskNotification = async (index) => {
  const t = (state.activeTasks || [])[index];
  if (!t) return;
  if (t.status !== 'needs_action' || !t.result) {
    if (t.status === 'failed') {
      await api(`/api/tasks/${t.id}`, { method: 'DELETE' });
      toast('Dismissed failed task.');
      loadSchedule();
    }
    return;
  }
  const r = t.result;
  // Switch to the right tab and populate the generated SEO result
  if (t.channel_id) window.activateChannel(t.channel_id, true);
  if (t.task_type === 'unlisted_analyze') {
    switchTab('unlisted');
    state.selectedUnlisted = state.selectedUnlisted || { video_id: r.video_id, title: t.title, category_id: '19', privacy_status: 'unlisted' };
    $('unlisted-empty').classList.add('hidden');
    $('unlisted-editor').classList.remove('hidden');
    const m = r.metadata || {};
    $('ul-title').value = m.title || '';
    $('ul-title-count').textContent = `${(m.title || '').length}/60`;
    $('ul-description').value = m.description || '';
    $('ul-hashtags').value = (m.hashtags || []).map((h) => h.toLowerCase()).join(' ');
    $('ul-tags').value = (m.tags || []).join(', ');
    $('ul-pinned').value = m.pinned_comment || '';
    if ($('ul-ig-caption')) $('ul-ig-caption').value = m.instagram_caption || '';
    if ($('ul-fb-caption')) $('ul-fb-caption').value = m.facebook_caption || '';
    if (r.research?.viral_probability_score) {
      $('ul-viral-score').textContent = `Viral: ${r.research.viral_probability_score}%`;
      $('ul-viral-score').classList.remove('hidden');
    }
  } else if (t.task_type === 'public_analyze') {
    switchTab('public');
    state.selectedPublic = state.selectedPublic || { video_id: r.video_id, title: t.title, category_id: '19' };
    $('public-empty').classList.add('hidden');
    $('public-editor').classList.remove('hidden');
    const prev = r.prev_viral_score ?? 0;
    const now = r.new_viral_score ?? 0;
    const delta = r.score_delta ?? (now - prev);
    $('bp-score-card').classList.remove('hidden');
    $('bp-prev-score').textContent = `${prev}%`;
    $('bp-prev-bar').style.width = `${prev}%`;
    $('bp-new-score').textContent = `${now}%`;
    $('bp-new-bar').style.width = `${now}%`;
    $('bp-score-delta').textContent = `${delta >= 0 ? '+' : ''}${delta} pts boost`;
    $('bp-prev-issues').innerHTML = (r.prev_issues || []).map((i) => `<li>${i}</li>`).join('');
    $('bp-improvements').innerHTML = (r.improvements || []).map((i) => `<li>${i}</li>`).join('');
    const m = r.metadata || {};
    $('bp-title').value = m.title || '';
    $('bp-title-count').textContent = `${(m.title || '').length}/60`;
    $('bp-description').value = m.description || '';
    $('bp-hashtags').value = (m.hashtags || []).map((h) => h.toLowerCase()).join(' ');
    $('bp-tags').value = (m.tags || []).join(', ');
    $('bp-pinned').value = m.pinned_comment || '';
  }
  // Delete notification once clicked & opened
  await api(`/api/tasks/${t.id}`, { method: 'DELETE' });
  updateScheduleBadge();
  if (r.warning) {
    toast(`Loaded with fallback (Gemini note: ${r.warning.slice(0, 110)})`, 'warn');
  } else {
    toast('Loaded completed AI result — notification cleared!', 'success');
  }
};

async function loadLibrary() {
  const items = await api('/api/jobs');
  const el = $('library-grid');
  if (!items.length) {
    el.innerHTML = `<div class="col-span-full text-center text-sm text-slate-400 py-10">Library is empty. Create your first Short!</div>`;
    return;
  }
  el.innerHTML = items
    .map((j) => {
      let badgeCls = 'badge-violet';
      let badgeTxt = j.publish_status || j.status;
      if (j.status === 'queued') { badgeCls = 'badge-warn'; badgeTxt = 'Queued'; }
      else if (j.status === 'running') { badgeCls = 'badge-violet'; badgeTxt = `Running ${j.progress || 0}%`; }
      else if (j.status === 'failed') { badgeCls = 'badge-err'; badgeTxt = 'Failed'; }
      else if (j.publish_status === 'needs_review') { badgeCls = 'badge-warn'; badgeTxt = 'Needs Review'; }
      else if (j.publish_status === 'published') { badgeCls = 'badge-ok'; badgeTxt = 'Published ✓'; }
      else if (j.publish_status === 'scheduled_youtube' || j.publish_status === 'scheduled') { badgeCls = 'badge-warn'; badgeTxt = 'Scheduled'; }

      const progBar = j.status === 'running'
        ? `<div class="w-full h-1.5 rounded-full bg-white/10 overflow-hidden"><div class="h-full bg-violet-500 transition-all" style="width:${j.progress || 0}%"></div></div>`
        : '';
      const ytBtn = j.youtube_url
        ? `<a href="${j.youtube_url}" target="_blank" rel="noopener" class="btn-secondary text-[11px] py-1 text-center">YouTube ↗</a>`
        : '';
      const openLabel = (j.status === 'running' || j.status === 'queued') ? 'Watch Live' : (j.publish_status === 'needs_review' ? 'Review & Post' : 'Open Details');

      return `
      <div class="p-3 rounded-xl bg-white/5 border border-white/10 flex flex-col gap-2">
        <div class="aspect-[9/16] max-h-52 w-full rounded-lg overflow-hidden bg-black/50 flex items-center justify-center">
          ${j.thumbnail_url ? `<img src="${j.thumbnail_url}" class="w-full h-full object-cover" />` : `<span class="text-xs text-slate-400 px-2 text-center">${j.status === 'running' ? (j.message || 'Processing...') : (j.youtube_url ? 'Uploaded & auto-deleted locally ✓' : j.status)}</span>`}
        </div>
        <div class="font-semibold text-xs truncate">${j.metadata?.title || j.topic}</div>
        <div class="text-[10px] text-slate-400 truncate">${j.channel_name || ''} • ${j.target_duration || 0}s</div>
        ${progBar}
        <div class="flex items-center justify-between text-[11px] text-slate-400">
          <span class="badge ${badgeCls}">${badgeTxt}</span>
          <span>${(j.updated_at || '').slice(0, 16).replace('T', ' ')}</span>
        </div>
        <div class="flex gap-1.5">
          <button class="btn-secondary text-xs flex-1" onclick="openJobInStudio('${j.id}')">${openLabel}</button>
          ${ytBtn}
        </div>
      </div>`;
    })
    .join('');

  clearTimeout(window._libTimer);
}

window.openJobInStudio = async (jobId) => {
  const job = await api(`/api/jobs/${jobId}`);
  switchTab('studio');
  renderJobWorkspace(job);
  if (job.status === 'running' || job.status === 'queued') pollJob(job.id);
};

window.cancelJobSchedule = async (jobId) => {
  await api(`/api/jobs/${jobId}/cancel-schedule`, { method: 'POST' });
  toast('Schedule cancelled.');
  loadSchedule();
  updateScheduleBadge();
};

function bindEvents() {
  document.querySelectorAll('nav .tab-btn, .sidebar-tab-btn').forEach((btn) => {
    btn.onclick = () => switchTab(btn.dataset.tab);
  });

  if ($('btn-mobile-menu')) $('btn-mobile-menu').onclick = openMobileSidebar;
  if ($('btn-close-sidebar')) $('btn-close-sidebar').onclick = closeMobileSidebar;
  if ($('mobile-sidebar-backdrop')) $('mobile-sidebar-backdrop').onclick = closeMobileSidebar;
  if ($('btn-sidebar-settings')) {
    $('btn-sidebar-settings').onclick = () => {
      closeMobileSidebar();
      $('btn-open-settings').click();
    };
  }
  if ($('btn-sidebar-logout')) {
    $('btn-sidebar-logout').onclick = () => {
      closeMobileSidebar();
      $('btn-logout').click();
    };
  }

  // Source mode toggle (Upload from Gemini/Flow vs AI API generate)
  const setSrcMode = (mode) => {
    const isUp = mode === 'upload';
    $('src-mode-upload').classList.toggle('active', isUp);
    $('src-mode-ai').classList.toggle('active', !isUp);
    $('upload-panel').classList.toggle('hidden', !isUp);
    $('ai-panel').classList.toggle('hidden', isUp);
  };
  $('src-mode-upload').onclick = () => setSrcMode('upload');
  $('src-mode-ai').onclick = () => setSrcMode('ai');

  $('up-clips').onchange = (e) => {
    const n = e.target.files?.length || 0;
    $('up-clips-count').textContent = n
      ? `${n} clip${n > 1 ? 's' : ''} selected — will be stitched seamlessly into 1 Short.`
      : 'Select 1 clip, or multiple ≤10s clips to stitch into 1 cohesive Short.';
  };

  $('up-auto-publish').onchange = (e) => {
    $('up-auto-opts').classList.toggle('hidden', !e.target.checked);
    $('btn-upload-analyze').textContent = e.target.checked
      ? '⚡ Stitch, Analyze & Post Directly to YouTube'
      : '✨ Stitch, Analyze with Gemini 4 Hydrogen & Optimize';
  };

  $('btn-upload-analyze').onclick = async () => {
    const files = $('up-clips').files;
    if (!files || !files.length) return toast('Please select at least one video clip.', 'warn');

    if ($('up-auto-publish')?.checked) {
      const ok = await confirmYouTubePost(
        $('channel-select').value,
        `AUTO-PUBLISH (${$('up-auto-privacy')?.value || 'public'}) after AI analysis`,
        $('up-hint').value.trim() || `${files.length} clip(s)`
      );
      if (!ok) return toast('Cancelled — nothing was uploaded.', 'warn');
    }

    $('btn-upload-analyze').disabled = true;
    $('btn-upload-analyze').textContent = '⏳ Uploading, Stitching & Analyzing...';
    $('publish-feedback').classList.add('hidden');
    try {
      const fd = new FormData();
      Array.from(files).forEach((f) => fd.append('clips', f));
      fd.append('channel_id', $('channel-select').value);
      fd.append('custom_channel_name', $('custom-name').value.trim());
      fd.append('custom_niche', $('custom-niche').value.trim());
      fd.append('custom_tone', $('custom-tone').value.trim());
      fd.append('user_hint', $('up-hint').value.trim());
      fd.append('aesthetic_id', $('up-aesthetic-select').value);
      fd.append('transition_id', $('up-transition-select').value);
      fd.append('auto_publish', $('up-auto-publish')?.checked ? 'true' : 'false');
      fd.append('privacy_status', $('up-auto-privacy')?.value || 'public');
      fd.append('contains_synthetic_media', $('up-auto-ai')?.value || 'yes');
      const mFile = $('up-music').files?.[0];
      if (mFile) fd.append('music', mFile);
      const tFile = $('up-thumb').files?.[0];
      if (tFile) fd.append('thumbnail', tFile);

      const job = await api('/api/upload-and-analyze', { method: 'POST', body: fd });
      renderJobWorkspace(job);
      pollJob(job.id);
    } catch (e) {
      toast(e.message);
      $('btn-upload-analyze').disabled = false;
      $('btn-upload-analyze').textContent = '✨ Stitch, Analyze with Gemini 4 Hydrogen & Optimize';
    }
  };

  $('channel-select').onchange = (e) => {
    $('custom-channel-fields').classList.toggle('hidden', e.target.value !== 'custom');
  };

  $('duration-slider').oninput = (e) => updateClipPlanLabel(parseInt(e.target.value, 10));

  document.querySelectorAll('[data-idea]').forEach((chip) => {
    chip.onclick = () => ($('topic-input').value = chip.dataset.idea);
  });

  $('meta-title').oninput = (e) => {
    $('title-char-count').textContent = `${e.target.value.length}/60`;
  };

  $('copy-hashtags').onclick = () => {
    navigator.clipboard.writeText($('meta-hashtags').value);
    toast('Copied lowercase hashtags!');
  };
  $('copy-tags').onclick = () => {
    navigator.clipboard.writeText($('meta-tags').value);
    toast('Copied tags!');
  };

  $('btn-generate').onclick = async () => {
    const topic = $('topic-input').value.trim();
    if (!topic) return toast('Please enter a Short idea or topic first.');

    $('btn-generate').disabled = true;
    $('btn-generate').textContent = '⏳ Running Multi-Agent Pipeline...';
    $('publish-feedback').classList.add('hidden');
    try {
      const job = await api('/api/generate', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          topic,
          channel_id: $('channel-select').value,
          custom_channel_name: $('custom-name').value.trim() || null,
          custom_niche: $('custom-niche').value.trim() || null,
          custom_tone: $('custom-tone').value.trim() || null,
          target_duration_seconds: parseInt($('duration-slider').value, 10),
          aesthetic_id: $('aesthetic-select').value,
          hook_id: $('hook-select').value,
          transition_id: $('transition-select').value,
          use_frame_chaining: $('frame-chain-toggle').checked,
        }),
      });
      renderJobWorkspace(job);
      pollJob(job.id);
    } catch (e) {
      toast(e.message);
      $('btn-generate').disabled = false;
      $('btn-generate').textContent = '🚀 Generate Seamless Multi-Clip Short';
    }
  };

  $('btn-save-meta').onclick = async () => {
    if (!state.activeJobId) return;
    const payload = collectMetadataInputs();
    const updated = await api(`/api/jobs/${state.activeJobId}/metadata`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    renderJobWorkspace(updated);
    toast('Metadata saved (hashtags locked to lowercase).');
  };

  $('pub-mode-now').onclick = () => setPublishMode('now');
  $('pub-mode-schedule').onclick = () => setPublishMode('schedule');

  $('btn-publish-action').onclick = async () => {
    if (!state.activeJobId) return;
    const meta = collectMetadataInputs();
    let scheduledIso = null;
    if (state.publishMode === 'schedule') {
      const raw = $('pub-datetime').value;
      if (!raw) return toast('Please choose a publish date & time.', 'warn');
      scheduledIso = new Date(raw).toISOString();
    }
    const targetChId = state.activeJob?.channel_id || $('channel-select').value;
    const actionLabel = state.publishMode === 'schedule'
      ? `schedule this video (${$('pub-privacy').value})`
      : `publish this video (${$('pub-privacy').value})`;
    const ok = await confirmYouTubePost(targetChId, actionLabel, meta.title);
    if (!ok) return toast('Cancelled — nothing was posted.', 'warn');
    try {
      const updated = await api(`/api/jobs/${state.activeJobId}/publish`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          mode: state.publishMode,
          privacy_status: $('pub-privacy').value,
          scheduled_at: scheduledIso,
          timezone: $('pub-timezone').value || 'UTC',
          use_native_youtube_schedule: $('pub-native-yt').checked,
          post_pinned_comment: $('pub-pin-comment').checked,
          contains_synthetic_media: $('pub-ai-used').value === 'yes',
          ...meta,
        }),
      });
      renderJobWorkspace(updated);
      const fb = $('publish-feedback');
      fb.textContent = updated.message + (updated.youtube_url ? ` (${updated.youtube_url})` : '');
      fb.classList.remove('hidden');
      toast(updated.message);
      updateScheduleBadge();
    } catch (e) {
      toast(e.message);
    }
  };

  // Settings Modal
  $('btn-open-settings').onclick = async () => {
    try {
      const s = await api('/api/settings');
      if (s.veo_model_id) $('set-veo-model').value = s.veo_model_id;
      if (s.imagen_model_id) $('set-imagen-model').value = s.imagen_model_id;
      if (s.max_clip_seconds) $('set-max-clip').value = s.max_clip_seconds;
    } catch (_) {}
    $('settings-modal').classList.remove('hidden');
  };
  $('btn-close-settings').onclick = () => $('settings-modal').classList.add('hidden');
  $('btn-save-settings').onclick = async () => {
    const body = {
      veo_model_id: $('set-veo-model').value.trim(),
      imagen_model_id: $('set-imagen-model').value.trim(),
      max_clip_seconds: parseInt($('set-max-clip').value, 10) || 10,
    };
    const key = $('set-gemini-key').value.trim();
    if (key) body.gemini_api_key = key;
    await api('/api/settings', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    toast('Settings saved!');
    await loadOptions();
    $('settings-modal').classList.add('hidden');
  };

  $('btn-go-channels').onclick = () => {
    $('settings-modal').classList.add('hidden');
    switchTab('channels');
  };

  $('btn-refresh-schedule').onclick = loadSchedule;
  if ($('btn-clear-queue')) {
    $('btn-clear-queue').onclick = async () => {
      try {
        await api('/api/tasks', { method: 'DELETE' });
        toast('Cleared entire queue & freed memory.', 'warn');
        loadSchedule();
        updateScheduleBadge();
      } catch (err) {
        toast(err.message, 'error');
      }
    };
  }
  $('btn-refresh-library').onclick = loadLibrary;
  $('pill-youtube-select').onchange = (e) => {
    window.activateChannel(e.target.value);
    if (!$('tab-unlisted').classList.contains('hidden')) loadUnlistedVideos();
    if (!$('tab-public').classList.contains('hidden')) loadPublicVideos();
  };
  $('channel-select').onchange = (e) => {
    $('custom-channel-fields').classList.toggle('hidden', e.target.value !== 'custom');
    window.activateChannel(e.target.value, true);
  };
  $('ul-channel-select').onchange = (e) => {
    window.activateChannel(e.target.value, true);
    loadUnlistedVideos();
  };
  $('bp-channel-select').onchange = (e) => {
    window.activateChannel(e.target.value, true);
    loadPublicVideos();
  };

  $('ch-yt-secret').onchange = async (e) => {
    const cid = $('ch-id').value.trim();
    const file = e.target.files?.[0];
    if (!file) return;
    if (!cid) return toast('Save the channel profile first, then upload its client_secret.json.');
    const fd = new FormData();
    fd.append('file', file);
    fd.append('channel_id', cid);
    try {
      const data = await api('/api/youtube/client-secret', { method: 'POST', body: fd });
      populateChannelSelects(data.channels);
      const updated = (data.channels || []).find((c) => c.id === cid);
      updateChannelYtBadge(updated);
      toast('Uploaded client_secret.json for this channel!');
    } catch (err) {
      toast(err.message);
    }
  };

  $('btn-ch-connect-yt').onclick = async () => {
    const cid = $('ch-id').value.trim();
    if (!cid) return toast('Save the channel profile first before connecting YouTube.');
    try {
      const { auth_url } = await api(`/api/youtube/auth-url?channel_id=${encodeURIComponent(cid)}`);
      window.location.href = auth_url;
    } catch (err) {
      toast(err.message);
    }
  };

  $('btn-ch-disconnect-yt').onclick = async () => {
    const cid = $('ch-id').value.trim();
    if (!cid) return;
    try {
      const data = await api(`/api/youtube/disconnect?channel_id=${encodeURIComponent(cid)}`, { method: 'POST' });
      populateChannelSelects(data.channels);
      const updated = (data.channels || []).find((c) => c.id === cid);
      updateChannelYtBadge(updated);
      toast('Disconnected YouTube account from this channel.');
    } catch (err) {
      toast(err.message);
    }
  };

  $('btn-refresh-unlisted').onclick = loadUnlistedVideos;
  $('btn-refresh-public').onclick = loadPublicVideos;

  $('btn-ch-new').onclick = () => {
    $('ch-id').value = '';
    $('ch-name').value = '';
    $('ch-niche').value = '';
    $('ch-audience').value = '';
    $('ch-tone').value = '';
    $('ch-keywords').value = '';
    $('ch-hashtags').value = '#shorts #viral';
    $('ch-description').value = '';
    $('ch-hours').value = '06:30, 12:00, 19:00';
    $('ch-category').value = '19';
    $('ch-color').value = '#f59e0b';
    $('ch-ig-id').value = '';
    $('ch-fb-id').value = '';
    $('ch-meta-token').value = '';
    updateChannelMetaBadge(null);
    $('ch-form-title').textContent = 'Add New Channel SEO Profile';
    $('btn-ch-delete').classList.add('hidden');
  };

  $('btn-ch-save').onclick = async () => {
    const name = $('ch-name').value.trim();
    if (!name) return toast('Please enter a channel name.');
    try {
      const fd = new FormData();
      fd.append('id', $('ch-id').value.trim());
      fd.append('name', name);
      fd.append('niche', $('ch-niche').value.trim());
      fd.append('target_audience', $('ch-audience').value.trim());
      fd.append('tone', $('ch-tone').value.trim());
      fd.append('keywords', $('ch-keywords').value.trim());
      fd.append('default_hashtags', $('ch-hashtags').value.trim());
      fd.append('default_description', $('ch-description').value.trim());
      fd.append('best_posting_hours', $('ch-hours').value.trim());
      fd.append('youtube_category_id', $('ch-category').value);
      fd.append('primary_color', $('ch-color').value);
      fd.append('ig_account_id', $('ch-ig-id').value.trim());
      fd.append('fb_page_id', $('ch-fb-id').value.trim());
      fd.append('meta_access_token', $('ch-meta-token').value.trim());
      const data = await api('/api/channels', { method: 'POST', body: fd });
      $('ch-meta-token').value = '';
      populateChannelSelects(data.channels);
      const savedId = data.channel?.id;
      if (savedId) {
        $('ch-id').value = savedId;
        $('channel-select').value = savedId;
        $('ul-channel-select').value = savedId;
        $('bp-channel-select').value = savedId;
        const savedObj = (data.channels || []).find((c) => c.id === savedId);
        updateChannelYtBadge(savedObj);
      }
      toast(`Saved "${name}" & set as active channel!`);
    } catch (err) {
      toast(err.message);
    }
  };

  $('btn-ch-delete').onclick = async () => {
    const cid = $('ch-id').value.trim();
    if (!cid) return;
    try {
      const data = await api(`/api/channels/${cid}`, { method: 'DELETE' });
      populateChannelSelects(data.channels);
      $('btn-ch-new').click();
      toast('Deleted / reset channel profile.');
    } catch (err) {
      toast(err.message);
    }
  };

  $('bp-title').oninput = (e) => {
    $('bp-title-count').textContent = `${e.target.value.length}/60`;
  };

  $('btn-bp-analyze').onclick = async () => {
    if (!state.selectedPublic) return toast('Select a Public Short first.', 'warn');
    const v = state.selectedPublic;
    const btn = $('btn-bp-analyze');
    const idleLabel = '🔍 Audit & Compare Viral Score (Prev vs. Now)';
    btn.disabled = true;
    btn.textContent = '⏳ Queueing...';
    try {
      const fd = new FormData();
      fd.append('video_id', v.video_id);
      fd.append('channel_id', $('bp-channel-select').value);
      fd.append('current_title', v.title || '');
      fd.append('current_description', v.description || '');
      fd.append('current_tags', (v.tags || []).join(', '));
      fd.append('views', String(v.views || 0));
      fd.append('likes', String(v.likes || 0));
      fd.append('comments', String(v.comments || 0));
      fd.append('user_hint', $('bp-hint').value.trim());

      // Non-blocking: queues in background 1-at-a-time FIFO worker & returns immediately
      const task = await api('/api/youtube/public/analyze-async', { method: 'POST', body: fd });
      updateScheduleBadge();
      toast('Audit queued! Will auto-fill right here when complete.', 'warn');
      _watchSingleTask(task.id, btn, idleLabel, (res) => {
        _applyPublicResult(res);
        if (res.warning) {
          toast(`Audit ready (fallback: ${res.warning.slice(0, 100)})`, 'warn');
        } else {
          toast(`Viral score boosted: ${res.prev_viral_score}% → ${res.new_viral_score}%!`, 'success');
        }
      });
    } catch (err) {
      btn.disabled = false;
      btn.textContent = idleLabel;
      toast(err.message, err.message.includes('already queued') ? 'warn' : 'error');
    }
  };

  $('btn-bp-update').onclick = async () => {
    if (!state.selectedPublic) return toast('Select a Public Short first.', 'warn');
    const v = state.selectedPublic;
    const targetChId = $('bp-channel-select').value;
    const ok = await confirmYouTubePost(
      targetChId,
      'update this LIVE Public Short',
      $('bp-title').value.trim() || v.title
    );
    if (!ok) return toast('Cancelled — live Short was not changed.', 'warn');
    $('btn-bp-update').disabled = true;
    $('btn-bp-update').textContent = '⏳ Updating Live Short on YouTube...';
    try {
      const fd = new FormData();
      fd.append('channel_id', $('bp-channel-select').value);
      fd.append('title', $('bp-title').value.trim());
      fd.append('description', $('bp-description').value.trim());
      fd.append('hashtags', $('bp-hashtags').value.trim());
      fd.append('tags', $('bp-tags').value.trim());
      fd.append('category_id', v.category_id || '19');
      fd.append('privacy_status', 'public');
      fd.append('scheduled_at', '');
      fd.append('pinned_comment', $('bp-pinned').value.trim());
      fd.append('post_pinned_comment', $('bp-post-comment').checked ? 'true' : 'false');
      fd.append('contains_synthetic_media', $('bp-ai-used').value);
      const tf = $('bp-thumb-file').files?.[0];
      if (tf) fd.append('thumbnail', tf);

      const res = await api(`/api/youtube/unlisted/${v.video_id}/update`, { method: 'POST', body: fd });
      const fb = $('bp-feedback');
      fb.textContent = res.message;
      fb.classList.remove('hidden');
      toast(res.message);
      loadPublicVideos();
    } catch (err) {
      toast(err.message);
    } finally {
      $('btn-bp-update').disabled = false;
      $('btn-bp-update').textContent = '🚀 Apply Upgrade to Live Public Short';
    }
  };

  $('ul-title').oninput = (e) => {
    $('ul-title-count').textContent = `${e.target.value.length}/60`;
  };
  $('ul-privacy').onchange = (e) => {
    $('ul-schedule-box').classList.toggle('hidden', e.target.value !== 'schedule');
  };

function _applyUnlistedResult(r) {
  const m = r.metadata || {};
  $('ul-title').value = m.title || '';
  $('ul-title-count').textContent = `${(m.title || '').length}/60`;
  $('ul-description').value = m.description || '';
  $('ul-hashtags').value = (m.hashtags || []).map((h) => h.toLowerCase()).join(' ');
  $('ul-tags').value = (m.tags || []).join(', ');
  $('ul-pinned').value = m.pinned_comment || '';
  if ($('ul-ig-caption')) $('ul-ig-caption').value = m.instagram_caption || '';
  if ($('ul-fb-caption')) $('ul-fb-caption').value = m.facebook_caption || '';
  if (r.research?.viral_probability_score) {
    $('ul-viral-score').textContent = `Viral: ${r.research.viral_probability_score}%`;
    $('ul-viral-score').classList.remove('hidden');
  }
}

function _applyPublicResult(r) {
  const prev = r.prev_viral_score ?? 0;
  const now = r.new_viral_score ?? 0;
  const delta = r.score_delta ?? (now - prev);
  $('bp-score-card').classList.remove('hidden');
  $('bp-prev-score').textContent = `${prev}%`;
  $('bp-prev-bar').style.width = `${prev}%`;
  $('bp-new-score').textContent = `${now}%`;
  $('bp-new-bar').style.width = `${now}%`;
  $('bp-score-delta').textContent = `${delta >= 0 ? '+' : ''}${delta} pts boost`;
  $('bp-prev-issues').innerHTML = (r.prev_issues || []).map((i) => `<li>${i}</li>`).join('');
  $('bp-improvements').innerHTML = (r.improvements || []).map((i) => `<li>${i}</li>`).join('');
  const m = r.metadata || {};
  $('bp-title').value = m.title || '';
  $('bp-title-count').textContent = `${(m.title || '').length}/60`;
  $('bp-description').value = m.description || '';
  $('bp-hashtags').value = (m.hashtags || []).map((h) => h.toLowerCase()).join(' ');
  $('bp-tags').value = (m.tags || []).join(', ');
  $('bp-pinned').value = m.pinned_comment || '';
}

function _watchSingleTask(taskId, btnEl, idleLabel, onComplete) {
  clearInterval(window[`_watch_${btnEl.id}`]);
  btnEl.disabled = true;
  btnEl.textContent = '⏳ In Task Queue...';
  window[`_watch_${btnEl.id}`] = setInterval(async () => {
    try {
      const task = await api(`/api/tasks/${taskId}`);
      if (task.status === 'running') {
        btnEl.textContent = '⏳ Analyzing...';
      } else if (task.status === 'needs_action' && task.result) {
        clearInterval(window[`_watch_${btnEl.id}`]);
        btnEl.disabled = false;
        btnEl.textContent = idleLabel;
        onComplete(task.result);
        // Auto-clear notification since user already received it on-screen
        try { await api(`/api/tasks/${taskId}`, { method: 'DELETE' }); } catch (_) {}
        updateScheduleBadge();
      } else if (task.status === 'failed') {
        clearInterval(window[`_watch_${btnEl.id}`]);
        btnEl.disabled = false;
        btnEl.textContent = idleLabel;
        toast(task.message || 'AI task failed.', 'error');
        updateScheduleBadge();
      }
    } catch (_) {
      // Task was cancelled or deleted externally
      clearInterval(window[`_watch_${btnEl.id}`]);
      btnEl.disabled = false;
      btnEl.textContent = idleLabel;
      updateScheduleBadge();
    }
  }, 3000);
}

  $('btn-ul-analyze').onclick = async () => {
    if (!state.selectedUnlisted) return toast('Select a Short first.', 'warn');
    const v = state.selectedUnlisted;
    const btn = $('btn-ul-analyze');
    const idleLabel = '✨ Analyze & Generate Viral SEO (Free Tier)';
    btn.disabled = true;
    btn.textContent = '⏳ Queueing...';
    try {
      const fd = new FormData();
      fd.append('video_id', v.video_id);
      fd.append('channel_id', $('ul-channel-select').value);
      fd.append('current_title', v.title || '');
      fd.append('current_description', v.description || '');
      fd.append('user_hint', $('ul-hint').value.trim());
      const vf = $('ul-video-file').files?.[0];
      if (vf) fd.append('video_file', vf);

      // Non-blocking: queues in background 1-at-a-time FIFO worker & returns immediately
      const task = await api('/api/youtube/unlisted/analyze-async', { method: 'POST', body: fd });
      updateScheduleBadge();
      toast('Task queued! Will auto-fill right here when complete.', 'warn');
      _watchSingleTask(task.id, btn, idleLabel, (res) => {
        _applyUnlistedResult(res);
        if (res.warning) {
          toast(`Completed with fallback: ${res.warning.slice(0, 100)}`, 'warn');
        } else {
          toast('Viral SEO ready! Review & click Apply to post.', 'success');
        }
      });
    } catch (err) {
      btn.disabled = false;
      btn.textContent = idleLabel;
      toast(err.message, err.message.includes('already queued') ? 'warn' : 'error');
    }
  };

  $('btn-ul-update').onclick = async () => {
    if (!state.selectedUnlisted) return toast('Select a Short first.', 'warn');
    const v = state.selectedUnlisted;
    const mode = $('ul-privacy').value;
    let schedIso = '';
    if (mode === 'schedule') {
      const raw = $('ul-datetime').value;
      if (!raw) return toast('Please choose a publish date & time.', 'warn');
      schedIso = new Date(raw).toISOString();
    }
    const targetChId = $('ul-channel-select').value;
    const ok = await confirmYouTubePost(
      targetChId,
      mode === 'schedule' ? 'schedule & update this Short' : `update & set visibility to ${mode.toUpperCase()}`,
      $('ul-title').value.trim() || v.title
    );
    if (!ok) return toast('Cancelled — YouTube video was not changed.', 'warn');
    $('btn-ul-update').disabled = true;
    $('btn-ul-update').textContent = '⏳ Updating on YouTube...';
    try {
      const fd = new FormData();
      fd.append('channel_id', $('ul-channel-select').value);
      fd.append('title', $('ul-title').value.trim());
      fd.append('description', $('ul-description').value.trim());
      fd.append('hashtags', $('ul-hashtags').value.trim());
      fd.append('tags', $('ul-tags').value.trim());
      fd.append('category_id', v.category_id || '22');
      fd.append('privacy_status', mode === 'schedule' ? 'private' : mode);
      fd.append('scheduled_at', schedIso);
      fd.append('pinned_comment', $('ul-pinned').value.trim());
      fd.append('post_pinned_comment', $('ul-post-comment').checked ? 'true' : 'false');
      fd.append('contains_synthetic_media', $('ul-ai-used').value);
      if ($('ul-cross-fb')?.checked) fd.append('crosspost_facebook', 'true');
      if ($('ul-cross-ig')?.checked) fd.append('crosspost_instagram', 'true');
      fd.append('fb_video_id', $('ul-fb-vid-id')?.value.trim() || '');
      fd.append('public_video_url', $('ul-public-url')?.value.trim() || '');
      fd.append('instagram_caption', $('ul-ig-caption')?.value.trim() || '');
      fd.append('facebook_caption', $('ul-fb-caption')?.value.trim() || '');
      const tf = $('ul-thumb-file').files?.[0];
      if (tf) fd.append('thumbnail', tf);

      const res = await api(`/api/youtube/unlisted/${v.video_id}/update`, { method: 'POST', body: fd });
      const fb = $('ul-feedback');
      fb.textContent = res.message;
      fb.classList.remove('hidden');
      toast(res.message);
      loadUnlistedVideos();
    } catch (err) {
      toast(err.message);
    } finally {
      $('btn-ul-update').disabled = false;
      $('btn-ul-update').textContent = '🚀 Apply SEO & Update on YouTube';
    }
  };
}

function updateChannelMetaBadge(c) {
  const b = $('ch-meta-badge');
  if (!b) return;
  if (c?.ig_configured && c?.fb_configured) {
    b.textContent = 'IG + FB Linked ✓';
    b.className = 'badge badge-ok';
  } else if (c?.ig_configured) {
    b.textContent = 'IG Linked ✓';
    b.className = 'badge badge-ok';
  } else if (c?.fb_configured) {
    b.textContent = 'FB Linked ✓';
    b.className = 'badge badge-ok';
  } else {
    b.textContent = 'Optional';
    b.className = 'badge badge-warn';
  }
}

function syncUnlistedMetaBox(channelId) {
  const ch = (state.channels || []).find((c) => c.id === channelId);
  const box = $('ul-meta-box');
  if (!box) return;
  const hasAny = Boolean(ch?.ig_configured || ch?.fb_configured);
  box.classList.toggle('hidden', !hasAny);
  if ($('ul-fb-wrap')) {
    $('ul-fb-wrap').classList.toggle('hidden', !ch?.fb_configured);
    $('ul-fb-wrap').classList.toggle('flex', Boolean(ch?.fb_configured));
  }
  if ($('ul-ig-wrap')) {
    $('ul-ig-wrap').classList.toggle('hidden', !ch?.ig_configured);
    $('ul-ig-wrap').classList.toggle('flex', Boolean(ch?.ig_configured));
  }
}

function updateChannelYtBadge(c) {
  const b = $('ch-yt-badge');
  const disc = $('btn-ch-disconnect-yt');
  if (!b || !disc) return;
  if (c?.youtube_connected) {
    b.textContent = 'YT Linked ✓';
    b.className = 'badge badge-ok';
    disc.classList.remove('hidden');
  } else if (c?.youtube_secret_present) {
    b.textContent = 'Secret Uploaded (Connect)';
    b.className = 'badge badge-violet';
    disc.classList.add('hidden');
  } else {
    b.textContent = 'Not Linked';
    b.className = 'badge badge-warn';
    disc.classList.add('hidden');
  }
}

function renderChannelsList() {
  const el = $('channels-list');
  if (!el) return;
  const list = state.channels || [];
  if (!list.length) {
    el.innerHTML = `<p class="text-xs text-slate-400 text-center py-6">No channels saved yet.</p>`;
    return;
  }
  el.innerHTML = list
    .map(
      (c, i) => `
      <div class="p-3 rounded-xl bg-white/5 border border-white/10 hover:border-violet-500/40 space-y-2 transition">
        <div class="flex items-center justify-between gap-2">
          <div class="flex items-center gap-2 min-w-0">
            <span class="w-3 h-3 rounded-full shrink-0" style="background:${c.primary_color || '#f59e0b'}"></span>
            <div class="min-w-0">
              <div class="text-xs font-bold truncate">${c.name}</div>
              <div class="text-[11px] text-slate-400 truncate">${c.niche || ''}</div>
            </div>
          </div>
          <span class="badge ${c.youtube_connected ? 'badge-ok' : (c.youtube_secret_present ? 'badge-violet' : 'badge-warn')}">${c.youtube_connected ? 'YT Linked' : (c.youtube_secret_present ? 'Sign In' : 'Unlinked')}</span>
        </div>
        <div class="text-[11px] text-violet-200 truncate">${(c.default_hashtags || []).join(' ')}</div>
        <div class="flex gap-2">
          <button type="button" class="btn-secondary text-[11px] py-1 flex-1" onclick="activateChannel('${c.id}')">✓ Use Everywhere</button>
          <button type="button" class="btn-secondary text-[11px] py-1 px-3" onclick="editChannel(${i})">Edit / Link YT</button>
        </div>
      </div>`
    )
    .join('');
}

window.activateChannel = (channelId, silent = false) => {
  ['pill-youtube-select', 'channel-select', 'ul-channel-select', 'bp-channel-select'].forEach((id) => {
    if ($(id)) $(id).value = channelId;
  });
  if (channelId) localStorage.setItem('veoshorts_active_channel', channelId);
  updateHeaderYouTubePill(channelId);
  if (!silent) {
    const ch = (state.channels || []).find((c) => c.id === channelId);
    toast(`Switched active channel to: ${ch?.name || channelId}`);
  }
};

window.editChannel = (index) => {
  const c = (state.channels || [])[index];
  if (!c) return;
  $('ch-id').value = c.id;
  $('ch-name').value = c.name || '';
  $('ch-niche').value = c.niche || '';
  $('ch-audience').value = c.target_audience || '';
  $('ch-tone').value = c.tone || '';
  $('ch-keywords').value = (c.keywords || []).join(', ');
  $('ch-hashtags').value = (c.default_hashtags || []).join(' ');
  $('ch-description').value = c.default_description || '';
  $('ch-hours').value = (c.best_posting_hours || []).join(', ');
  $('ch-category').value = String(c.youtube_category_id || '19');
  $('ch-color').value = c.primary_color || '#f59e0b';
  $('ch-ig-id').value = c.ig_account_id || '';
  $('ch-fb-id').value = c.fb_page_id || '';
  $('ch-meta-token').value = '';
  $('ch-form-title').textContent = `Edit: ${c.name}`;
  $('btn-ch-delete').classList.remove('hidden');
  updateChannelYtBadge(c);
  updateChannelMetaBadge(c);
  scrollToEditorOnMobile($('ch-form-title'));
};

async function loadUnlistedVideos() {
  const el = $('unlisted-list');
  el.innerHTML = `<p class="text-xs text-slate-400 py-8 text-center">Loading Unlisted/Private Shorts...</p>`;
  try {
    const cid = $('ul-channel-select')?.value || '';
    const { videos } = await api(`/api/youtube/unlisted?channel_id=${encodeURIComponent(cid)}`);
    state.unlistedVideos = videos || [];
    if (!state.unlistedVideos.length) {
      el.innerHTML = `<p class="text-xs text-slate-400 py-8 text-center">No Unlisted/Private videos found. Upload a Short in the YouTube app with a viral sound, save it as Unlisted, then click Refresh.</p>`;
      return;
    }
    el.innerHTML = state.unlistedVideos
      .map(
        (v, i) => `
        <button type="button" onclick="selectUnlistedVideo(${i})" class="w-full text-left p-2.5 rounded-xl bg-white/5 hover:bg-violet-500/15 border border-white/10 hover:border-violet-500/40 flex items-center gap-3 transition">
          <img src="${v.thumbnail_url}" class="w-12 h-16 rounded-lg object-cover shrink-0 bg-black/50" />
          <div class="min-w-0 flex-1">
            <div class="text-xs font-semibold truncate">${v.title || 'Untitled Short'}</div>
            <div class="flex items-center gap-1.5 mt-1">
              <span class="badge ${v.display_status === 'draft' ? 'badge-ok' : (v.privacy_status === 'unlisted' ? 'badge-warn' : 'badge-violet')}">${v.display_status || v.privacy_status}</span>
              <span class="text-[10px] text-slate-400">${v.duration || ''}</span>
            </div>
          </div>
        </button>`
      )
      .join('');
  } catch (err) {
    el.innerHTML = `<p class="text-xs text-amber-300 py-6 text-center">${err.message}</p>`;
  }
}

function scrollToEditorOnMobile(el) {
  if (!el || window.innerWidth > 1024) return;
  setTimeout(() => {
    el.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }, 60);
}

window.selectUnlistedVideo = (index) => {
  const v = (state.unlistedVideos || [])[index];
  if (!v) return;
  state.selectedUnlisted = v;
  $('unlisted-empty').classList.add('hidden');
  $('unlisted-editor').classList.remove('hidden');
  $('ul-thumb-preview').src = v.thumbnail_url || '';
  $('ul-current-title').textContent = v.title || 'Untitled Short';
  $('ul-meta-info').textContent = `${v.privacy_status.toUpperCase()} • ${v.video_id}`;
  $('ul-yt-link').href = v.youtube_url;
  $('ul-title').value = v.title || '';
  $('ul-title-count').textContent = `${(v.title || '').length}/60`;
  $('ul-description').value = v.description || '';
  $('ul-tags').value = (v.tags || []).join(', ');
  $('ul-hashtags').value = '#shorts';
  $('ul-pinned').value = '';
  $('ul-viral-score').classList.add('hidden');
  $('ul-feedback').classList.add('hidden');
  syncUnlistedMetaBox($('ul-channel-select')?.value || '');
  scrollToEditorOnMobile($('unlisted-editor'));
};

async function loadPublicVideos() {
  const el = $('public-list');
  el.innerHTML = `<p class="text-xs text-slate-400 py-8 text-center">Loading Public Shorts...</p>`;
  try {
    const cid = $('bp-channel-select')?.value || '';
    const { videos } = await api(`/api/youtube/public?channel_id=${encodeURIComponent(cid)}`);
    state.publicVideos = videos || [];
    if (!state.publicVideos.length) {
      el.innerHTML = `<p class="text-xs text-slate-400 py-8 text-center">No Public videos found on your connected channel.</p>`;
      return;
    }
    el.innerHTML = state.publicVideos
      .map(
        (v, i) => `
        <button type="button" onclick="selectPublicVideo(${i})" class="w-full text-left p-2.5 rounded-xl bg-white/5 hover:bg-violet-500/15 border border-white/10 hover:border-violet-500/40 flex items-center gap-3 transition">
          <img src="${v.thumbnail_url}" class="w-12 h-16 rounded-lg object-cover shrink-0 bg-black/50" />
          <div class="min-w-0 flex-1">
            <div class="text-xs font-semibold truncate">${v.title || 'Untitled Short'}</div>
            <div class="flex flex-wrap items-center gap-1.5 mt-1 text-[10px] text-slate-300">
              <span class="badge badge-violet">👁 ${Number(v.views || 0).toLocaleString()}</span>
              <span class="badge badge-ok">👍 ${Number(v.likes || 0).toLocaleString()}</span>
              <span class="badge badge-warn">💬 ${Number(v.comments || 0).toLocaleString()}</span>
            </div>
          </div>
        </button>`
      )
      .join('');
  } catch (err) {
    el.innerHTML = `<p class="text-xs text-amber-300 py-6 text-center">${err.message}</p>`;
  }
}

window.selectPublicVideo = (index) => {
  const v = (state.publicVideos || [])[index];
  if (!v) return;
  state.selectedPublic = v;
  $('public-empty').classList.add('hidden');
  $('public-editor').classList.remove('hidden');
  $('pub-short-thumb').src = v.thumbnail_url || '';
  $('pub-short-title').textContent = v.title || 'Untitled Short';
  $('pub-short-stats').textContent = `👁 ${Number(v.views || 0).toLocaleString()} views • 👍 ${Number(v.likes || 0).toLocaleString()} likes • 💬 ${Number(v.comments || 0).toLocaleString()} comments`;
  $('pub-short-link').href = v.youtube_url;
  $('bp-title').value = v.title || '';
  $('bp-title-count').textContent = `${(v.title || '').length}/60`;
  $('bp-description').value = v.description || '';
  $('bp-tags').value = (v.tags || []).join(', ');
  $('bp-hashtags').value = '#shorts';
  $('bp-pinned').value = '';
  $('bp-score-card').classList.add('hidden');
  $('bp-feedback').classList.add('hidden');
  scrollToEditorOnMobile($('public-editor'));
};

function showAuthOverlay(needsSetup) {
  state.authNeedsSetup = needsSetup;
  $('auth-overlay').classList.remove('hidden');
  $('btn-logout').classList.add('hidden');
  $('auth-error').classList.add('hidden');
  if (needsSetup) {
    $('auth-title').textContent = 'Create Your Admin Account';
    $('auth-subtitle').textContent = 'First-time setup — lock your studio before hosting online.';
    $('btn-auth-submit').textContent = '✨ Create Account & Enter Studio';
    $('auth-password').setAttribute('autocomplete', 'new-password');
  } else {
    $('auth-title').textContent = 'Sign in to Yt Optimizer';
    $('auth-subtitle').textContent = 'Enter your credentials to access your studio.';
    $('btn-auth-submit').textContent = '🔐 Sign In';
    $('auth-password').setAttribute('autocomplete', 'current-password');
  }
}

async function enterStudio() {
  $('auth-overlay').classList.add('hidden');
  $('btn-logout').classList.remove('hidden');
  await loadOptions();
  updateScheduleBadge();
  // Auto-resume any running job (or reload last active job) on page refresh
  try {
    const jobs = await api('/api/jobs');
    const running = jobs.find((j) => j.status === 'running' || j.status === 'queued');
    if (running) {
      renderJobWorkspace(running);
      pollJob(running.id);
      toast(`Resumed running job: ${running.topic}`);
    } else {
      const savedId = localStorage.getItem('veoshorts_active_job');
      const lastJob = savedId ? jobs.find((j) => j.id === savedId) : null;
      if (lastJob) {
        renderJobWorkspace(lastJob);
      }
    }
  } catch (_) {}
  if (new URLSearchParams(window.location.search).get('youtube') === 'connected') {
    toast('YouTube channel connected!');
  }
}

(async function init() {
  $('pub-timezone').value = Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC';
  bindEvents();

  $('auth-form').onsubmit = async (e) => {
    e.preventDefault();
    $('auth-error').classList.add('hidden');
    $('btn-auth-submit').disabled = true;
    try {
      const fd = new FormData();
      fd.append('username', $('auth-username').value.trim());
      fd.append('password', $('auth-password').value);
      fd.append('remember_me', $('auth-remember').checked ? 'true' : 'false');
      const endpoint = state.authNeedsSetup ? '/api/auth/setup' : '/api/auth/login';
      await api(endpoint, { method: 'POST', body: fd });
      $('auth-password').value = '';
      toast(state.authNeedsSetup ? 'Admin account created!' : 'Welcome back!');
      await enterStudio();
    } catch (err) {
      $('auth-error').textContent = err.message;
      $('auth-error').classList.remove('hidden');
    } finally {
      $('btn-auth-submit').disabled = false;
    }
  };

  $('btn-logout').onclick = async () => {
    await fetch('/api/auth/logout', { method: 'POST', credentials: 'same-origin' });
    toast('Signed out.');
    showAuthOverlay(false);
  };

  const me = await api('/api/auth/me');
  if (me.authenticated) {
    await enterStudio();
  } else {
    showAuthOverlay(Boolean(me.needs_setup));
  }
})();
