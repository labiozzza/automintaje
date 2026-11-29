// Photo Director is additive: only approved results become ordinary montageOverlays.
let aiPhotoFiles = [];
let aiPhotoBusy = false;
const AI_PHOTO_DEFAULT_MODEL = 'openrouter/openai/gpt-6-luna';

async function loadAiPhotoModels() {
  const select = document.getElementById('aiPhotoModel');
  try {
    const response = await fetch('/api/ai/models', {cache:'no-store'});
    const data = await response.json();
    if (!response.ok || !Array.isArray(data.models)) throw new Error('Список моделей недоступен');
    const available = new Set(data.models);
    if (!available.has(AI_PHOTO_DEFAULT_MODEL)) {
      aiPhotoStatus(`GPT-6 Luna (${AI_PHOTO_DEFAULT_MODEL}) сейчас недоступна. Выберите доступную мультимодальную модель.`);
    }
    for (const model of data.models) {
      if ([...select.options].some(option => option.value === model)) continue;
      const option = document.createElement('option');
      option.value = model;
      option.textContent = model;
      select.appendChild(option);
    }
    select.value = available.has(AI_PHOTO_DEFAULT_MODEL) ? AI_PHOTO_DEFAULT_MODEL : '';
    select.dataset.loaded = '1';
  } catch (error) {
    aiPhotoStatus(`Не удалось проверить модели OpenCode: ${error.message}. GPT-6 Luna не будет заменена автоматически.`);
  }
}

function addAiPhotoFiles(fileList) {
  const remaining = Math.max(0, 12 - aiPhotoFiles.length);
  const accepted = [...fileList].filter(file => /^image\/(png|jpeg|webp)$/.test(file.type)).slice(0, remaining);
  aiPhotoFiles.push(...accepted);
  document.getElementById('aiPhotoUpload').value = '';
  const note = document.getElementById('aiPhotoStatus');
  note.textContent = `${aiPhotoFiles.length} фото для ИИ. После расстановки их можно менять на обычном таймлайне.`;
  document.getElementById('aiPhotoList').textContent = aiPhotoFiles.map(file => file.name).join(' · ');
}

function clearAiPhotoFiles() {
  aiPhotoFiles = [];
  document.getElementById('aiPhotoList').textContent = '';
  document.getElementById('aiPhotoStatus').textContent = 'Фотографии не выбраны';
}

function aiPhotoStatus(message) {
  document.getElementById('aiPhotoStatus').textContent = message;
}

async function parsePhotoPlanResponse(response) {
  const responseText = await response.text();
  let payload;
  try {
    payload = JSON.parse(responseText);
  } catch {
    if (!response.ok) throw new Error(`HTTP ${response.status} (ответ сервера не JSON)`);
    throw new Error('Сервер вернул некорректный JSON');
  }
  if (!response.ok) {
    throw new Error(typeof payload?.detail === 'string' ? payload.detail : `HTTP ${response.status}`);
  }
  if (!payload || typeof payload !== 'object' || Array.isArray(payload)) {
    throw new Error('Сервер вернул некорректный JSON');
  }
  return payload;
}

function waitForVideoEvent(video, eventName, timeoutMs) {
  return new Promise((resolve, reject) => {
    let timeout;
    const done = () => { clearTimeout(timeout); video.removeEventListener(eventName, done); resolve(); };
    timeout = setTimeout(() => { video.removeEventListener(eventName, done); reject(new Error('Не удалось прочитать кадры видео')); }, timeoutMs);
    video.addEventListener(eventName, done, {once: true});
  });
}

async function aiPhotoReferenceFrames(video) {
  if (video.readyState < 1) await waitForVideoEvent(video, 'loadedmetadata', 10000);
  const duration = Number(video.duration);
  if (!(duration > 0) || !video.videoWidth || !video.videoHeight) {
    throw new Error('Сначала загрузите видео для предпросмотра');
  }
  const initial = video.currentTime;
  const wasPlaying = !video.paused;
  video.pause();
  const frames = [];
  const canvas = document.createElement('canvas');
  const size = Math.min(520 / video.videoWidth, 700 / video.videoHeight, 1);
  canvas.width = Math.max(1, Math.round(video.videoWidth * size));
  canvas.height = Math.max(1, Math.round(video.videoHeight * size));
  const ctx = canvas.getContext('2d');
  if (!ctx) throw new Error('Не удалось создать видеокадр');
  try {
    for (const ratio of [0.17, 0.50, 0.83]) {
      const target = Math.min(Math.max(0, duration - .08), duration * ratio);
      if (Math.abs(video.currentTime - target) > .025) {
        const seeked = waitForVideoEvent(video, 'seeked', 10000);
        video.currentTime = target;
        await seeked;
      }
      ctx.drawImage(video, 0, 0, canvas.width, canvas.height);
      const blob = await new Promise((resolve, reject) =>
        canvas.toBlob(result => result ? resolve(result) : reject(new Error('Не удалось сохранить видеокадр')), 'image/jpeg', .82));
      frames.push(blob);
    }
    return {frames, duration, width: video.videoWidth, height: video.videoHeight};
  } finally {
    if (Math.abs(video.currentTime - initial) > .025) {
      const restored = waitForVideoEvent(video, 'seeked', 10000).catch(() => {});
      video.currentTime = initial;
      await restored;
    }
    if (wasPlaying) video.play().catch(() => {});
    renderOverlayPreview();
  }
}

