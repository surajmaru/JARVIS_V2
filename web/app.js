import * as THREE from './vendor/three.module.min.js';
const $ = s => document.querySelector(s);
const calm = matchMedia('(prefers-reduced-motion: reduce)').matches;
const looks = {idle:['#6fd3ff',.12,.35,'Ready'], thinking:['#b48cff',.28,1.4,'Thinking'],
  acting:['#ffc46b',.22,2.2,'Working'], speaking:['#6dffc2',.1,1,'Speaking'], offline:['#ff6b81',.04,.1,'Disconnected, retrying']};
let state = 'offline', energy = 0;

// ---- orb ----
const renderer = new THREE.WebGLRenderer({antialias:true, alpha:true});
renderer.setPixelRatio(Math.min(devicePixelRatio, 1.5));
document.body.prepend(renderer.domElement);
const scene = new THREE.Scene(), cam = new THREE.PerspectiveCamera(45, 1, .1, 20);
cam.position.z = 6;
const u = {t:{value:0}, amp:{value:.1}, color:{value:new THREE.Color(looks.idle[0])}};
const orb = new THREE.Points(new THREE.IcosahedronGeometry(1.25, 26), new THREE.ShaderMaterial({
  uniforms:u, transparent:true, depthWrite:false, blending:THREE.AdditiveBlending,
  vertexShader:`uniform float t,amp; varying float v;
    void main(){ vec3 p=position;
      v=sin(p.x*3.+t*1.7)*sin(p.y*4.-t*1.3)*sin(p.z*3.5+t);
      vec4 m=modelViewMatrix*vec4(p*(1.+v*amp*2.),1.);
      gl_PointSize=11./-m.z; gl_Position=projectionMatrix*m; }`,
  fragmentShader:`uniform vec3 color; varying float v;
    void main(){ if(length(gl_PointCoord-.5)>.5) discard;
      gl_FragColor=vec4(color,.35+abs(v)*.6); }`}));
scene.add(orb);
const rings = [1.9, 2.15].map((r,i) => {
  const m = new THREE.Mesh(new THREE.TorusGeometry(r,.004,8,160),
    new THREE.MeshBasicMaterial({color:u.color.value, transparent:true, opacity:.35}));
  m.rotation.x = 1.2 + i*.5; scene.add(m); return m;
});
const fit = () => { renderer.setSize(innerWidth, innerHeight); cam.aspect = innerWidth/innerHeight;
  cam.position.z = Math.max(6, 4.6/cam.aspect); cam.updateProjectionMatrix(); };
addEventListener('resize', fit); fit();
const clock = new THREE.Clock();
renderer.setAnimationLoop(() => {
  const dt = Math.min(clock.getDelta(), .05), [color, amp, speed] = looks[state];
  energy *= .93; if(playing) energy = Math.max(energy, .02 + .05*Math.abs(Math.sin(clock.elapsedTime*9)));
  u.t.value += dt * (calm ? .15 : speed);
  u.amp.value += (amp + (calm ? 0 : energy) - u.amp.value) * .08;
  u.color.value.lerp(new THREE.Color(color), .05);
  rings.forEach((r,i) => { r.material.color.copy(u.color.value);
    if(!calm) r.rotation.y += dt*speed*(i ? -.4 : .6); });
  if(!calm) orb.rotation.y += dt*.15;
  renderer.render(scene, cam);
});

