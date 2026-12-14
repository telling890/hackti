/* HACKTI · 网页版红蓝对抗
 * 启动选边 → 终端对局 → 结算。世界与命令在 range.js，AI 在 duel.js。
 */
(function () {
  'use strict';

  // 旧版网页曾经注册过 Service Worker；先清掉 /hackti/ 作用域的缓存，避免打开还是旧游戏。
  try {
    if ('serviceWorker' in navigator) {
      navigator.serviceWorker.getRegistrations().then((items) => {
        items.forEach((item) => {
          if (String(item.scope || '').includes('/hackti/')) item.unregister();
        });
      }).catch(() => {});
    }
    if (window.caches) {
      caches.keys().then((keys) => {
        keys.filter((key) => String(key).startsWith('hackti')).forEach((key) => caches.delete(key));
      }).catch(() => {});
    }
  } catch (error) {
    // 隐私模式 / file:// 下忽略
  }

  const ZDD = window.ZDD;
  const screenEl = document.getElementById('term-screen');
  const formEl = document.getElementById('term-form');
  const inputEl = document.getElementById('term-input');
  const promptEl = document.getElementById('term-prompt');
  const hintEl = document.getElementById('term-hint');
  const hudEl = document.getElementById('hud');
  const topStatusEl = document.getElementById('top-status');

  const APP_COMMANDS = {
    tutorial: '红队 / 蓝队教学',
    guide: '详细手册：终端 / 红队 / 蓝队 / FAQ',
    red: '选红队：14 回合内拿两个 flag',
    blue: '选蓝队：守住 14 回合',
    status: '看对局状态',
    map: '看目标网络',
    help: '看命令',
    rematch: '重开同一阵营',
    switch: '回选边',
    abort: '结束对局',
    clear: '清屏',
    quit: '退出',
  };

  function esc(value) {
    return String(value === undefined || value === null ? '' : value)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  }

  class App {
    constructor() {
      this.state = 'boot';
      this.duel = null;
      this.lesson = null;
      this.guidePage = 0;
      this.career = new ZDD.Career();
      this.difficulty = 'normal';
      this.lastDelta = 0;
      this.recorded = false;
      this.history = [];
      this.historyIndex = 0;
      this.draft = '';
      this.bind();
      this.boot();
    }

    bind() {
      formEl.addEventListener('submit', (event) => {
        event.preventDefault();
        this.submit(inputEl.value);
        inputEl.value = '';
      });
      inputEl.addEventListener('keydown', (event) => this.onKey(event));
      inputEl.addEventListener('input', () => {
        this.historyIndex = this.history.length;
        this.updateHint();
      });
      document.querySelector('.terminal').addEventListener('click', () => inputEl.focus());
    }

    print(text, style) {
      const row = document.createElement('div');
      row.className = 'term-line';
      const span = document.createElement('span');
      span.className = style || 'out';
      span.textContent = String(text === undefined || text === null ? '' : text);
      row.appendChild(span);
      screenEl.appendChild(row);
      while (screenEl.children.length > 700) screenEl.removeChild(screenEl.firstChild);
      screenEl.scrollTop = screenEl.scrollHeight;
    }

    echo(prompt, command) {
      const row = document.createElement('div');
      row.className = 'term-line';
      const span = document.createElement('span');
      span.className = 'cmd';
      span.textContent = `${prompt} ${command}`;
      row.appendChild(span);
      screenEl.appendChild(row);
      screenEl.scrollTop = screenEl.scrollHeight;
    }

    clear() {
      screenEl.innerHTML = '';
    }

    printLines(lines) {
      for (const item of lines) {
        if (item.style === 'clear') {
          this.clear();
          continue;
        }
        this.print(item.text, item.style);
      }
    }

    // ----------------------------------------------------------------
    boot() {
      this.state = 'boot';
      this.duel = null;
      this.clear();
      this.print(' _   _    _    ____ _  _______ ___');
      this.print('| | | |  / \\  / ___| |/ /_   _|_ _|');
      this.print('| |_| | / _ \\| |   | \' /  | |  | |');
      this.print('|  _  |/ ___ \\ |___| . \\  | |  | |');
      this.print('|_| |_/_/   \\_\\____|_|\\_\\ |_| |___|', 'head');
      this.print('');
      this.print('HACKTI // DUEL', 'head');
      this.print('红蓝对抗 · 同一张网络 · 你 vs AI', 'dim');
      this.print('本地模拟 · 不连接真实主机 · 目标与账号均为虚构', 'hint');
      this.print(`OPERATOR：${this.career.summary()}`, 'dim');
      this.print(`当前难度：${this.difficulty}（输入 difficulty easy|normal|hard 切换）`, 'hint');
      this.print('');
      this.print('RED   14 回合内拿齐 WEB-01 / DB-01 两个 flag', 'out');
      this.print('BLUE  守住 14 回合，别让红队拿齐两个 flag', 'out');
      this.print('');
      this.print('第一次玩：输入 tutorial，跟着步骤走。', 'hint');
      this.print('想看完整说明：输入 guide，翻页看红队/蓝队/FAQ。', 'hint');
      this.print('直接开始：red 或 blue；help 看命令；quit 退出。', 'hint');
      this.update();
      inputEl.focus();
    }

    start(side, difficulty) {
      this.lesson = null;
      if (['easy', 'normal', 'hard'].includes(difficulty)) this.difficulty = difficulty;
      this.duel = new ZDD.Duel(side, this.difficulty);
      this.recorded = false;
      this.state = 'duel';
      this.clear();
      const s = side === 'blue' ? 'blue' : 'red';
      this.print(`SIDE ${s.toUpperCase()} // ${s === 'red' ? 'RED TEAM' : 'BLUE TEAM'} · ${this.difficulty.toUpperCase()}`, 'head');
      this.print('');
      if (s === 'red') {
        this.print('目标：14 回合内拿到两个 flag。');
        this.print('  · WEB-01 /var/www/html/flag.txt', 'dim');
        this.print('  · DB-01 / prod.secrets', 'dim');
        this.print('');
        this.print('蓝队 AI 会封 IP、打上传补丁、重置口令、杀 shell、回收数据库账号。', 'warn');
        this.print('被封锁时用 proxy rotate 换出口；nmap 起步。', 'hint');
      } else {
        this.print('目标：守住 14 回合，别让红队拿齐两个 flag。');
        this.print('  · alerts 看告警；trace 看证据并推进溯源', 'dim');
        this.print('  · iptables 封 IP；reset ssh / reset db 换口令', 'dim');
        this.print('  · patch upload 修上传；edr kill 杀 shell；waf block 拦路径', 'dim');
        this.print('');
        this.print('红队 AI 会侦察、爆破、SSH、读 flag、查库。', 'warn');
        this.print('注意：封 IP 之后红队会换出口，别只靠一招。', 'hint');
      }
      this.print('');
      this.print(`对局 ${this.duel.maxRounds} 回合，help 看命令；abort 退出。`, 'hint');
      this.update();
    }

    startTutorial(side) {
      this.lesson = new ZDD.Tutorial(side);
      this.state = 'tutorial';
      this.clear();
      this.printLines(this.lesson.intro());
      this.update();
    }

    startGuide(page) {
      const pages = ZDD.MANUAL_PAGES || [];
      this.guidePage = Math.max(0, Math.min(pages.length - 1, Number(page) || 0));
      this.state = 'guide';
      this.clear();
      this.printLines(this.guideLines());
      this.update();
    }

    guideLines() {
      const pages = ZDD.MANUAL_PAGES || [];
      const page = pages[this.guidePage];
      const out = [
        { text: `GUIDE ${this.guidePage + 1}/${pages.length} · ${page.title}`, style: 'head' },
        { text: '', style: 'out' },
      ];
      for (const row of page.body) {
        if (row.startsWith('## ')) out.push({ text: row.slice(3), style: 'head' });
        else if (row.startsWith('# ')) out.push({ text: row.slice(2), style: 'head' });
        else if (row.startsWith('- ')) out.push({ text: row, style: 'dim' });
        else out.push({ text: row, style: 'out' });
      }
      out.push({ text: '', style: 'out' });
      out.push({ text: 'next / prev 翻页；guide <n> 跳页；abort 退出手册。', style: 'hint' });
      return out;
    }

    finish() {
      const d = this.duel;
      if (!d || !d.winner) return;
      this.state = 'end';
      if (!this.recorded) {
        this.lastDelta = this.career.record(d.winner === d.side, d.difficulty);
        this.recorded = true;
      }
      this.print('');
      this.print(`MATCH OVER · ${d.winnerLabel()} · ${d.statusNote}`, d.winner === d.side ? 'ok' : 'warn');
      this.print(`生涯：${this.career.summary()}（本局 ${this.lastDelta >= 0 ? '+' : ''}${this.lastDelta} 分）`, this.lastDelta >= 0 ? 'ok' : 'warn');
      this.print('rematch 重开 / switch 换边 / quit 退出', 'hint');
      this.update();
    }

    // ----------------------------------------------------------------
    submit(raw) {
      const command = String(raw === undefined || raw === null ? '' : raw).trim();
      if (!command) return;
      this.history.push(command);
      if (this.history.length > 200) this.history.shift();
      this.historyIndex = this.history.length;
      this.draft = '';
      if (this.state === 'boot') this.submitBoot(command);
      else if (this.state === 'tutorial') this.submitTutorial(command);
      else if (this.state === 'tutorial_end') this.submitTutorialEnd(command);
      else if (this.state === 'guide') this.submitGuide(command);
      else if (this.state === 'end') this.submitEnd(command);
      else this.submitDuel(command);
    }

    submitBoot(command) {
      this.echo('hackti>', command);
      const [name, arg] = command.split(/\s+/);
      if (name === 'red' || name === 'blue') {
        this.start(name, arg);
        return;
      }
      if (name === 'difficulty') {
        if (['easy', 'normal', 'hard'].includes(arg)) {
          this.difficulty = arg;
          this.print(`难度已设为 ${arg}。`, 'ok');
        } else {
          this.print('用法：difficulty easy|normal|hard', 'hint');
        }
        this.update();
        return;
      }
      if (name === 'profile' || name === 'record') {
        this.printProfile();
        return;
      }
      if (name === 'tutorial') {
        const arg = command.split(/\s+/)[1];
        if (arg === 'red' || arg === 'blue') this.startTutorial(arg);
        else this.print('教程有两种：tutorial red（红队）/ tutorial blue（蓝队）', 'hint');
        return;
      }
      if (name === 'guide' || name === 'manual') {
        const arg = command.split(/\s+/)[1];
        this.startGuide(arg && /^\d+$/.test(arg) ? Number(arg) - 1 : 0);
        return;
      }
      if (name === 'quit' || name === 'exit') {
        this.print('这个页面可以关掉了。', 'dim');
        return;
      }
      if (name === 'help' || name === '?') {
        for (const [key, desc] of Object.entries(APP_COMMANDS)) this.print(`  ${key.padEnd(10)} ${desc}`, 'dim');
        return;
      }
      if (name === 'clear') {
        this.clear();
        return;
      }
      this.print(`hackti: command not found: ${name}`, 'err');
      this.print('可用：tutorial / guide / red / blue / difficulty / profile / help / quit', 'hint');
    }

    printProfile() {
      this.print('OPERATOR PROFILE', 'head');
      this.print(`  段位：${this.career.rank} · ${this.career.points} pts`, 'ok');
      this.print(`  战绩：${this.career.wins}W / ${this.career.losses}L · 连胜 ${this.career.streak}（最佳 ${this.career.bestStreak}）`, 'dim');
      const next = this.career.nextRank;
      if (next) this.print(`  下一段位：${next[0]}（还差 ${next[1]} 分）`, 'hint');
    }

    submitGuide(command) {
      this.echo('guide>', command);
      const [name, arg] = command.split(/\s+/);
      if (['abort', 'quit', 'exit'].includes(name)) {
        this.boot();
        return;
      }
      if (name === 'next' || name === 'n') {
        this.startGuide(this.guidePage + 1);
        return;
      }
      if (name === 'prev' || name === 'p' || name === 'back') {
        this.startGuide(this.guidePage - 1);
        return;
      }
      if ((name === 'guide' || name === 'manual') && arg && /^\d+$/.test(arg)) {
        this.startGuide(Number(arg) - 1);
        return;
      }
      if (name === 'red' || name === 'blue') {
        this.start(name);
        return;
      }
      if (name === 'clear') {
        this.clear();
        return;
      }
      this.print('手册里用 next / prev 翻页，guide <n> 跳页，abort 退出。', 'hint');
    }

    submitTutorial(command) {
      if (!this.lesson) {
        this.boot();
        return;
      }
      this.echo('tutorial>', command);
      const [name, arg] = command.split(/\s+/);
      if (['abort', 'quit', 'exit'].includes(name)) {
        this.boot();
        return;
      }
      if (name === 'clear') {
        this.clear();
        return;
      }
      if (name === 'tutorial' && arg) {
        this.startTutorial(arg);
        return;
      }
      const out = this.lesson.command(command);
      this.printLines(out);
      if (this.lesson.completed) this.state = 'tutorial_end';
      this.update();
    }

    submitTutorialEnd(command) {
      this.echo('tutorial>', command);
      const [name] = command.split(/\s+/);
      if (name === 'quit' || name === 'exit') {
        this.print('这个页面可以关掉了。', 'dim');
        return;
      }
      if (name === 'red' || name === 'blue') {
        this.start(name);
        return;
      }
      if (['tutorial', 'menu', 'boot', 'switch'].includes(name)) {
        this.boot();
        return;
      }
      this.print('教程已完成：red / blue 开始正式对局，或 tutorial 回教程。', 'hint');
      this.update();
    }

    submitDuel(command) {
      if (!this.duel) {
        this.boot();
        return;
      }
      this.echo(this.prompt(), command);
      const [name] = command.split(/\s+/);
      if (['abort', 'quit', 'exit'].includes(name)) {
        this.boot();
        return;
      }
      if (name === 'help') {
        this.duelHelp();
        return;
      }
      if (name === 'status') {
        const d = this.duel;
        this.print(`side=${d.side} round=${d.round}/${d.maxRounds} flags=${d.world.flagsCount}/${d.world.flagsTotal} detection=${d.world.detection}%`, 'dim');
        this.print(d.statusLine().text, 'dim');
        return;
      }
      if (name === 'map') {
        this.printMap();
        return;
      }
      if (name === 'clear') {
        this.clear();
        return;
      }
      if (name === 'rematch') {
        this.start(this.duel.side);
        return;
      }
      if (name === 'switch') {
        this.boot();
        return;
      }
      this.printLines(this.duel.command(command));
      if (this.duel.winner) this.finish();
      else this.update();
    }

    submitEnd(command) {
      this.echo('hackti>', command);
      const [name] = command.split(/\s+/);
      if (name === 'quit' || name === 'exit') {
        this.print('这个页面可以关掉了。', 'dim');
        return;
      }
      if (name === 'rematch' && this.duel) {
        this.start(this.duel.side, this.duel.difficulty);
        return;
      }
      if (['switch', 'boot', 'menu'].includes(name)) {
        this.boot();
        return;
      }
      this.print('对局已结束：rematch / switch / quit', 'hint');
    }

    duelHelp() {
      this.print('COMMANDS', 'head');
      if (this.duel && this.duel.side === 'red') {
        this.print('  侦察：nmap / gobuster / whoami / ls / cat / ps / netstat', 'dim');
        this.print('  进攻：hydra / ssh / curl / mysql / sudo', 'dim');
        this.print('  换出口：proxy rotate（清防火墙，怀疑度 +12）', 'dim');
      } else {
        this.print('  取证：alerts / sensors / netflow / http-log / auth-log / edr / trace', 'dim');
        this.print('  控制：iptables -A INPUT -s <ip> -j DROP / waf block <path>', 'dim');
        this.print('  根治：patch upload / reset ssh / reset db / edr kill shell', 'dim');
      }
      this.print('  流程：status / map / abort / rematch', 'dim');
    }

    printMap() {
      const world = this.duel.world;
      this.print('NETWORK', 'head');
      this.print(`  ATK  ${world.attackerIp}`, 'out');
      for (const host of Object.values(world.hosts)) {
        const ports = Object.keys(host.services).sort().join(',');
        if (host.exposed) this.print(`   └─ ${host.hostId} ${host.ip} [${ports}]`, 'ok');
        else this.print(`   └─ ${host.hostId} ${host.ip} [${ports}]  ← ${host.reachableFrom.join(',') || '—'}`, 'warn');
      }
    }

    // ----------------------------------------------------------------
    prompt() {
      if (this.state === 'guide') return 'guide>';
      if (this.state === 'tutorial' || this.state === 'tutorial_end') return 'tutorial>';
      if (!this.duel) return 'hackti>';
      return this.duel.side === 'blue' ? 'analyst@soc:~$' : 'kali@atk:~$';
    }

    update() {
      this.renderHud();
      const prompt = this.prompt();
      promptEl.textContent = prompt;
      promptEl.classList.toggle('blue', this.duel && this.duel.side === 'blue');
      this.updateHint();
      if (this.duel) {
        const d = this.duel;
        topStatusEl.textContent = `${d.side.toUpperCase()} · R${d.round}/${d.maxRounds} · FLAGS ${d.world.flagsCount}/${d.world.flagsTotal} · DET ${d.world.detection}%`;
      } else if (this.state === 'guide') {
        topStatusEl.textContent = `GUIDE · ${this.guidePage + 1}/${(ZDD.MANUAL_PAGES || []).length}`;
      } else if (this.lesson && (this.state === 'tutorial' || this.state === 'tutorial_end')) {
        const l = this.lesson;
        topStatusEl.textContent = `TUTORIAL · ${l.side.toUpperCase()} · STEP ${Math.min(l.stepIndex + 1, l.steps.length)}/${l.steps.length}`;
      } else {
        topStatusEl.textContent = 'SELECT SIDE';
      }
    }

    updateHint() {
      if ((this.state === 'tutorial' || this.state === 'tutorial_end') && this.lesson) {
        const l = this.lesson;
        hintEl.textContent = `TUTORIAL ${l.side.toUpperCase()} · STEP ${Math.min(l.stepIndex + 1, l.steps.length)}/${l.steps.length} · hint 提示 · skip 跳过`;
      } else if (this.state === 'guide') {
        hintEl.textContent = `GUIDE · PAGE ${this.guidePage + 1}/${(ZDD.MANUAL_PAGES || []).length} · next / prev 翻页`;
      } else if (this.state === 'duel' && this.duel) {
        const d = this.duel;
        hintEl.textContent = `${d.side.toUpperCase()} · 回合 ${Math.min(d.round, d.maxRounds)}/${d.maxRounds} · flags ${d.world.flagsCount}/${d.world.flagsTotal} · help 看命令`;
      } else if (this.state === 'end') {
        hintEl.textContent = 'rematch / switch / quit';
      } else {
        hintEl.textContent = 'red / blue / help / quit';
      }
    }

    renderHud() {
      if (this.state === 'guide') {
        const pages = ZDD.MANUAL_PAGES || [];
        const page = pages[this.guidePage];
        hudEl.innerHTML = `
          <h2>GUIDE</h2>
          <div class="hud-sub">PAGE ${this.guidePage + 1}/${pages.length}</div>
          <div class="hud-label">TITLE</div>
          <div class="hud-line host">${esc(page.title)}</div>
          <div class="hud-label">NAV</div>
          <div class="hud-line">· next 下一页</div>
          <div class="hud-line">· prev 上一页</div>
          <div class="hud-line">· guide &lt;n&gt; 跳页</div>
          <div class="hud-line">· abort 退出</div>
        `;
        return;
      }
      if (this.lesson && (this.state === 'tutorial' || this.state === 'tutorial_end')) {
        const lesson = this.lesson;
        const index = Math.min(lesson.stepIndex, lesson.steps.length - 1);
        const step = lesson.steps[index];
        const color = lesson.side === 'blue' ? 'var(--blue)' : 'var(--red)';
        hudEl.innerHTML = `
          <h2 style="color:${color}">TUTORIAL / ${lesson.side.toUpperCase()}</h2>
          <div class="hud-sub">STEP ${index + 1}/${lesson.steps.length}</div>
          <div class="hud-label">NOW</div>
          <div class="hud-line host">${esc(step.title)}</div>
          <div class="hud-line">${esc(step.instruction)}</div>
          <div class="hud-label">TIPS</div>
          <div class="hud-line">· hint 看提示</div>
          <div class="hud-line">· skip 跳过这一步</div>
          <div class="hud-line">· abort 退出教程</div>
          <div class="detection-bar"><i style="width:${Math.round(((index + 1) / lesson.steps.length) * 100)}%"></i></div>
          <div class="detection-text">PROGRESS</div>
        `;
        return;
      }
      if (!this.duel) {
        hudEl.innerHTML = `
          <h2>DUEL</h2>
          <div class="hud-sub">RED vs BLUE · LOCAL RANGE</div>
          <div class="hud-label">RED</div>
          <div class="hud-line">14 回合内拿两个 flag</div>
          <div class="hud-line">蓝队 AI 会主动防守</div>
          <div class="hud-label">BLUE</div>
          <div class="hud-line">守住 14 回合</div>
          <div class="hud-line">溯源 / 封 IP / 重置 / 打补丁</div>
          <div class="hud-label">START</div>
          <div class="hud-line">输入 red 或 blue</div>
        `;
        return;
      }
      const d = this.duel;
      const world = d.world;
      const color = d.side === 'red' ? 'var(--red)' : 'var(--blue)';
      const flags = world.duelFlags.map((flag) => {
        const got = world.capturedFlags.has(String(flag.id));
        return `<div class="hud-line">${got ? '☑' : '☐'} ${esc(flag.id)} · ${esc(flag.host || '')}</div>`;
      }).join('');
      const exfil = world.exfiltrated
        ? '<div class="hud-line" style="color:var(--accent)">EXFIL DONE</div>'
        : `<div class="hud-line">EXFIL ${world.flagsCount >= world.flagsTotal ? 'READY' : 'PENDING'}</div>`;
      const tools = d.side === 'red'
        ? `<div class="hud-line">proxy ${world.proxyCharges}/2 · wipe ${world.wipeCharges}/1</div>`
        : `<div class="hud-line">egress ${world.egressCharges}/1 · honeypot ${world.honeypotCharges}/1</div>`;
      const targets = Object.values(world.hosts).map((host) => {
        const tag = host.exposed ? '<span class="ext">EXT</span>' : '<span class="int">INT</span>';
        return `<div class="hud-line host">${esc(host.hostId)} ${esc(host.ip)} ${tag}</div>`;
      }).join('');
      const det = world.detection;
      const barClass = det >= 85 ? 'danger' : (det >= 60 ? 'warn' : '');
      const goal = d.side === 'red'
        ? '<div class="hud-line">拿齐 WEB / DB 两个 flag</div><div class="hud-line">别让怀疑度到 100%</div>'
        : '<div class="hud-line">守住 14 回合</div><div class="hud-line">别让红队拿齐两个 flag</div>';
      const last = d.side === 'red'
        ? (d.lastAi || '等待红队动作')
        : '红队 AI 活动：用 alerts / trace 取证';
      hudEl.innerHTML = `
        <h2 style="color:${color}">${d.side.toUpperCase()} / ${esc(world.name)}</h2>
        <div class="hud-sub">ROUND ${Math.min(d.round, d.maxRounds)}/${d.maxRounds} · ${d.difficulty.toUpperCase()}</div>
        <div class="hud-label">GOAL</div>
        ${goal}
        <div class="hud-label">FLAGS</div>
        ${flags}
        ${exfil}
        <div class="hud-label">TOOLS</div>
        ${tools}
        <div class="hud-label">DETECTION</div>
        <div class="detection-bar ${barClass}"><i style="width:${det}%"></i></div>
        <div class="detection-text">${det}%${det >= 85 ? ' · BLUE TEAM TRACING' : ''}</div>
        <div class="hud-label">BLUE TRACE</div>
        <div class="detection-bar"><i style="width:${world.blueTrace}%;background:var(--blue)"></i></div>
        <div class="detection-text">${world.blueTrace}%</div>
        <div class="hud-label">TARGETS</div>
        ${targets}
        <div class="hud-label">AI LAST ACTION</div>
        <div class="hud-line">${esc(last)}</div>
      `;
    }

    // ----------------------------------------------------------------
    onKey(event) {
      if (event.key === 'Enter') {
        event.preventDefault();
        this.submit(inputEl.value);
        inputEl.value = '';
        return;
      }
      if (event.key === 'ArrowUp') {
        event.preventDefault();
        this.browse(-1);
        return;
      }
      if (event.key === 'ArrowDown') {
        event.preventDefault();
        this.browse(1);
        return;
      }
      if (event.key === 'Tab') {
        event.preventDefault();
        this.complete();
        return;
      }
      if (event.key === 'Escape') {
        event.preventDefault();
        if (this.state === 'duel' || this.state === 'tutorial' || this.state === 'guide') {
          inputEl.value = '';
          this.boot();
          this.update();
        }
        return;
      }
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'l') {
        event.preventDefault();
        this.clear();
      }
    }

    browse(delta) {
      if (!this.history.length) return;
      if (this.historyIndex === this.history.length) this.draft = inputEl.value;
      let next = this.historyIndex + delta;
      next = Math.max(0, Math.min(this.history.length, next));
      this.historyIndex = next;
      inputEl.value = next === this.history.length ? this.draft : this.history[next];
      this.updateHint();
    }

    complete() {
      const value = inputEl.value;
      if (!value || value.includes(' ')) return;
      let pool = Object.keys(APP_COMMANDS);
      if (this.state === 'guide') pool = pool.concat(['next', 'prev', 'abort', 'red', 'blue']);
      if (this.lesson && this.state === 'tutorial') pool = pool.concat(['hint', 'skip', 'abort'], Object.keys(this.lesson.engine.handlers));
      if (this.state === 'duel' && this.duel) pool = pool.concat(Object.keys(this.duel.engine.handlers));
      const match = Array.from(new Set(pool)).sort().find((item) => item.startsWith(value) && item !== value);
      if (match) inputEl.value = `${match} `;
      this.updateHint();
    }
  }

  const app = new App();
  window.__hackti = app;
  inputEl.focus();
})();