async function runAiPhotoDirector() {
  if (aiPhotoBusy) return;
  if (!aiPhotoFiles.length) { aiPhotoStatus('Выберите фотографии для ИИ'); return; }
  const trimEnabled = !!document.getElementById('silenceTrimEnabled')?.checked;
  if (trimEnabled) {
    if (silenceSettingsTimer) {
      clearTimeout(silenceSettingsTimer);
      silenceSettingsTimer = null;
      refreshSilenceCutsFromSettings();
    }
    if (!silenceAnalysisId || !silenceAnalysis
        || Date.now() >= Number(silenceAnalysis.expires_at_ms || 0)) {
      aiPhotoStatus('Сначала запустите анализ тишины для этого видео. Результат расстановки будет учтён после удаления пауз.');
      return;
    }
  }
  const video = document.getElementById('projectPreviewVideo');
  const existing = montageOverlays.filter(item => item.aiGenerated);
  if (existing.length && !confirm('Заменить предыдущие ИИ-вставки? Их ручные правки будут утрачены. Остальные фото останутся без изменений.')) return;
  const button = document.getElementById('aiPhotoGenerateBtn');
  aiPhotoBusy = true;
  button.disabled = true;
  try {
    aiPhotoStatus('Извлекаю кадры исходника для модели…');
    const sampled = await aiPhotoReferenceFrames(video);
    const data = new FormData();
    aiPhotoFiles.forEach(file => data.append('photos', file, file.name));
    sampled.frames.forEach((blob, i) => data.append('frames', blob, `frame_${i}.jpg`));
    data.append('segments_json', JSON.stringify(window.__lastSegs || []));
    const srt = document.getElementById('montageSrtInput')?.files?.[0];
    if (srt) data.append('srt_text', await srt.text());
    if ((!window.__lastSegs || !window.__lastSegs.length) && transcriptJobId) {
      const res = await fetch(`/api/result/${encodeURIComponent(transcriptJobId)}`);
      if (res.ok) data.set('segments_json', JSON.stringify((await res.json()).segments || []));
    }
    data.append('duration', String(sampled.duration));
    data.append('video_width', String(sampled.width));
    data.append('video_height', String(sampled.height));
    if (trimEnabled) {
      data.append('silence_analysis_id', silenceAnalysisId);
      data.append('silence_cuts_json', JSON.stringify(silenceCuts.map(cut => ({
        cut_id:cut.cut_id,
        start_ms:Math.round(cut.start_ms),
        end_ms:Math.round(cut.end_ms),
        origin:cut.origin,
      }))));
    }
    const chosenModel = document.getElementById('aiPhotoModel')?.value || AI_PHOTO_DEFAULT_MODEL;
    data.append('model', chosenModel);
    aiPhotoStatus(`Анализирую смысл и композицию: ${chosenModel}…`);
    const res = await fetch('/api/montage/photo-plan', {method:'POST', body:data});
    const payload = await parsePhotoPlanResponse(res);
    const inserts = payload.inserts || [];
    if (!inserts.length) { aiPhotoStatus('ИИ не нашёл подходящих по смыслу фото. Таймлайн не изменён.'); return; }
    const manual = montageOverlays.filter(item => !item.aiGenerated);
    if (manual.length + inserts.length > 20) throw new Error(`На таймлайне останется больше 20 вставок (${manual.length} + ${inserts.length}). Удалите лишние.`);
    const generated = inserts.map(insert => {
      const file = aiPhotoFiles[insert.photo_index];
      if (!file) throw new Error('ИИ вернул неизвестную фотографию');
      const imageUrl = URL.createObjectURL(file);
      return {
        uid:`ai-photo-${Date.now().toString(36)}-${++overlaySequence}`,
        aiGenerated:true, kind:'image', file, imageUrl, name:file.name,
        start:insert.start, end:insert.end,
        x:insert.normal.x, y:insert.normal.y, size:insert.normal.size,
        mirror_layout:{...insert.mirrored}, reason:insert.reason || '',
        transition:insert.transition || {in:{type:'none',duration:.35},out:{type:'none',duration:.35}},
        z_index:0, fps:1, frames:[imageUrl],
      };
    });
    existing.forEach(overlay => { if (overlay.imageUrl) URL.revokeObjectURL(overlay.imageUrl); });
    montageOverlays = [...manual, ...generated].sort((a,b) => a.start-b.start);
    montageOverlays.forEach((item,index) => item.z_index=index);
    selectedOverlayUid = generated[0].uid;
    video.currentTime = Math.min(sampled.duration - .05, generated[0].start);
    renderOverlayEditor();
    scheduleOverlayDraftSave();
    aiPhotoStatus(`Добавлено ${generated.length} редактируемых фото-вставок. Модель: ${payload.model}.`);
  } catch (error) {
    aiPhotoStatus(`Ошибка: ${error.message}`);
  } finally {
    aiPhotoBusy = false;
    button.disabled = false;
  }
}

loadAiPhotoModels();
