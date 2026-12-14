/* HACKTI · 网页版红队行动
 * 终端优先：合同 → 任务 → 终端 → 复盘。
 * 世界与命令在 js/core/range.js；这里只做游戏流程、HUD 与进度。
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
  const MISSIONS = (ZDD.data && ZDD.data.range_missions && ZDD.data.range_missions.missions) || [];
  const PROGRESS_KEY = 'hackti.progress.v1';

  const screenEl = document.getElementById('term-screen');
  const formEl = document.getElementById('term-form');
  const inputEl = document.getElementById('term-input');
  const promptEl = document.getElementById('term-prompt');
  const hintEl = document.getElementById('term-hint');
  const hudEl = document.getElementById('hud');
  const topStatusEl = document.getElementById('top-status');

  const APP_COMMANDS = {
    help: '看命令',
    contracts: '回合同列表',
    select: 'select <id> 开始任务',
    records: '看记录',
    map: '看目标网络',
    objectives: '看任务目标',
    hint: '花 10 分换提示',
    retry: '重开当前任务',
    abort: '放弃当前任务',
    debrief: '复盘',
    clear: '清屏',
    quit: '退出',
  };

  function esc(value) {
    return String(value === undefined || value === null ? '' : value)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;');
  }

  function loadProgress() {
    try {
      const data = JSON.parse(localStorage.getItem(PROGRESS_KEY) || '{}');
      return {
        completed: data && typeof data.completed === 'object' ? data.completed : {},
        attempts: data && typeof data.attempts === 'object' ? data.attempts : {},
      };
    } catch (error) {
      return { completed: {}, attempts: {} };
    }
  }

  function saveProgress(progress) {
    try {
      localStorage.setItem(PROGRESS_KEY, JSON.stringify(progress));
    } catch (error) {
      // 隐私模式下忽略
    }
  }

  class App {
    constructor() {
      this.progress = loadProgress();
      this.state = 'boot';
      this.engine = null;
      this.missionId = '';
      this.lines = [];
      this.history = [];
      this.historyIndex = 0;
      this.hintUsed = false;
      this.lastScore = 0;
      this.lastRank = '';
      this.lastOutcome = '';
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
    }

    // ----------------------------------------------------------------
    // 输出
    // ----------------------------------------------------------------
    clear() {
      this.lines = [];
      screenEl.innerHTML = '';
    }

    print(text, style) {
      const value = String(text === undefined || text === null ? '' : text);
      this.lines.push({ text: value, style: style || 'out' });
      const row = document.createElement('div');
      row.className = 'term-line';
      const span = document.createElement('span');
      span.className = style || 'out';
      span.textContent = value;
      row.appendChild(span);
      screenEl.appendChild(row);
      while (screenEl.children.length > 700) screenEl.removeChild(screenEl.firstChild);
      screenEl.scrollTop = screenEl.scrollHeight;
    }

    echo(prompt, command) {
      const row = document.createElement('div');
      row.className = 'term-line';
      const p = document.createElement('span');
      p.className = 'cmd';
      p.textContent = `${prompt} ${command}`;
      row.appendChild(p);
      screenEl.appendChild(row);
      this.lines.push({ text: `${prompt} ${command}`, style: 'cmd' });
      screenEl.scrollTop = screenEl.scrollHeight;
    }

    printLines(lines) {
      for (const item of lines) {
        if (item.style === 'clear') {
          this.clear();
          continue;
        }
        if (item.style === 'exit') return true;
        this.print(item.text, item.style);
      }
      return false;
    }

    // ----------------------------------------------------------------
    // 合同
    // ----------------------------------------------------------------
    missionById(token) {
      const value = String(token || '').trim();
      return MISSIONS.find((item) => String(item.id) === value || String(item.code) === value) || null;
    }

    isCompleted(mission) {
      return Object.prototype.hasOwnProperty.call(this.progress.completed, mission.id);
    }

    isUnlocked(mission) {
      const required = mission.requires_any || [];
      if (!required.length) return true;
      return required.some((id) => Object.prototype.hasOwnProperty.call(this.progress.completed, id));
    }

    statusText(mission) {
      if (this.isCompleted(mission)) return `CLEARED · best ${Number(this.progress.completed[mission.id]) || 0}`;
      if (this.isUnlocked(mission)) return 'OPEN';
      const codes = MISSIONS.filter((item) => (mission.requires_any || []).includes(item.id)).map((item) => item.code);
      return `LOCKED · clear ${codes.join(' / ')}`;
    }

    boot() {
      this.state = 'boot';
      this.engine = null;
      this.missionId = '';
      this.hintUsed = false;
      this.clear();
      this.print(' _   _    _    ____ _  _______ ___');
      this.print('| | | |  / \\  / ___| |/ /_   _|_ _|');
      this.print('| |_| | / _ \\| |   | \' /  | |  | |');
      this.print('|  _  |/ ___ \\ |___| . \\  | |  | |');
      this.print('|_| |_/_/   \\_\\____|_|\\_\\ |_| |___|', 'head');
      this.print('');
      this.print('HACKTI // RED TEAM OPERATIONS', 'head');
      this.print('本地模拟网络 · 不连接真实主机 · 所有目标与账号均为虚构', 'dim');
      this.print('');
      this.print('CONTRACTS', 'head');
      this.printContracts();
      this.print('');
      this.print('select <id> 开始（例：select 02）；help 看命令；records 看记录。', 'hint');
      this.update();
    }

    printContracts() {
      const sorted = MISSIONS.slice().sort((a, b) => String(a.code).localeCompare(String(b.code)));
      for (const mission of sorted) {
        const status = this.statusText(mission);
        const style = status.startsWith('CLEARED') ? 'ok' : (status.startsWith('LOCKED') ? 'warn' : 'out');
        this.print(` ${mission.code}  ${String(mission.name).padEnd(8, ' ')} [${mission.difficulty}]  ${status}`, style);
      }
    }

    records() {
      const done = MISSIONS.filter((item) => this.isCompleted(item));
      if (!done.length) {
        this.print('还没有完成任何合同。', 'warn');
        return;
      }
      this.print('RECORDS', 'head');
      for (const mission of done) {
        this.print(`  ${mission.code}  ${mission.name}  best ${this.progress.completed[mission.id]}`, 'ok');
      }
    }

    startMission(mission) {
      if (!mission) {
        this.print('没有这个合同。', 'err');
        return;
      }
      if (!this.isUnlocked(mission)) {
        this.print(`合同 ${mission.id} 还没解锁：先完成前置合同。`, 'err');
        return;
      }
      this.engine = ZDD.RangeEngine.load(mission.id);
      this.missionId = mission.id;
      this.state = 'mission';
      this.hintUsed = false;
      this.progress.attempts[mission.id] = (this.progress.attempts[mission.id] || 0) + 1;
      saveProgress(this.progress);
      const world = this.engine.world;
      this.clear();
      this.print(`MISSION ${world.code} // ${world.name}  [${world.difficulty}]`, 'head');
      this.print('');
      this.print(mission.contract || world.briefing);
      this.print('');
      this.print('OBJECTIVES', 'head');
      for (const item of mission.objectives || []) this.print(`  · ${item}`, 'dim');
      this.print('');
      this.print('nmap 起步；help 看命令；hint 花 10 分换提示；abort 放弃。', 'hint');
      this.update();
    }

    // ----------------------------------------------------------------
    // 命令
    // ----------------------------------------------------------------
    submit(raw) {
      const command = String(raw === undefined || raw === null ? '' : raw).trim();
      if (!command) return;
      this.history.push(command);
      if (this.history.length > 200) this.history.shift();
      this.historyIndex = this.history.length;
      this.draft = '';
      if (this.state === 'boot') this.submitBoot(command);
      else if (this.state === 'debrief') this.submitDebrief(command);
      else this.submitMission(command);
      this.update();
    }

    submitBoot(command) {
      this.echo('hackti>', command);
      const [name, ...args] = command.split(/\s+/);
      if (name === 'quit' || name === 'exit') {
        this.print('这个页面可以关掉了。', 'dim');
        return;
      }
      if (name === 'help' || name === '?') {
        this.print('COMMANDS', 'head');
        for (const [key, desc] of Object.entries(APP_COMMANDS)) this.print(`  ${key.padEnd(12)} ${desc}`, 'dim');
        this.print('任务内：nmap / gobuster / hydra / ssh / curl / mysql / cat / persona / trace / debrief', 'hint');
        return;
      }
      if (name === 'contracts' || name === 'ls') {
        this.boot();
        return;
      }
      if (name === 'records') {
        this.records();
        return;
      }
      if (name === 'select') {
        if (!args.length) {
          this.print('用法：select <id>，例：select 02', 'hint');
          return;
        }
        this.startMission(this.missionById(args[0]));
        return;
      }
      if (name === 'clear') {
        this.clear();
        return;
      }
      this.print(`hackti: command not found: ${name}`, 'err');
      this.print('可用：contracts / select <id> / records / help / quit', 'hint');
    }

    submitMission(command) {
      if (!this.engine) {
        this.boot();
        return;
      }
      this.echo(this.engine.prompt, command);
      const [name, ...args] = command.split(/\s+/);
      if (name === 'abort' || name === 'contracts' || name === 'exit') {
        this.boot();
        return;
      }
      if (name === 'hint') {
        this.hint();
        return;
      }
      if (name === 'objectives') {
        for (const item of this.mission().objectives || []) this.print(`  · ${item}`, 'dim');
        return;
      }
      if (name === 'map') {
        this.printMap();
        return;
      }
      if (name === 'help') {
        this.printMissionHelp();
        return;
      }
      if (name === 'clear') {
        this.clear();
        return;
      }
      if (name === 'retry') {
        this.startMission(this.mission());
        return;
      }
      if ((name === 'select' || name === 'mission') && args.length) {
        this.startMission(this.missionById(args[0]));
        return;
      }
      if (name === 'missions' || name === 'contracts') {
        this.boot();
        return;
      }
      const output = this.engine.run(command);
      if (this.printLines(output)) {
        this.boot();
        return;
      }
      const world = this.engine.world;
      if (world.flagRead || world.detection >= 100 || world.tick > world.maxTicks) this.finish();
    }

    submitDebrief(command) {
      this.echo('hackti>', command);
      const [name] = command.split(/\s+/);
      if (name === 'quit' || name === 'exit') {
        this.print('这个页面可以关掉了。', 'dim');
        return;
      }
      if (name === 'contracts' || name === 'ls') {
        this.boot();
        return;
      }
      if (name === 'retry' || name === 'again') {
        this.startMission(this.mission());
        return;
      }
      if (name === 'debrief' && this.engine) {
        this.printLines(this.engine.run('debrief'));
        return;
      }
      if (name === 'next') {
        const next = MISSIONS
          .slice()
          .sort((a, b) => String(a.code).localeCompare(String(b.code)))
          .find((item) => item.id !== this.missionId && this.isUnlocked(item) && !this.isCompleted(item));
        if (next) this.startMission(next);
        else this.print('没有更多可打的合同了。', 'warn');
        return;
      }
      if (name === 'records') {
        this.records();
        return;
      }
      this.print('可用：retry / next / contracts / debrief / records / quit', 'hint');
    }

    hint() {
      const hint = String(this.mission().hint || '没有提示。');
      if (this.hintUsed) {
        this.print(`提示（已付费）：${hint}`, 'hint');
        return;
      }
      this.hintUsed = true;
      this.print(`提示（-10 分）：${hint}`, 'warn');
    }

    mission() {
      return MISSIONS.find((item) => item.id === this.missionId) || {};
    }

    printMap() {
      const world = this.engine.world;
      this.print('NETWORK', 'head');
      this.print(`  ATK  ${world.attackerIp}`, 'out');
      for (const host of Object.values(world.hosts)) {
        const ports = Object.keys(host.services).sort().join(',');
        if (host.exposed) {
          this.print(`   └─ ${String(host.hostId).padEnd(7, ' ')} ${String(host.ip).padEnd(15, ' ')} [${ports}]`, 'ok');
        } else {
          this.print(`   └─ ${String(host.hostId).padEnd(7, ' ')} ${String(host.ip).padEnd(15, ' ')} [${ports}]  ← ${host.reachableFrom.join(',') || '—'}`, 'warn');
        }
      }
    }

    printMissionHelp() {
      this.print('MISSION COMMANDS', 'head');
      this.print('  侦察：nmap / gobuster / dig / whoami / ls / cat / ps / netstat', 'dim');
      this.print('  进攻：hydra / ssh / curl / mysql / sudo', 'dim');
      this.print('  防守：persona blue → alerts / netflow / http-log / trace / iptables / waf / edr / patch', 'dim');
      this.print('  流程：objectives / map / hint / debrief / retry / abort', 'dim');
    }

    // ----------------------------------------------------------------
    // 结算
    // ----------------------------------------------------------------
    score() {
      const world = this.engine.world;
      if (!world.flagRead) return 0;
      let value = 100 - Math.floor(world.detection / 2) - Math.max(0, world.tick - 1 - 3) * 2;
      if (this.hintUsed) value -= 10;
      return Math.max(0, Math.min(100, value));
    }

    rank(value) {
      if (value >= 90) return 'S';
      if (value >= 75) return 'A';
      if (value >= 60) return 'B';
      return 'C';
    }

    finish() {
      const world = this.engine.world;
      if (world.flagRead) {
        this.lastScore = this.score();
        this.lastRank = this.rank(this.lastScore);
        this.lastOutcome = '成功';
        const old = Number(this.progress.completed[this.missionId]) || 0;
        this.progress.completed[this.missionId] = Math.max(old, this.lastScore);
      } else {
        this.lastScore = 0;
        this.lastRank = 'F';
        this.lastOutcome = world.detection >= 100 ? '被蓝队封禁' : (world.tick > world.maxTicks ? '超时' : '未完成');
      }
      saveProgress(this.progress);
      this.state = 'debrief';
      this.print('');
      this.print(`结果：${this.lastOutcome} · 得分 ${this.lastScore} · 评级 ${this.lastRank}`, world.flagRead ? 'ok' : 'warn');
      this.print('下一步：retry 重打 / next 下一关 / contracts 回合同列表 / debrief 完整复盘', 'hint');
    }

    // ----------------------------------------------------------------
    // HUD
    // ----------------------------------------------------------------
    update() {
      this.renderHud();
      this.renderPrompt();
      this.updateHint();
      topStatusEl.textContent = this.state === 'mission' && this.engine
        ? `${this.engine.world.code} ${this.engine.world.name} · ${this.engine.world.clock} · DETECTION ${this.engine.world.detection}%`
        : (this.state === 'debrief' ? 'DEBRIEF' : 'SELECT CONTRACT');
    }

    renderPrompt() {
      const prompt = this.engine && this.state !== 'boot' ? this.engine.prompt : 'hackti>';
      promptEl.textContent = prompt;
      promptEl.classList.toggle('blue', Boolean(this.engine && this.engine.world.persona === 'blue'));
    }

    updateHint() {
      if (this.state === 'mission') {
        const world = this.engine.world;
        hintEl.textContent = `任务 ${world.code} · 回合 ${Math.min(world.tick, world.maxTicks)}/${world.maxTicks} · 怀疑度 ${world.detection}% · help 看命令`;
      } else if (this.state === 'debrief') {
        hintEl.textContent = 'retry / next / contracts / debrief / records';
      } else {
        hintEl.textContent = 'contracts · select <id> · records · help · 回车执行';
      }
    }

    renderHud() {
      if (this.state === 'boot' || !this.engine) {
        const done = Object.keys(this.progress.completed).length;
        const rows = MISSIONS
          .slice()
          .sort((a, b) => String(a.code).localeCompare(String(b.code)))
          .map((mission) => {
            const status = this.statusText(mission);
            const cls = status.startsWith('CLEARED') ? 'done' : (status.startsWith('LOCKED') ? 'locked' : 'open');
            return `<div class="contract"><div><b>${esc(mission.code)} ${esc(mission.name)}</b><small>${esc(mission.difficulty)}</small></div><div class="status ${cls}">${esc(status)}</div></div>`;
          })
          .join('');
        hudEl.innerHTML = `
          <h2>CONTRACTS</h2>
          <div class="hud-sub">RED TEAM · LOCAL RANGE</div>
          <div class="hud-label">PROGRESS</div>
          <div class="hud-row"><span>completed</span><span>${done} / ${MISSIONS.length}</span></div>
          <div class="hud-label">AVAILABLE</div>
          ${rows}
        `;
        return;
      }
      const world = this.engine.world;
      const mission = this.mission();
      const objectives = (mission.objectives || []).map((item) => `<div class="hud-line">· ${esc(item)}</div>`).join('');
      const targets = Object.values(world.hosts).map((host) => {
        const ports = Object.keys(host.services).sort().join(',');
        const tag = host.exposed ? '<span class="ext">EXT</span>' : '<span class="int">INT</span>';
        return `<div class="hud-line host">${esc(host.hostId)} ${esc(host.ip)} ${tag}<br><small>ports ${esc(ports)}</small></div>`;
      }).join('');
      const network = Object.values(world.hosts).map((host) => {
        if (host.exposed) return `<div class="hud-line">ATK → ${esc(host.hostId)}</div>`;
        return `<div class="hud-line">${esc(host.reachableFrom.join(','))} → ${esc(host.hostId)}</div>`;
      }).join('');
      const detection = world.detection;
      const barClass = detection >= 85 ? 'danger' : (detection >= 60 ? 'warn' : '');
      const outcome = this.state === 'debrief'
        ? `<div class="hud-label">RESULT</div><div class="hud-line">${esc(this.lastOutcome)} · ${this.lastScore} 分 · ${esc(this.lastRank)}</div>`
        : '';
      hudEl.innerHTML = `
        <h2>${esc(world.code)} ${esc(world.name)}</h2>
        <div class="hud-sub">[${esc(world.difficulty)}] · ${world.tick}/${world.maxTicks} turn</div>
        ${outcome}
        <div class="hud-label">OBJECTIVE</div>
        ${objectives}
        <div class="hud-label">TARGETS</div>
        ${targets}
        <div class="hud-label">DETECTION</div>
        <div class="detection-bar ${barClass}"><i style="width:${detection}%"></i></div>
        <div class="detection-text">${detection}%${detection >= 85 ? ' · BLUE TEAM TRACING' : ''}</div>
        <div class="hud-label">NETWORK</div>
        ${network}
      `;
    }

    // ----------------------------------------------------------------
    // 输入
    // ----------------------------------------------------------------
    onKey(event) {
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
        if (this.state === 'mission') {
          inputEl.value = '';
          this.submitMission('abort');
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
      if (this.state === 'mission' && this.engine) pool = pool.concat(Object.keys(this.engine.handlers));
      if (this.state === 'boot') pool = pool.concat(MISSIONS.map((item) => item.id), MISSIONS.map((item) => item.code));
      const match = Array.from(new Set(pool)).sort().find((item) => item.startsWith(value) && item !== value);
      if (match) inputEl.value = `${match} `;
      this.updateHint();
    }
  }

  const app = new App();
  window.__hackti = app;
  inputEl.focus();
})();