// ---- chat ----
let ws, bubble, speaking = false;
// ---- speech: one request per sentence, played in order ----
let held = '', started = false, warned = false, buffer = '', seq = 0, next = 0, player = null, playing = false;
const waiting = new Map();   // n -> {text, data}
function feed(token, final = false){
  if(!$('#talk').checked) return;
  buffer += token;
  let m;
  while((m = buffer.match(/^[\s\S]*?(?:[.!?।](?=\s)|\n)/))){
    held += m[0]; buffer = buffer.slice(m[0].length);
    if(held.trim().length >= (started ? 110 : 30)){ queue(held); held = ''; started = true; }
  }
  if(final){ queue(held + buffer); held = buffer = ''; started = false; }
}
function queue(raw){
  const text = raw.replace(/```|[*_#`]|https?:\/\/\S+/g, '').trim();
  if(!/[\p{L}\p{N}]/u.test(text)) return;
  speaking = true;
  const voice = $('#voice').value;
  waiting.set(seq, {text, voice}); send({type:'tts', n:seq++, text, voice});
}
const audio = new AudioContext();
for(const ev of ['pointerdown','keydown']) addEventListener(ev, () => audio.resume());
async function clip(data, done){
  try{
    if(audio.state !== 'running') await Promise.race([audio.resume(), new Promise(r => setTimeout(r, 400))]);
    if(audio.state !== 'running'){   // the browser wants one click before it lets a page make sound
      if(!clip.warned){ clip.warned = true; add(log, 'Click anywhere on the page once so I can speak.'); }
      return done();
    }
    const buf = await audio.decodeAudioData(Uint8Array.from(atob(data), c => c.charCodeAt(0)).buffer);
    const d = buf.getChannelData(0); let a = 0, b = d.length - 1;
    while(a < b && Math.abs(d[a]) < .01) a++;
    while(b > a && Math.abs(d[b]) < .01) b--;
    const from = Math.max(0, a / buf.sampleRate - .02), to = b / buf.sampleRate + .12;
    const node = audio.createBufferSource(); node.buffer = buf; node.connect(audio.destination);
    node.onended = done; player = node; node.start(0, from, to - from);
  }catch(e){ done(); }
}
function playNext(){
  const item = waiting.get(next);
  if(playing || !item || item.data === undefined) return;
  playing = true; setState('speaking');
  const done = () => { if(item !== waiting.get(next)) return;
    waiting.delete(next++); playing = false;
    if(!waiting.size && held.trim()){ queue(held); held = ''; }   // never leave text waiting
    if(!waiting.size){ speaking = false; if(state === 'speaking') setState('idle'); }
    playNext(); };
  if(item.data){
    const generation = item;
    clip(item.data, () => { if(waiting.get(next) === generation) done(); });
  } else {   // offline: use an installed Windows voice
    const u = new SpeechSynthesisUtterance(item.text);
    const language = item.voice?.slice(0, 2).toLowerCase() ||
      (/[\u0900-\u097F]/.test(item.text) ? 'hi' : 'en');
    u.lang = item.voice?.slice(0, 5) || (language === 'hi' ? 'hi-IN' : 'en-IN');
    const voices = speechSynthesis.getVoices();
    u.voice = voices.find(v => v.localService && v.lang?.toLowerCase().startsWith(language)) ||
      voices.find(v => v.lang?.toLowerCase().startsWith(language)) ||
      voices.find(v => v.localService) || null;
    u.onend = u.onerror = done;
    speechSynthesis.speak(u);
  }
}
function hush(){
  waiting.clear(); buffer = held = ''; started = false; next = seq; playing = false; speaking = false;
  if(player){ try{ player.stop(); }catch(e){} }
  speechSynthesis.cancel();
  if(state === 'speaking') setState('idle');
}
const log = $('#log');
function renderChat(list, note){   // each model's own remembered conversation
  log.replaceChildren(); bubble = null;
  if(!list.length) add(log, 'Hey Suraj. What are we doing?');
  for(const m of list) add(log, m.content, m.role === 'user' ? 'you' : '');
  if(note) add(log, note);
  log.scrollTop = log.scrollHeight;
}
const add = (box, text, cls='') => { const p = document.createElement('p'); p.textContent = text;
  p.className = cls; box.append(p); box.scrollTop = box.scrollHeight; return p; };
const setState = s => { state = s; $('#state').textContent = looks[s][3];
  document.documentElement.style.setProperty('--glow', looks[s][0]); };
const send = m => { if(ws.readyState !== 1) return false; ws.send(JSON.stringify(m)); return true; };

