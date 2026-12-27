(() => {
  document.documentElement.classList.add('js');
  const calm = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const wait = ms => new Promise(r => setTimeout(r, ms));

  // Copy buttons
  document.querySelectorAll('.cmd').forEach(box => {
    const button = box.querySelector('button');
    if (!button) return;
    button.hidden = false;
    button.addEventListener('click', async () => {
      try {
        await navigator.clipboard.writeText(box.querySelector('pre').innerText.trim());
        button.textContent = 'Copied';
      } catch { button.textContent = 'Press Ctrl+C'; getSelection().selectAllChildren(box.querySelector('pre')); }
      setTimeout(() => { button.textContent = 'Copy'; }, 1800);
    });
  });

  // App tour tabs
  const tabs = [...document.querySelectorAll('[role=tab]')];
  const select = (tab, focus) => {
    tabs.forEach(t => {
      const on = t === tab;
      t.setAttribute('aria-selected', on);
      t.tabIndex = on ? 0 : -1;
      document.getElementById(t.getAttribute('aria-controls')).hidden = !on;
    });
    if (focus) tab.focus();
  };
  tabs.forEach((tab, i) => {
    tab.addEventListener('click', () => select(tab));
    tab.addEventListener('keydown', e => {
      const step = { ArrowDown: 1, ArrowRight: 1, ArrowUp: -1, ArrowLeft: -1 }[e.key];
      if (!step) return;
      e.preventDefault();
      select(tabs[(i + step + tabs.length) % tabs.length], true);
    });
  });
  if (tabs.length) select(tabs[0]);

  // Hero preview (simulated: this page never opens a microphone)
  const stage = document.querySelector('.stage');
  if (!stage) return;
  const text = stage.querySelector('[data-text]');
  const state = stage.querySelector('[data-state]');
  const time = stage.querySelector('[data-time]');
  const keys = stage.querySelector('.keys');
  const lines = [
    text.textContent,
    'Reply to Priya: yes, Thursday at ten works. I will bring the draft and the two open questions.',
    'Idea for the talk: start with the live demo, then explain why the audio never has to leave the laptop.'
  ];
  let turn = 0, busy = false;
  async function play() {
    if (busy) return;
    busy = true;
    const line = lines[turn++ % lines.length];
    keys.classList.add('down');
    await wait(180);
    keys.classList.remove('down');
    text.textContent = '';
    state.textContent = 'Listening';
    stage.classList.add('live', 'listening');
    for (let s = 0; s < 3; s++) { time.textContent = `0:0${s}`; await wait(calm ? 200 : 800); }
    stage.classList.remove('listening');
    state.textContent = 'Transcribing on this computer';
    await wait(650);
    // The app pastes finished text; it does not stream word by word.
    text.textContent = line;
    state.textContent = 'Copied to the clipboard';
    await wait(500);
    stage.classList.remove('live');
    busy = false;
  }
  keys.addEventListener('click', play);
  addEventListener('keydown', e => {
    if (e.ctrlKey && e.altKey && e.code === 'KeyV') { e.preventDefault(); play(); }
  });
  if (!calm) setTimeout(play, 1400);
})();