function connect(){
  ws = new WebSocket(`ws://${location.host}/ws`);
  ws.onopen = () => { setState('idle'); send({type:'mics'});
    if(autoOn){ setAutoUi(false); add(log, 'Connection restarted, so always-listening is off.'); } };
  ws.onclose = () => { setState('offline'); setTimeout(connect, 2000); };
  ws.onmessage = e => {
    const m = JSON.parse(e.data);
    if(m.type === 'token'){ bubble ??= add(log, ''); bubble.textContent += m.value;
      energy = .08; if(!m.silent) feed(m.value); log.scrollTop = log.scrollHeight; }
    if(m.type === 'chat'){ hush(); renderChat(m.value, m.note); }
    if(m.type === 'reset'){ hush(); if(bubble) bubble.textContent = ''; }
    if(m.type === 'state'){ setState(m.value); if(m.value === 'idle'){ feed('', true); bubble = null; if(speaking && playing) setState('speaking'); } }
    if(m.type === 'models'){ $('#model').replaceChildren(...m.value.map(n => new Option(n.replace(/^huihui_ai\//, '').replace('qwen3-abliterated:', 'qwen3-abl:'), n, false, n === m.current || n === m.current + ':latest'))); }
    if(m.type === 'audio' && waiting.has(m.n)){ if(m.error && !warned){ warned = true; add(log, 'Neural voice failed, using the Windows voice: ' + m.error); } waiting.get(m.n).data = m.data; playNext(); }
    if(m.type === 'mic_state' && autoOn){
      if(m.value === 'error'){ setAutoUi(false); add(log, `Mic problem: ${m.detail}. Try /mics to pick another microphone.`); }
      else micUi('auto', m.value === 'thinking' ? 'Understanding…' : 'Always listening');
    } else if(m.type === 'mic_state'){
      const say = {listening:'Listening… tap to send', thinking:'Understanding…', idle:'Tap the mic to talk',
        none:'Didn’t catch that. Tap and try again.', error:'Mic problem: ' + (m.detail || '')}[m.value];
      micUi(m.value === 'listening' || m.value === 'thinking' ? m.value : 'idle', say);
      if(m.value === 'error') add(log, `Mic problem: ${m.detail}. Try /mics to pick another microphone.`);
    }
    if(m.type === 'level'){ energy = Math.max(energy, m.value * .35); $('#mlevel').value = m.value; }
    if(m.type === 'heard'){ $('#heard').textContent = `Heard: ${m.value}`; ask(m.value); }
    if(m.type === 'mics'){ mics.list = m.value; mics.current = m.current; }
    if(m.type === 'action') add($('#acts'), m.result);
    if(m.type === 'error') add(log, m.value);
    if(m.type === 'stats') $('#stats').innerHTML = Object.entries(m.value).filter(([,v]) => v !== null)
      .map(([k,v]) => `<div class="stat"><span>${k}</span><span>${Math.round(v)}%</span></div><meter max="100" value="${v}"></meter>`).join('');
    if(m.type === 'confirm'){
      const p = add(log, `${m.label} `);
      if(m.say) feed(m.say, true);
      for(const [label, yes] of [['Confirm',true],['Cancel',false]]){
        const b = document.createElement('button'); b.textContent = label;
        b.onclick = () => { send({type:'confirm', id:m.id, yes}); p.textContent = `${label}: ${m.label}`; };
        p.append(b);
      }
    }
  };
}
const ask = v => { if(v && send({type:'ask', value:v})){ hush(); add(log, v, 'you'); bubble = null; return true; } };
let listening = false;
const mics = {list: [], current: null};
function micUi(state, text){
  listening = state === 'listening';
  $('#mic').setAttribute('aria-pressed', listening || state === 'auto');
  $('#mic').dataset.state = state;
  $('#mic').disabled = state === 'auto';
  $('#wakeinfo').textContent = text;
  $('#q').placeholder = listening ? 'Listening… tap the mic when you are done'
    : state === 'auto' ? 'Always listening. Just talk, or type here' : 'Type, or tap the mic to talk';
  if(!listening && state !== 'auto') $('#mlevel').value = 0;
}
let autoOn = false, lastBusy = false;
function setAutoUi(on){ autoOn = on; $('#auto').checked = on;
  micUi(on ? 'auto' : 'idle', on ? 'Always listening' : 'Tap the mic to talk'); }
function setAuto(on){
  if(on){ if(listening) setMic(false, true); hush(); send({type:'stop'}); }
  if(!send({type:'auto', on})){ setAutoUi(false); return; }
  setAutoUi(on);
}
$('#auto').onchange = () => setAuto($('#auto').checked);
// hands-free must not listen while JARVIS is thinking or talking, or it would hear itself
setInterval(() => {
  const busy = autoOn && (speaking || ['thinking', 'acting', 'speaking'].includes(state));
  if(busy !== lastBusy){ lastBusy = busy; send({type:'busy', on: busy}); }
}, 150);
function setMic(on, cancel = false){
  if(autoOn) return;
  if(on){ hush(); send({type:'stop'}); }
  if(send({type:'mic', on, cancel})) micUi(on ? 'listening' : cancel ? 'idle' : 'thinking',
    on ? 'Listening… tap to send' : cancel ? 'Tap the mic to talk' : 'Understanding…');
}
$('#mic').onclick = () => setMic(!listening);
const HELP = `Type, or tap the mic (or press Space) and talk. Examples:
open chrome, play lofi on youtube, volume down, brightness 40
turn on light, screenshot, system info, lock my pc, shutdown
new tab, minimize chrome, type hello, whatsapp name message
search for drone rules, pull out the latest trailer from the web
sing Sorry by Justin Bieber (opens the official recording on YouTube)
close this current window
what's on my screen (one-time, local screen description)
open Brave, File Explorer, Task Manager, or Settings
create a file called notes and write a poem about drones
read it, add milk and eggs, rename it to shopping, run it, delete it

/mic  tap to talk (Space or Ctrl+M)
/mics  list microphones, /mic 2 to pick one
/auto  always listening on or off (needs internet)
/forget  clear this model's memory
/stop  stop talking (Esc)
/speak  spoken replies on or off
/voice  list voices, /voice 2 to pick
/model  list models, /model 2 to pick
/test  hear the voice`;
const note = t => add(log, t);
function slash(v){
  const [cmd, n] = v.toLowerCase().split(/\s+/);
  const toggle = (id, name) => { const box = $(id); box.checked = !box.checked; note(`${name} ${box.checked ? 'on' : 'off'}`); };
  const pick = (id, name) => { const box = $(id), list = [...box.options];
    if(list[n-1]){ box.selectedIndex = n-1; box.dispatchEvent(new Event('change')); note(`${name}: ${list[n-1].text}`); }
    else note(list.map((o,i) => `${i+1}. ${o.text}${o.selected ? '  (current)' : ''}`).join('\n') + `\n\nPick with ${cmd} <number>`); };
  if(cmd === '/mic' && n){ const d = mics.list.find(([i]) => String(i) === n);
    if(d){ send({type:'device', value:d[0]}); mics.current = d[0]; note(`Microphone: ${d[1]}`); } else note('No such microphone. Try /mics'); }
  else if(cmd === '/mic') $('#mic').click();
  else if(cmd === '/mics'){ send({type:'mics'});
    setTimeout(() => note(mics.list.map(([i, name]) => `${i}. ${name}${i === mics.current ? '  (current)' : ''}`).join('\n') + '\n\nPick with /mic <number>'), 400); }
  else if(cmd === '/stop') $('#stop').click();
  else if(cmd === '/speak'){ hush(); toggle('#talk', 'Spoken replies'); }
  else if(cmd === '/voice') pick('#voice', 'Voice');
  else if(cmd === '/model') pick('#model', 'Model');
  else if(cmd === '/auto'){ $('#auto').checked = !$('#auto').checked; $('#auto').dispatchEvent(new Event('change')); }
  else if(cmd === '/forget') send({type:'forget'});
  else if(cmd === '/test') $('#try').click();
  else note(HELP);
}
addEventListener('keydown', e => {
  if(e.key === 'Escape'){ $('#stop').click(); if(listening) setMic(false, true); }
  if(e.ctrlKey && e.key.toLowerCase() === 'm'){ e.preventDefault(); $('#mic').click(); }
  if(e.code === 'Space' && !e.repeat && !autoOn && (document.activeElement === document.body || (document.activeElement === $('#q') && !$('#q').value))){
    e.preventDefault(); $('#mic').click(); }
});
$('#talk').addEventListener('change', () => { if(!$('#talk').checked) hush(); });
$('#model').onchange = e => { send({type:'model', value:e.target.value}); add(log, `Switched to ${e.target.value}`); };
$('#try').onclick = () => { hush(); warned = false; const on = $('#talk').checked; $('#talk').checked = true;
  feed('Hey Suraj, कैसे हो? This is how I sound.', true); $('#talk').checked = on; };
connect();
$('form').onsubmit = e => { e.preventDefault(); const v = $('#q').value.trim();
  if(/^\/|^(help|what can you do)\??$/i.test(v)){ slash(v); $('#q').value = ''; }
  else if(ask(v)) $('#q').value = ''; };
$('#stop').onclick = () => { hush(); send({type:'stop'}); bubble = null; };
