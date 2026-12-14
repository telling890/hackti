/* 红蓝靶场（Cyber Range）：网页版世界模型与命令引擎。
 *
 * 和「真实攻防」那一层不同：这里不是预先写好的证据，而是一个会被攻击/防守动作
 * 真实改变的小世界；证据是世界的传感器投影。与桌面 sim/ 同构。
 * 所有目标、账号、漏洞均为虚构；本模块不发起任何网络请求。
 */
(function (global) {
  'use strict';
  const ZDD = (global.ZDD = global.ZDD || {});
  const WEAK_PASSWORDS = new Set(['Summer2026!', 'Wang2026!', 'admin', '123456', 'Password1', 'admin123']);

  function line(text, style) {
    return { text: String(text === undefined || text === null ? '' : text), style: style || 'out' };
  }

  function tokenize(text) {
    const tokens = [];
    let current = '';
    let quote = '';
    let started = false;
    for (let index = 0; index < text.length; index += 1) {
      const char = text[index];
      if (quote) {
        if (char === quote) quote = '';
        else current += char;
        started = true;
        continue;
      }
      if (char === '"' || char === "'") {
        quote = char;
        started = true;
        continue;
      }
      if (/\s/.test(char)) {
        if (started) {
          tokens.push(current);
          current = '';
          started = false;
        }
        continue;
      }
      current += char;
      started = true;
    }
    if (quote) throw new Error('引号不配对');
    if (started) tokens.push(current);
    return tokens;
  }

  function pad(value, width) {
    const text = String(value);
    return text + ' '.repeat(Math.max(0, width - text.length));
  }

  class RangeWorld {
    constructor(scenario) {
      this.scenario = scenario || {};
      this.rangeId = String(this.scenario.id || 'range');
      this.name = String(this.scenario.name || '红蓝靶场');
      this.code = String(this.scenario.code || '01');
      this.difficulty = String(this.scenario.difficulty || '入门');
      this.briefing = String(this.scenario.briefing || '');
      this.maxTicks = Number(this.scenario.max_ticks || 10);
      this.objective = Object.assign({}, this.scenario.objective || {});
      this.duelFlags = ((this.scenario.duel || {}).flags || []).map((item) => Object.assign({}, item));
      this.capturedFlags = new Set();
      this.blueTrace = 0;
      this.detectionBonus = 0;
      this.exfiltrated = false;
      this.egressBlockUntil = 0;
      this.proxyCharges = 2;
      this.wipeCharges = 1;
      this.egressCharges = 1;
      this.honeypotCharges = 1;
      this.honeypotActive = false;
      this.attacker = Object.assign({}, this.scenario.attacker || {});
      this.attackerIp = String(this.attacker.ip || '203.0.113.77');
      this.attackerUser = String(this.attacker.user || 'kali');
      this.hosts = {};
      for (const item of this.scenario.hosts || []) {
        const services = {};
        for (const [port, info] of Object.entries(item.services || {})) {
          services[Number(port)] = Object.assign({}, info);
        }
        this.hosts[String(item.id)] = {
          hostId: String(item.id),
          name: String(item.name || item.id),
          ip: String(item.ip),
          role: String(item.role || ''),
          os: String(item.os || ''),
          exposed: Boolean(item.exposed),
          reachableFrom: (item.reachable_from || []).map(String),
          services,
          users: Object.assign({}, item.users || {}),
          files: Object.assign({}, item.files || {}),
          databases: Object.assign({}, item.databases || {}),
        };
      }
      this.detectionRules = {};
      for (const item of this.scenario.detections || []) {
        this.detectionRules[String(item.id)] = Object.assign({}, item);
      }
      this.tick = 1;
      this.persona = 'red';
      this.shellHost = 'ATK';
      this.shellUser = this.attackerUser;
      this.cwd = String(this.attacker.cwd || '/home/kali');
      this.knownCreds = new Set();
      this.firewall = [];
      this.wafRules = [];
      this.patchedUpload = false;
      this.shellUploaded = false;
      this.shellDead = false;
      this.knownDbCreds = null;
      this.flagRead = false;
      this.flagValue = String(this.objective.value || '');
      this.failed = 0;
      this.actions = 0;
      this.flows = [];
      this.http = [];
      this.auth = [];
      this.processes = [];
      this.files = [];
      this.dbQueries = [];
      this.alerts = [];
      this.lastCommand = '';
      this.lastTick = 1;
      this._pid = 2200;
    }

    host(token) {
      const text = String(token || '').trim();
      if (this.hosts[text]) return this.hosts[text];
      return Object.values(this.hosts).find((item) => item.ip === text || item.name === text) || null;
    }

    currentHost() {
      return this.hosts[this.shellHost] || null;
    }

    canReach(srcId, dstId) {
      const dst = this.hosts[dstId];
      if (!dst) return false;
      if (dst.exposed) return true;
      return dst.reachableFrom.includes(srcId);
    }

    firewallBlocks(ip) {
      return this.firewall.some((rule) => String(rule.ip) === String(ip));
    }

    wafBlocks(path) {
      const text = String(path || '').toLowerCase();
      return this.wafRules.some((rule) => rule && rule.toLowerCase() && text.includes(rule.toLowerCase()));
    }

    addFirewall(ip) {
      if (this.firewall.some((rule) => String(rule.ip) === String(ip))) return false;
      this.firewall.push({ ip: String(ip), tick: this.tick });
      return true;
    }

    addWaf(path) {
      const value = String(path || '').trim();
      if (!value || this.wafRules.includes(value)) return false;
      this.wafRules.push(value);
      return true;
    }

    addCred(hostId, user) {
      this.knownCreds.add(`${hostId}|${user}`);
    }

    hasCred(hostId, user) {
      return this.knownCreds.has(`${hostId}|${user}`);
    }

    _nextPid() {
      this._pid += 7;
      return this._pid;
    }

    addFlow(srcHost, dstHost, dport, options) {
      const opts = options || {};
      const src = this.hosts[srcHost];
      const dst = this.hosts[dstHost];
      const flow = {
        tick: this.tick,
        srcHost,
        srcIp: src ? src.ip : (srcHost === 'ATK' ? this.attackerIp : srcHost),
        srcPort: 40000 + (this.tick * 137) % 20000,
        dstHost,
        dstIp: dst ? dst.ip : dstHost,
        dstPort: Number(dport),
        proto: opts.proto || 'tcp',
        bytes: Number(opts.bytes) || 120 + (this.tick * 53 + Number(dport)) % 900,
        payload: opts.payload || '',
        stealth: Boolean(opts.stealth),
      };
      this.flows.push(flow);
      return flow;
    }

    addHttp(srcHost, dstHost, method, path, status, options) {
      const opts = options || {};
      const src = this.hosts[srcHost];
      const dst = this.hosts[dstHost];
      const event = {
        tick: this.tick,
        srcHost,
        srcIp: src ? src.ip : this.attackerIp,
        dstHost,
        dstIp: dst ? dst.ip : dstHost,
        method: String(method).toUpperCase(),
        path: String(path),
        status: Number(status),
        body: opts.body || '',
        ua: opts.ua || 'curl/8.5.0',
        bytes: 180 + String(opts.body || '').length,
      };
      this.http.push(event);
      return event;
    }

    addAuth(hostId, user, srcIp, success, method) {
      const event = {
        tick: this.tick,
        host: hostId,
        user,
        srcIp,
        success: Boolean(success),
        method: method || 'password',
      };
      this.auth.push(event);
      return event;
    }

    addProcess(hostId, user, process, cmdline, options) {
      const opts = options || {};
      const pid = this._nextPid();
      const event = {
        tick: this.tick,
        host: hostId,
        user,
        pid,
        ppid: opts.parentPid || pid - 7,
        process,
        parent: opts.parent || 'bash',
        cmdline,
      };
      this.processes.push(event);
      return event;
    }

    addFile(hostId, path, action, options) {
      const opts = options || {};
      const event = {
        tick: this.tick,
        host: hostId,
        path,
        action,
        owner: opts.owner || 'www-data',
        size: Number(opts.size) || String(path).length * 11,
      };
      this.files.push(event);
      return event;
    }

    addDb(hostId, user, query, rows) {
      const event = {
        tick: this.tick,
        host: hostId,
        user,
        query,
        rows: Number(rows) || 0,
        srcHost: this.shellHost,
      };
      this.dbQueries.push(event);
      return event;
    }

    fail() {
      this.failed += 1;
    }

    raise(kind, detail) {
      const rule = this.detectionRules[kind] || {};
      if (this.alerts.some((item) => item.kind === kind && item.tick === this.tick)) return;
      this.alerts.push({
        tick: this.tick,
        kind,
        title: String(rule.title || kind),
        severity: String(rule.severity || '中危'),
        sensor: String(rule.sensor || ''),
        detail: String(detail),
      });
    }

    refreshAlerts() {
      const tickFlows = this.flows.filter((item) => item.tick === this.tick);
      const scanPorts = new Set(
        tickFlows.filter((item) => item.srcHost === 'ATK' && !item.stealth).map((item) => item.dstPort),
      );
      if (scanPorts.size >= 5) {
        this.raise('scan', `来源 ${this.attackerIp} 在短时间内探测了 ${scanPorts.size} 个端口`);
      }
      const failures = this.auth.filter((item) => item.tick === this.tick && !item.success);
      if (failures.length >= 3) {
        this.raise('brute', `账号 ${failures[0].user} 连续登录失败 ${failures.length} 次`);
      }
      for (const item of this.http) {
        if (item.tick !== this.tick) continue;
        if (item.method === 'POST' && item.path.startsWith('/upload.php') && item.status === 200) {
          this.raise('upload', 'POST /upload.php 返回 200，uploads 目录新增文件');
        }
      }
      for (const item of this.processes) {
        if (item.tick !== this.tick) continue;
        if (String(item.parent).includes('php-fpm') && String(item.cmdline).includes('sh -c')) {
          this.raise('webshell', `php-fpm 派生子进程：${item.cmdline}`);
        }
      }
      for (const item of this.dbQueries) {
        if (item.tick === this.tick) {
          this.raise('db', `${item.user} 执行：${String(item.query).slice(0, 80)}`);
          break;
        }
      }
    }

    get clock() {
      const minutes = (this.tick - 1) * 9;
      const hour = (22 + Math.floor(minutes / 60)) % 24;
      return `${String(hour).padStart(2, '0')}:${String(minutes % 60).padStart(2, '0')}`;
    }

    get isOver() {
      return this.flagRead || this.tick > this.maxTicks || this.detection >= 100;
    }

    get detection() {
      return Math.max(0, Math.min(100, this.alerts.length * 18 + Math.max(0, this.actions - 2) * 3 + this.detectionBonus));
    }

    get flagsTotal() {
      return this.duelFlags.length;
    }

    get flagsCount() {
      return this.capturedFlags.size;
    }

    get egressBlocked() {
      return this.tick <= this.egressBlockUntil;
    }

    captureFlag(flagId) {
      this.capturedFlags.add(String(flagId));
      const flag = this.duelFlags.find((item) => String(item.id) === String(flagId));
      if (flag) this.flagValue = String(flag.value || '');
      if (this.duelFlags.length && this.capturedFlags.size >= this.duelFlags.length) this.flagRead = true;
    }

    advance(cost) {
      this.lastTick = this.tick;
      this.tick += Math.max(1, Number(cost) || 1);
    }

    score() {
      let value = 100;
      value -= 8 * this.alerts.length;
      value -= 3 * this.failed;
      value -= 2 * Math.max(0, this.tick - 1);
      if (this.flagRead) value += 30;
      return Math.max(0, Math.min(100, value));
    }

    grade() {
      const value = this.score();
      if (this.flagRead && value >= 80) return 'S · 干净利落';
      if (this.flagRead && value >= 60) return 'A · 达成但有痕迹';
      if (this.flagRead) return 'B · 打穿了，但防守方全看见了';
      if (this.tick > this.maxTicks) return 'C · 超时';
      return 'D · 未达成';
    }
  }

  class RangeEngine {
    constructor(world) {
      this.world = world;
      this.missions = [];
      this.missionId = world.rangeId;
      this.history = [];
      this.commandsRun = [];
      this.handlers = {
        help: this.cmdHelp,
        missions: this.cmdMissions,
        mission: this.cmdMission,
        status: this.cmdStatus,
        clear: this.cmdClear,
        exit: this.cmdExit,
        persona: this.cmdPersona,
        trace: this.cmdTrace,
        debrief: this.cmdDebrief,
        nmap: this.cmdNmap,
        gobuster: this.cmdGobuster,
        hydra: this.cmdHydra,
        ssh: this.cmdSsh,
        curl: this.cmdCurl,
        mysql: this.cmdMysql,
        proxy: this.cmdProxy,
        wipe: this.cmdWipe,
        exfil: this.cmdExfil,
        egress: this.cmdEgress,
        honeypot: this.cmdHoneypot,
        cat: this.cmdCat,
        reset: this.cmdReset,
        ls: this.cmdLs,
        pwd: this.cmdPwd,
        whoami: this.cmdWhoami,
        id: this.cmdId,
        ps: this.cmdPs,
        netstat: this.cmdNetstat,
        sudo: this.cmdSudo,
        uname: this.cmdUname,
        find: this.cmdFind,
        grep: this.cmdGrep,
        alerts: this.cmdAlerts,
        sensors: this.cmdSensors,
        netflow: this.cmdNetflow,
        'http-log': this.cmdHttpLog,
        'auth-log': this.cmdAuthLog,
        iptables: this.cmdIptables,
        waf: this.cmdWaf,
        edr: this.cmdEdr,
        patch: this.cmdPatch,
      };
      this.aliases = { '?': 'help', h: 'help', quit: 'exit', q: 'exit', ll: 'ls', dir: 'ls' };
    }

    static load(missionId) {
      const payload = ZDD.data ? ZDD.data.range_missions : null;
      const missions = (payload && Array.isArray(payload.missions)) ? payload.missions : [payload || {}];
      const chosen = (missionId && missions.find((item) => String(item.id) === String(missionId))) || missions[0];
      const engine = new RangeEngine(new RangeWorld(chosen));
      engine.missions = missions;
      engine.missionId = String(chosen.id || '');
      return engine;
    }

    get prompt() {
      if (this.world.persona === 'blue') return 'blue@soc:~$';
      if (this.world.shellHost === 'ATK') return 'kali@atk:~$';
      return `${this.world.shellUser}@${this.world.shellHost}:${this.world.cwd}$`;
    }

    run(text) {
      const raw = String(text === undefined || text === null ? '' : text).trim();
      if (!raw) return [];
      this.history.push(raw);
      this.commandsRun.push(raw);
      if (this.history.length > 200) this.history.shift();
      let argv;
      try {
        argv = tokenize(raw);
      } catch (error) {
        return [line(`bash: ${error.message}`, 'err')];
      }
      if (!argv.length) return [];
      let name = String(argv[0]).toLowerCase();
      name = this.aliases[name] || name;
      const handler = this.handlers[name];
      if (!handler) {
        return [line(`bash: ${argv[0]}: command not found`, 'err'), line('输入 help 看可用命令。', 'hint')];
      }
      const startTick = this.world.tick;
      const startActions = this.world.actions;
      let result;
      try {
        result = handler.call(this, argv.slice(1)) || [];
      } catch (error) {
        return [line(`${name}: 执行失败（${error.name || 'Error'}: ${error.message || ''}）`, 'err')];
      }
      if (this.world.actions !== startActions) {
        this.world.lastTick = startTick;
        this.world.lastCommand = raw;
      }
      return result;
    }

    tick(cost) {
      this.world.refreshAlerts();
      this.world.actions += 1;
      this.world.advance(cost || 1);
    }

    ended() {
      if (this.world.flagRead && !this.world.duelFlags.length) {
        return [line('flag 已经拿到。输入 debrief 复盘，或 persona blue 切到防守方。', 'ok')];
      }
      if (this.world.detection >= 100 && !this.world.tutorial) {
        return [
          line('蓝队已经封禁了你的来源 IP，行动暴露。输入 debrief 复盘。', 'err'),
          line('提示：扫描、爆破、上传都会让怀疑度上升；quiet 一点。', 'hint'),
        ];
      }
      if (this.world.tick > this.world.maxTicks) {
        return [line('回合用完了。输入 debrief 复盘。', 'warn')];
      }
      return null;
    }

    isBlue() {
      return this.world.persona === 'blue';
    }

    sourceHost() {
      return this.world.shellHost === 'ATK' ? 'ATK' : this.world.shellHost;
    }

    sourceIp() {
      const host = this.world.hosts[this.sourceHost()];
      return host ? host.ip : this.world.attackerIp;
    }

    redOnly() {
      return this.isBlue() ? [line('蓝队视角不能替攻击者操作。输入 persona red 切回红队。', 'err')] : null;
    }

    blueOnly() {
      return this.isBlue() ? null : [line('这是蓝队控制点。先输入 persona blue 切到防守方。', 'err')];
    }

    shellOnly() {
      return this.isBlue() ? [line('蓝队视角不直接操作目标 shell。输入 persona red 切回红队。', 'err')] : null;
    }

    // ----------------------------------------------------------------
    cmdHelp() {
      return [
        line('红蓝靶场 · 命令', 'head'),
        line('任务：missions 看全部；mission <id> 重开某个任务'),
        line('红队：nmap gobuster hydra ssh curl mysql cat ls ps netstat sudo proxy rotate wipe exfil'),
        line('蓝队：alerts sensors netflow http-log auth-log iptables waf edr patch reset ssh|db egress honeypot'),
        line('通用：persona red|blue status trace debrief clear exit'),
        line('示例：nmap -sV 203.0.113.10 → gobuster dir -u http://203.0.113.10 -w common.txt', 'dim'),
        line('      hydra -l admin -P rockyou.txt ssh://203.0.113.10 → ssh admin@203.0.113.10', 'dim'),
        line('      curl -F "file=@shell.php" http://203.0.113.10/upload.php', 'dim'),
      ];
    }

    cmdMissions() {
      if (!this.missions.length) return [line('没有可用任务。', 'warn')];
      const out = [line('红蓝靶场 · 任务列表', 'head')];
      for (const item of this.missions) {
        const mark = String(item.id) === this.missionId ? '▶' : ' ';
        out.push(line(` ${mark} ${item.code || '—'}  ${item.name || '?'}  [${item.difficulty || ''}]  id=${item.id || ''}`,
          String(item.id) === this.missionId ? 'ok' : 'out'));
        const brief = String(item.briefing || '').split('\n')[0];
        out.push(line(`      ${brief}`, 'dim'));
      }
      out.push(line('切换：mission <id>，例如 mission weak-ssh', 'hint'));
      return out;
    }

    cmdMission(args) {
      if (!args.length) return this.cmdMissions();
      const target = String(args[0]);
      const chosen = this.missions.find((item) => String(item.id) === target);
      if (!chosen) return [line(`没有这个任务：${target}（输入 missions 查看）`, 'err')];
      this.world = new RangeWorld(chosen);
      this.missionId = target;
      const out = [line(`已载入任务 ${chosen.code || ''} · ${chosen.name || ''}（${chosen.difficulty || ''}）`, 'ok')];
      for (const row of String(chosen.briefing || '').split('\n')) out.push(line(row, row ? 'dim' : 'out'));
      out.push(line('先 nmap -sV <目标>；输入 missions 可切换任务。', 'hint'));
      return out;
    }

    cmdStatus() {
      const w = this.world;
      const shell = !w.shellUploaded ? '无' : (w.shellDead ? '已失效' : '存活');
      return [
        line(`回合 ${Math.min(w.tick, w.maxTicks)}/${w.maxTicks}  ·  ${w.clock}  ·  身份 ${w.persona}`, 'head'),
        line(`蓝队怀疑度 ${w.detection}%  ·  告警 ${w.alerts.length} 条`),
        line(`flags ${w.flagsCount}/${w.flagsTotal}  ·  蓝队溯源 ${w.blueTrace}%`),
        line(`exfil ${w.exfiltrated ? '已完成' : '未完成'}  ·  proxy ${w.proxyCharges}/2  ·  wipe ${w.wipeCharges}/1`),
        line(`蓝队：egress ${w.egressCharges}/1  ·  honeypot ${w.honeypotCharges}/1`),
        line(`当前 shell：${w.shellHost}（${w.shellUser}）  目录 ${w.cwd}`),
        line(`告警 ${w.alerts.length} 条 · 失败 ${w.failed} 次 · webshell ${shell}`),
        line(`防火墙 ${w.firewall.length} 条 · WAF ${w.wafRules.length} 条 · 上传点补丁 ${w.patchedUpload ? '已装' : '未装'}`),
        ...(w.flagRead ? [line(`flag：${w.flagValue}`, 'ok')] : []),
      ];
    }

    cmdClear() { return [line('', 'clear')]; }

    cmdExit() {
      if (this.world.shellHost !== 'ATK') {
        this.world.shellHost = 'ATK';
        this.world.shellUser = this.world.attackerUser;
        this.world.cwd = String(this.world.attacker.cwd || '/home/kali');
        return [line('已退出目标 shell，回到攻击机。', 'ok')];
      }
      return [line('', 'exit')];
    }

    cmdPersona(args) {
      if (!args.length || !['red', 'blue'].includes(args[0])) return [line('用法：persona red|blue', 'hint')];
      this.world.persona = args[0];
      if (args[0] === 'blue') {
        return [
          line('已切到蓝队视角。你仍然在同一个世界上——刚才红队的每一步都留下了证据。', 'ok'),
          line('试试：alerts / netflow / http-log / auth-log / trace', 'dim'),
          line('然后：iptables -A INPUT -s 203.0.113.77 -j DROP / waf block /upload.php / edr kill shell', 'dim'),
        ];
      }
      return [line('已切回红队视角。', 'ok')];
    }

    cmdTrace() {
      const w = this.world;
      const tick = w.lastTick;
      const flows = w.flows.filter((item) => item.tick === tick);
      const https = w.http.filter((item) => item.tick === tick);
      const auths = w.auth.filter((item) => item.tick === tick);
      const procs = w.processes.filter((item) => item.tick === tick);
      const files = w.files.filter((item) => item.tick === tick);
      const dbs = w.dbQueries.filter((item) => item.tick === tick);
      const alerts = w.alerts.filter((item) => item.tick === tick);
      const out = [line(`防守方在第 ${tick} 回合能看到什么（传感器投影）`, 'head')];
      if (flows.length) {
        out.push(line(`[netflow] ${flows.length} 条连接`, 'dim'));
        for (const item of flows.slice(0, 6)) {
          out.push(line(`  ${w.clock} ${item.srcIp}:${item.srcPort} → ${item.dstIp}:${item.dstPort}/${item.proto} ${item.bytes} 字节`));
        }
      }
      if (https.length) {
        out.push(line(`[http] ${https.length} 条请求`, 'dim'));
        for (const item of https.slice(0, 6)) {
          out.push(line(`  ${item.srcIp} ${item.method} ${item.path} → ${item.status} (${item.bytes} B)`));
        }
      }
      if (auths.length) {
        out.push(line(`[auth] ${auths.length} 条认证`, 'dim'));
        for (const item of auths.slice(0, 6)) {
          out.push(line(`  ${item.host} user=${item.user} from ${item.srcIp} ${item.success ? '成功' : '失败'}`));
        }
      }
      if (procs.length) {
        out.push(line(`[edr] ${procs.length} 条进程`, 'dim'));
        for (const item of procs.slice(0, 6)) {
          out.push(line(`  ${item.host} ${item.parent} → ${item.process}: ${item.cmdline}`));
        }
      }
      if (files.length) {
        out.push(line(`[file] ${files.length} 条文件事件`, 'dim'));
        for (const item of files.slice(0, 6)) out.push(line(`  ${item.host} ${item.action} ${item.path}`));
      }
      if (dbs.length) {
        out.push(line(`[db] ${dbs.length} 条查询`, 'dim'));
        for (const item of dbs.slice(0, 6)) out.push(line(`  ${item.host} ${item.user}: ${String(item.query).slice(0, 100)}`));
      }
      if (alerts.length) {
        out.push(line('[告警]', 'head'));
        for (const item of alerts) {
          out.push(line(`  ${item.severity} · ${item.title}（${item.sensor}）：${item.detail}`, 'warn'));
        }
      }
      if (!(flows.length || https.length || auths.length || procs.length || files.length || dbs.length || alerts.length)) {
        out.push(line('这一回合没有留下任何传感器证据。', 'warn'));
      }
      out.push(line('注意：证据取决于传感器——pcap 看得到明文 HTTP，SSH 只剩加密流量。', 'hint'));
      return out;
    }

    cmdDebrief() {
      const w = this.world;
      const outcome = w.flagRead ? '拿到 flag' : (w.detection >= 100 ? '被蓝队封禁' : (w.tick > w.maxTicks ? '超时' : '未拿到'));
      const out = [
        line('复盘 · 红蓝靶场', 'head'),
        line(`结果：${outcome} · ${w.grade()} · 得分 ${w.score()}`, w.flagRead ? 'ok' : 'warn'),
        line(`用了 ${Math.min(w.tick - 1, w.maxTicks)}/${w.maxTicks} 回合 · 告警 ${w.alerts.length} 条 · 失败 ${w.failed} 次`),
      ];
      if (w.flagValue) out.push(line(`flag：${w.flagValue}`, 'ok'));
      out.push(line('攻击链（ATT&CK）：', 'head'));
      const chain = w.scenario.kill_chain || [
        ['侦察', 'T1595 主动扫描', 'nmap / gobuster'],
        ['初始访问', 'T1190 利用公开应用', '上传点 / webshell'],
        ['执行', 'T1059 命令执行', 'curl cmd=…'],
        ['凭据访问', 'T1552 配置文件中的凭据', 'cat config.php'],
        ['收集', 'T1005 从数据库收集', "mysql -e 'select …'"],
      ];
      for (const [tactic, technique, tool] of chain) {
        out.push(line(`  ${pad(tactic, 6)} ${pad(technique, 24)} ${tool}`));
      }
      if (w.alerts.length) {
        out.push(line('防守方看到了什么：', 'head'));
        for (const item of w.alerts) {
          out.push(line(`  第${item.tick}回合 · ${item.severity} · ${item.title}（${item.sensor}）：${item.detail}`, 'warn'));
        }
      }
      out.push(line('如果重来，哪一步能被拦住：', 'head'));
      for (const lesson of (w.scenario.lessons || [])) {
        out.push(line(`  · ${lesson}`, 'dim'));
      }
      return out;
    }

    // ----------------------------------------------------------------
    cmdNmap(args) {
      const blocked = this.redOnly();
      if (blocked) return blocked;
      const ended = this.ended();
      if (ended) return ended;
      let portsSpec = '';
      const stealth = args.includes('-sS') || args.includes('--stealth');
      if (args.includes('-p')) portsSpec = args[args.indexOf('-p') + 1] || '';
      const targets = args.filter((item) => !item.startsWith('-') && item !== portsSpec);
      if (!targets.length) return [line('nmap: 缺少目标', 'err')];
      const host = this.world.host(targets[0]);
      if (!host) {
        this.world.fail();
        this.tick();
        return [line(`Failed to resolve "${targets[0]}".`, 'err')];
      }
      const w = this.world;
      if (w.firewallBlocks(this.sourceIp())) {
        this.tick();
        return [
          line('Starting Nmap 7.94 ( https://nmap.org )', 'dim'),
          line('Note: Host seems down. If it is really up, but blocking our ping probes, try -Pn', 'warn'),
          line('All 1000 scanned ports on the host are in ignored states.', 'warn'),
          line('（防火墙把来自 203.0.113.77 的包丢了）', 'hint'),
        ];
      }
      if (!w.canReach(this.sourceHost(), host.hostId)) {
        w.fail();
        this.tick();
        return [line('Starting Nmap 7.94 ( https://nmap.org )', 'dim'), line(`Note: Host seems down. (${host.ip} 不在可达网段)`, 'warn')];
      }
      let ports;
      if (portsSpec) {
        ports = [];
        for (const part of portsSpec.split(',')) {
          if (part.includes('-')) {
            const [start, end] = part.split('-').map(Number);
            for (let port = start; port <= end; port += 1) ports.push(port);
          } else {
            ports.push(Number(part));
          }
        }
      } else {
        ports = [21, 22, 80, 443, 3306, 8080];
      }
      for (const port of ports) w.addFlow(this.sourceHost(), host.hostId, port, { stealth });
      this.tick();
      const out = [
        line(`Starting Nmap 7.94 ( https://nmap.org ) at ${w.clock}`, 'dim'),
        line(`Nmap scan report for ${host.name} (${host.ip})`, 'ok'),
        line('Host is up (0.00042s latency).', 'dim'),
        line(`PORT     STATE SERVICE${stealth ? '' : '  VERSION'}`, 'head'),
      ];
      for (const port of ports) {
        if (host.services[port]) {
          if (stealth) out.push(line(`${pad(port, 8)} open  ${host.services[port].name || '?'}`));
          else out.push(line(`${pad(port, 8)} open  ${pad(host.services[port].name || '?', 8)} ${host.services[port].version || ''}`));
        } else {
          out.push(line(`${pad(port, 8)} closed`));
        }
      }
      out.push(line('Nmap done: 1 IP address (1 host up) scanned in 0.42 seconds', 'dim'));
      if (stealth) out.push(line('（-sS 半开扫描：只确认端口，不抓版本，也不触发扫描告警）', 'hint'));
      if (w.honeypotActive) {
        w.honeypotActive = false;
        w.blueTrace = Math.min(100, w.blueTrace + 15);
        out.push(line('[蓝队蜜罐] 扫描命中了诱饵服务：蓝队溯源 +15%。', 'warn'));
      }
      return out;
    }

    cmdGobuster(args) {
      const blocked = this.redOnly();
      if (blocked) return blocked;
      const ended = this.ended();
      if (ended) return ended;
      const at = args.indexOf('-u');
      const url = at >= 0 && args[at + 1] ? args[at + 1] : args.find((item) => item.startsWith('http'));
      if (!url) return [line('gobuster: 缺少 -u URL', 'err')];
      const parsed = new URL(url);
      const host = this.world.host(parsed.hostname);
      if (!host || !host.services[80]) {
        this.world.fail();
        this.tick();
        return [line('Error: unable to connect to the target.', 'err')];
      }
      const w = this.world;
      if (w.firewallBlocks(this.sourceIp())) {
        this.tick();
        return [line('Error: dial tcp: i/o timeout（防火墙）', 'err')];
      }
      const paths = {
        '/': [200, 612],
        '/index.php': [200, 612],
        '/admin': [301, 0],
        '/upload.php': [200, 142],
        '/config.php': [403, 162],
        '/uploads/': [200, 0],
        '/backup.zip': [404, 0],
      };
      for (const [path, pair] of Object.entries(paths)) {
        w.addHttp(this.sourceHost(), host.hostId, 'GET', path, pair[0], { body: '' });
      }
      this.tick();
      const out = [
        line('===============================================================', 'dim'),
        line('Gobuster v3.6', 'dim'),
        line('===============================================================', 'dim'),
        line(`[+] Url: ${url}`),
        line('[+] Wordlist: /usr/share/wordlists/dirb/common.txt'),
        line('===============================================================', 'dim'),
      ];
      for (const [path, pair] of Object.entries(paths)) {
        if (pair[0] === 200 || pair[0] === 301) {
          out.push(line(`${pad(path, 20)} (Status: ${pair[0]}) [Size: ${pair[1]}]`));
        }
      }
      out.push(line('===============================================================', 'dim'));
      out.push(line('发现了 /upload.php 和 /uploads/：上传点通常就是入口。', 'hint'));
      return out;
    }

    cmdHydra(args) {
      const blocked = this.redOnly();
      if (blocked) return blocked;
      const ended = this.ended();
      if (ended) return ended;
      let user = '';
      if (args.includes('-l')) user = args[args.indexOf('-l') + 1] || '';
      let target = '';
      for (const item of args) {
        if (item.startsWith('ssh://')) target = item.slice('ssh://'.length);
      }
      if (!target) target = args.find((item) => item && !item.startsWith('-') && item !== user) || '';
      const host = this.world.host(target);
      if (!host || !host.services[22]) {
        this.world.fail();
        this.tick();
        return [line('Hydra: target does not have SSH open.', 'err')];
      }
      const w = this.world;
      if (w.firewallBlocks(this.sourceIp())) {
        this.tick();
        return [line('Hydra: connect timeout（防火墙）', 'err')];
      }
      if (!w.canReach(this.sourceHost(), host.hostId)) {
        this.tick();
        return [line('Hydra: connect: No route to host', 'err')];
      }
      const account = user || 'admin';
      for (const password of ['123456', 'Password1', 'admin123']) {
        w.addAuth(host.hostId, account, this.sourceIp(), false);
      }
      const real = (host.users[account] || {}).password;
      if (!real || !WEAK_PASSWORDS.has(String(real))) {
        this.tick(2);
        return [
          line('Hydra: 0 valid passwords found', 'warn'),
          line('（这个口令不在弱口令字典里；换强口令确实能挡住 hydra）', 'hint'),
        ];
      }
      w.addAuth(host.hostId, account, this.sourceIp(), true);
      w.addCred(host.hostId, account);
      this.tick(2);
      return [
        line('Hydra v9.5 (c) 2023 by van Hauser/THC', 'dim'),
        line(`[22][ssh] host: ${host.ip}   login: ${account}   password: ${real}`, 'ok'),
        line('1 valid password found', 'ok'),
        line('（弱口令是真实攻击里最常见的入口之一）', 'hint'),
      ];
    }

    cmdSsh(args) {
      const blocked = this.redOnly();
      if (blocked) return blocked;
      const ended = this.ended();
      if (ended) return ended;
      let target = args.find((item) => !item.startsWith('-')) || '';
      let user = '';
      if (target.includes('@')) {
        const parts = target.split('@');
        user = parts[0];
        target = parts[parts.length - 1];
      }
      const host = this.world.host(target);
      if (!host || !host.services[22]) {
        this.world.fail();
        this.tick();
        return [line('ssh: connect to host: Connection refused', 'err')];
      }
      const w = this.world;
      if (w.firewallBlocks(this.sourceIp())) {
        this.tick();
        return [line('ssh: connect to host: Connection timed out', 'err')];
      }
      if (!w.canReach(this.sourceHost(), host.hostId)) {
        this.tick();
        return [line('ssh: connect to host: No route to host', 'err')];
      }
      const account = user || (host.users.admin ? 'admin' : Object.keys(host.users)[0] || 'root');
      if (!w.hasCred(host.hostId, account)) {
        w.addAuth(host.hostId, account, this.sourceIp(), false);
        this.tick();
        return [line(`${account}@${host.ip}: Permission denied (publickey,password).`, 'err')];
      }
      w.addAuth(host.hostId, account, this.sourceIp(), true);
      w.shellHost = host.hostId;
      w.shellUser = account;
      w.cwd = account === 'www-data' ? '/var/www/html' : `/home/${account}`;
      this.tick();
      return [
        line(`Welcome to ${host.os}`, 'dim'),
        line(`${account}@${host.hostId}:${w.cwd}$`, 'ok'),
        line('你已经在目标主机上了。试试 whoami / id / cat /var/www/html/config.php', 'hint'),
      ];
    }

    cmdCurl(args) {
      const blocked = this.redOnly();
      if (blocked) return blocked;
      const ended = this.ended();
      if (ended) return ended;
      const url = args.find((item) => item.startsWith('http://') || item.startsWith('https://'));
      if (!url) return [line('curl: 缺少 URL', 'err')];
      const parsed = new URL(url);
      const host = this.world.host(parsed.hostname);
      if (!host || !host.services[80]) {
        this.world.fail();
        this.tick();
        return [line('curl: (7) Failed to connect', 'err')];
      }
      const w = this.world;
      if (w.firewallBlocks(this.sourceIp())) {
        this.tick();
        return [line('curl: (28) Failed to connect to host: Connection timed out', 'err')];
      }
      if (!w.canReach(this.sourceHost(), host.hostId)) {
        this.tick();
        return [line('curl: (7) Failed to connect to host: No route to host', 'err')];
      }
      const path = parsed.pathname || '/';
      const upload = args.includes('-F') || args.some((item) => item.startsWith('file=@'));
      if (upload && path.startsWith('/upload.php')) {
        if (w.wafBlocks(path) || w.patchedUpload) {
          w.addHttp(this.sourceHost(), host.hostId, 'POST', path, 403, { body: '403 Forbidden' });
          this.tick();
          return [
            line('<html><head><title>403 Forbidden</title></head><body>', 'dim'),
            line('<center><h1>403 Forbidden</h1></center><hr><center>nginx</center>', 'warn'),
            line('（上传被拦：WAF 规则或上传点补丁生效了）', 'hint'),
          ];
        }
        w.shellUploaded = true;
        w.shellDead = false;
        w.addHttp(this.sourceHost(), host.hostId, 'POST', path, 200, { body: 'uploaded' });
        w.addFile(host.hostId, '/var/www/html/uploads/shell.php', 'created', { owner: 'www-data', size: 91 });
        this.tick();
        return [
          line('HTTP/1.1 200 OK', 'dim'),
          line('uploaded', 'ok'),
          line('shell.php 已落到 /var/www/html/uploads/ —— 下一步用 cmd= 执行命令。', 'hint'),
        ];
      }
      if (path.startsWith('/uploads/shell.php')) {
        if (!w.shellUploaded || w.shellDead) {
          w.addHttp(this.sourceHost(), host.hostId, 'GET', path, 404, { body: '404' });
          this.tick();
          return [line('<html><title>404 Not Found</title></html>', 'warn'), line('（webshell 不存在或已被 EDR 杀掉）', 'hint')];
        }
        const command = parsed.searchParams.get('cmd') || 'id';
        w.addHttp(this.sourceHost(), host.hostId, 'GET', path, 200, { body: command });
        w.addProcess(host.hostId, 'www-data', 'sh', `sh -c ${command}`, { parent: 'php-fpm', parentPid: 812 });
        const result = this.webExec(host, command);
        this.tick();
        return [line(`$ ${command}`, 'cmd'), line(result || '(无输出)')];
      }
      w.addHttp(this.sourceHost(), host.hostId, 'GET', path, 200, { body: 'Night Shift Shop' });
      this.tick();
      return [line('HTTP/1.1 200 OK'), line('Night Shift Shop')];
    }

    webExec(host, command) {
      const text = String(command).trim();
      const w = this.world;
      if (text === 'id' || text === 'whoami') return 'uid=33(www-data) gid=33(www-data) groups=33(www-data)';
      if (text === 'uname -a') return `Linux ${host.hostId.toLowerCase()} 5.4.0-152-generic #169-Ubuntu SMP x86_64 GNU/Linux`;
      if (text === 'ls' || text.startsWith('ls ')) return 'index.php  upload.php  config.php  uploads';
      if (text.startsWith('cat ')) {
        const path = text.slice(4).trim();
        if (host.files[path] !== undefined) {
          const content = String(host.files[path]);
          if (content.includes('db_pass')) w.knownDbCreds = ['dbadmin', 'S3cretDb!'];
          return content;
        }
        return `cat: ${path}: No such file or directory`;
      }
      if (text.startsWith('find')) return '/var/www/html/config.php\n/var/www/html/upload.php';
      return 'sh: command not found';
    }

    cmdMysql(args) {
      const blocked = this.redOnly();
      if (blocked) return blocked;
      const ended = this.ended();
      if (ended) return ended;
      const value = (flag) => (args.includes(flag) ? args[args.indexOf(flag) + 1] || '' : '');
      const hostToken = value('-h');
      const user = value('-u');
      const password = value('-p');
      const query = value('-e');
      const host = hostToken ? this.world.host(hostToken) : null;
      if (!host || !host.services[3306]) {
        this.world.fail();
        this.tick();
        return [line("ERROR 2003 (HY000): Can't connect to MySQL server (110)", 'err')];
      }
      const w = this.world;
      if (w.shellHost === 'ATK') {
        w.fail();
        this.tick();
        return [
          line("ERROR 2003 (HY000): Can't connect to MySQL server on '10.0.1.30:3306' (110)", 'err'),
          line('（数据库不在公网暴露面上：需要先拿到一台内网主机做跳板）', 'hint'),
        ];
      }
      if (!w.canReach(w.shellHost, host.hostId)) {
        w.fail();
        this.tick();
        return [line('ERROR 2003 (HY000): No route to host', 'err')];
      }
      const creds = w.knownDbCreds || (user && password ? [user, password] : null);
      const account = creds ? host.users[creds[0]] : null;
      if (!creds || !account || String(account.password || '') !== String(creds[1])) {
        w.fail();
        this.tick();
        return [line("ERROR 1045 (28000): Access denied for user 'dbadmin'@'10.0.1.20' (using password: YES)", 'err')];
      }
      w.addDb(host.hostId, creds[0], query || 'select 1', 1);
      this.tick();
      const objective = w.objective || {};
      const table = String(objective.table || 'secrets');
      if (objective.type === 'db' && String(query).toLowerCase().includes(table.toLowerCase())) {
        const database = String(objective.database || 'prod');
        const rows = ((host.databases[database] || {})[table]) || [];
        if (rows.length) {
          if (w.duelFlags.length) {
            for (const flag of w.duelFlags) {
              if (flag.type === 'db' && String(flag.table || '') === table) w.captureFlag(flag.id);
            }
          } else {
            w.flagRead = true;
            w.flagValue = String(objective.value || rows[0].flag || '');
          }
        }
        const out = [
          line('+----+-------------+---------------------------+', 'dim'),
          line('| id | name        | flag                      |', 'head'),
          line('+----+-------------+---------------------------+', 'dim'),
        ];
        for (const row of rows) {
          out.push(line(`| ${row.id}  | ${pad(row.name, 11)} | ${pad(row.flag, 25)} |`, 'ok'));
        }
        out.push(line('+----+-------------+---------------------------+', 'dim'));
        out.push(line('flag 已拿到。输入 debrief 看整条链。', 'ok'));
        return out;
      }
      return [line('Query OK, 1 row affected', 'dim')];
    }

    cmdProxy(args) {
      const blocked = this.redOnly();
      if (blocked) return blocked;
      if (!args.length || String(args[0]).toLowerCase() !== 'rotate') {
        return [line('用法：proxy rotate（换一个出口 IP，清掉防火墙封禁）', 'hint')];
      }
      const w = this.world;
      if (w.proxyCharges <= 0) return [line('代理节点已经用完（本局 2 次）。', 'err')];
      const before = w.firewall.length;
      w.proxyCharges -= 1;
      w.firewall.length = 0;
      w.shellHost = 'ATK';
      w.shellUser = w.attackerUser;
      w.cwd = String(w.attacker.cwd || '/home/kali');
      w.detectionBonus += 12;
      this.tick();
      return [
        line(`已切换出口 IP，清掉 ${before} 条封禁规则。`, 'ok'),
        line('代价：蓝队多了一条代理节点线索，怀疑度 +12。', 'warn'),
      ];
    }

    cmdWipe() {
      const blocked = this.redOnly();
      if (blocked) return blocked;
      const ended = this.ended();
      if (ended) return ended;
      const w = this.world;
      if (w.wipeCharges <= 0) return [line('清日志工具已经用完（本局 1 次）。', 'err')];
      w.wipeCharges -= 1;
      w.detectionBonus = Math.max(-100, w.detectionBonus - 25);
      this.tick();
      return [
        line('已清理部分入口日志与命令历史，怀疑度 -25。', 'ok'),
        line('注意：传感器原始流还在，蓝队仍可能从别处拼出证据。', 'warn'),
      ];
    }

    cmdExfil() {
      const blocked = this.redOnly();
      if (blocked) return blocked;
      const ended = this.ended();
      if (ended) return ended;
      const w = this.world;
      if (w.flagsCount < w.flagsTotal) return [line(`还差 flag：当前 ${w.flagsCount}/${w.flagsTotal}。`, 'err')];
      if (w.shellHost === 'ATK') return [line('exfil: 需要先在目标主机上建立 shell。', 'err')];
      if (w.egressBlocked) return [line('exfil: 出站被蓝队临时封锁，等封锁结束再试。', 'err')];
      w.exfiltrated = true;
      this.tick();
      return [line('数据已通过 HTTPS 外带（模拟），任务完成。', 'ok'), line('红队拿齐两个 flag 并成功 exfil。', 'ok')];
    }

    cmdEgress(args) {
      const blocked = this.blueOnly();
      if (blocked) return blocked;
      const ended = this.ended();
      if (ended) return ended;
      if (!args.length || String(args[0]).toLowerCase() !== 'block') {
        return [line('用法：egress block（临时封禁目标出站，阻止 exfil）', 'hint')];
      }
      const w = this.world;
      if (w.egressCharges <= 0) return [line('出站封锁已经用完（本局 1 次）。', 'err')];
      w.egressCharges -= 1;
      w.egressBlockUntil = w.tick + 1;
      this.tick();
      return [
        line('已临时封禁出站流量 2 回合，红队无法 exfil。', 'ok'),
        line('边界：只能拖时间，不能收回已经读到的 flag。', 'warn'),
      ];
    }

    cmdHoneypot() {
      const blocked = this.blueOnly();
      if (blocked) return blocked;
      const ended = this.ended();
      if (ended) return ended;
      const w = this.world;
      if (w.honeypotCharges <= 0) return [line('蜜罐已经用完（本局 1 次）。', 'err')];
      w.honeypotCharges -= 1;
      w.honeypotActive = true;
      this.tick();
      return [
        line('已部署一个假服务作为蜜罐。', 'ok'),
        line('红队下一次扫描会命中它：蓝队溯源 +15%。', 'dim'),
      ];
    }

    cmdReset(args) {
      const blocked = this.blueOnly();
      if (blocked) return blocked;
      const ended = this.ended();
      if (ended) return ended;
      if (!args.length || !['ssh', 'db'].includes(args[0])) {
        return [line('用法：reset ssh（重置 Web 登录口令）或 reset db（轮换数据库账号）', 'hint')];
      }
      const w = this.world;
      if (args[0] === 'ssh') {
        const web = w.hosts['WEB-01'];
        if (web) web.users.admin = { password: 'N7!vQ2xL#2026', sudo: true };
        w.knownCreds.delete('WEB-01|admin');
        this.tick();
        return [
          line('WEB-01 / admin 口令已强制重置，旧凭据失效。', 'ok'),
          line('作用链：hydra 的旧结果、已经缓存的密码都不能再登录。', 'dim'),
          line('边界：已经建立的 shell 不会被踢下线。', 'warn'),
        ];
      }
      const db = w.hosts['DB-01'];
      if (db) db.users.dbadmin = { password: 'R8#kPz!2026', sudo: false };
      w.knownDbCreds = null;
      this.tick();
      return [
        line('DB-01 / dbadmin 账号已轮换，旧密码失效。', 'ok'),
        line('作用链：已经读到的配置里的密码不能再查库。', 'dim'),
        line('边界：已经拿到的数据无法收回，flag 只能靠预防。', 'warn'),
      ];
    }

    cmdCat(args) {
      const blocked = this.shellOnly();
      if (blocked) return blocked;
      if (!args.length) return [line('cat: 缺少文件', 'err')];
      const w = this.world;
      if (w.shellHost === 'ATK') return [line(`cat: ${args[0]}: No such file or directory`, 'err')];
      const host = w.currentHost();
      const path = args[0];
      if (!host || host.files[path] === undefined) return [line(`cat: ${path}: No such file or directory`, 'err')];
      const content = String(host.files[path]);
      const out = content.split('\n').map((row) => line(row));
      const objective = w.objective || {};
      if (
        objective.type === 'file'
        && String(objective.host || '') === host.hostId
        && String(objective.path || '') === path
      ) {
        w.flagRead = true;
        w.flagValue = String(objective.value || '');
        out.push(line('flag 已拿到。输入 debrief 看整条链。', 'ok'));
      }
      for (const flag of w.duelFlags) {
        if (flag.type === 'file' && String(flag.host || '') === host.hostId && String(flag.path || '') === path) {
          w.captureFlag(flag.id);
          out.push(line(`flag 已拿到（${w.flagsCount}/${w.flagsTotal}）。`, 'ok'));
        }
      }
      if (content.includes('db_pass')) {
        w.knownDbCreds = ['dbadmin', 'S3cretDb!'];
        out.push(line('（配置文件里有数据库账号：dbadmin / S3cretDb!）', 'warn'));
      }
      return out;
    }

    cmdLs() {
      const blocked = this.shellOnly();
      if (blocked) return blocked;
      const w = this.world;
      if (w.shellHost === 'ATK') return [line('common.txt  shell.php  notes.txt')];
      const host = w.currentHost();
      return [line(Object.keys(host.files).map((path) => path.split('/').pop()).sort().join('  '))];
    }

    cmdPwd() { return [line(this.world.cwd)]; }

    cmdWhoami() { return [line(this.world.shellUser)]; }

    cmdId() {
      const w = this.world;
      if (w.shellHost === 'ATK') return [line('uid=1000(kali) gid=1000(kali) groups=1000(kali)')];
      if (w.shellUser === 'admin') return [line('uid=1000(admin) gid=1000(admin) groups=1000(admin),27(sudo)')];
      return [line('uid=33(www-data) gid=33(www-data) groups=33(www-data)')];
    }

    cmdPs() {
      const blocked = this.shellOnly();
      if (blocked) return blocked;
      const w = this.world;
      const out = [line('USER       PID  COMMAND', 'head')];
      if (w.shellHost === 'ATK') {
        out.push(line('kali       2201 nmap -sV 203.0.113.10'));
        out.push(line('kali       2202 bash'));
        return out;
      }
      const host = w.currentHost();
      out.push(line('root       812  nginx: master process /usr/sbin/nginx'));
      out.push(line('www-data   813  nginx: worker process'));
      out.push(line('root       900  php-fpm: master process (/etc/php/7.4/fpm/php-fpm.conf)'));
      out.push(line('www-data   901  php-fpm: pool www'));
      for (const item of w.processes.filter((row) => row.host === host.hostId)) {
        out.push(line(`${pad(item.user, 10)} ${item.pid}  ${item.cmdline}`));
      }
      return out;
    }

    cmdNetstat() {
      const w = this.world;
      const out = [line('Proto Local Address          Foreign Address        State', 'head')];
      for (const item of w.flows) {
        out.push(line(`tcp   ${item.srcIp}:${pad(item.srcPort, 6)} ${item.dstIp}:${pad(item.dstPort, 6)} ESTABLISHED`));
      }
      if (out.length === 1) out.push(line('（没有连接）', 'dim'));
      return out;
    }

    cmdSudo() {
      const blocked = this.shellOnly();
      if (blocked) return blocked;
      const w = this.world;
      if (w.shellHost === 'ATK') return [line('kali is not in the sudoers file.', 'err')];
      if (w.shellUser !== 'admin') return [line('sudo: no tty present and no askpass program specified', 'err')];
      return [
        line('Matching Defaults entries for admin on WEB-01:', 'dim'),
        line('User admin may run the following commands on WEB-01:'),
        line('    (ALL : ALL) ALL', 'ok'),
        line('（admin 能 sudo —— 一旦拿到这个账号，整台机器就失守了）', 'hint'),
      ];
    }

    cmdUname() {
      const w = this.world;
      if (w.shellHost === 'ATK') return [line('Linux kali 6.6.9-amd64 #1 SMP Kali 6.6.9-1kali1 x86_64 GNU/Linux')];
      const host = w.currentHost();
      return [line(`Linux ${host ? host.hostId.toLowerCase() : 'unknown'} 5.4.0-152-generic #169-Ubuntu SMP x86_64 GNU/Linux`)];
    }

    cmdFind() {
      const blocked = this.shellOnly();
      if (blocked) return blocked;
      const w = this.world;
      if (w.shellHost === 'ATK') return [line("find: '/': Permission denied", 'err')];
      const host = w.currentHost();
      return [line(Object.keys(host.files).sort().join('\n'))];
    }

    cmdGrep(args) {
      const blocked = this.shellOnly();
      if (blocked) return blocked;
      if (args.length < 2) return [line('grep: 用法：grep 模式 文件', 'err')];
      const host = this.world.currentHost();
      if (!host) return [line('grep: No such host', 'err')];
      const [pattern, path] = args;
      if (host.files[path] === undefined) return [line(`grep: ${path}: No such file or directory`, 'err')];
      const rows = String(host.files[path]).split('\n').filter((row) => row.toLowerCase().includes(pattern.toLowerCase()));
      return rows.length ? rows.map((row) => line(row)) : [line('（没有匹配）', 'dim')];
    }

    // ----------------------------------------------------------------
    cmdAlerts() {
      const w = this.world;
      if (!w.alerts.length) return [line('目前没有告警。红队还没触发任何检测规则。', 'dim')];
      const out = [line(`告警 ${w.alerts.length} 条`, 'head')];
      for (const item of w.alerts) {
        out.push(line(`第${item.tick}回合 · ${item.severity} · ${item.title}（${item.sensor}）`, 'warn'));
        out.push(line(`  ${item.detail}`, 'dim'));
      }
      return out;
    }

    cmdSensors() {
      return [
        line('传感器（全部从同一个世界投影）', 'head'),
        line('  netflow   五元组、字节数；看不到内容'),
        line('  http      Web 请求行、URI、状态码；看不到加密流量'),
        line('  auth      SSH / 登录成功失败、来源 IP'),
        line('  edr       进程树与命令行；网络设备没有'),
        line('  file      落盘事件；看不到文件内容'),
        line('  db        数据库查询审计；需要数据库侧开启'),
        line('  pcap      明文载荷；SSH 只有密文', 'dim'),
        line('命令：netflow / http-log / auth-log / ps / alerts / trace', 'hint'),
      ];
    }

    cmdNetflow() {
      const w = this.world;
      if (!w.flows.length) return [line('没有连接记录。', 'dim')];
      const out = [line(`NetFlow 最近 ${Math.min(w.flows.length, 12)} 条`, 'head')];
      for (const item of w.flows.slice(-12)) {
        out.push(line(`第${item.tick}回合 ${item.srcIp}:${item.srcPort} → ${item.dstIp}:${item.dstPort}/${item.proto} ${item.bytes} 字节`));
      }
      return out;
    }

    cmdHttpLog() {
      const w = this.world;
      if (!w.http.length) return [line('没有 HTTP 记录。', 'dim')];
      const out = [line(`Web 访问日志最近 ${Math.min(w.http.length, 12)} 条`, 'head')];
      for (const item of w.http.slice(-12)) {
        out.push(line(`第${item.tick}回合 ${item.srcIp} ${item.method} ${item.path} → ${item.status} (${item.bytes} B) ua=${item.ua}`));
      }
      return out;
    }

    cmdAuthLog() {
      const w = this.world;
      if (!w.auth.length) return [line('没有认证记录。', 'dim')];
      const out = [line(`认证日志最近 ${Math.min(w.auth.length, 12)} 条`, 'head')];
      for (const item of w.auth.slice(-12)) {
        out.push(line(`第${item.tick}回合 ${item.host} user=${item.user} from ${item.srcIp} ${item.success ? 'Accepted' : 'Failed'}`));
      }
      return out;
    }

    cmdIptables(args) {
      const blocked = this.blueOnly();
      if (blocked) return blocked;
      const ended = this.ended();
      if (ended) return ended;
      const at = args.indexOf('-s');
      const ip = at >= 0 ? args[at + 1] : '';
      if (!ip) return [line('iptables: 缺少 -s IP', 'err')];
      if (!this.world.addFirewall(ip)) return [line(`规则已存在：DROP ${ip}`, 'warn')];
      this.tick();
      return [
        line(`规则已生效：iptables INPUT -s ${ip} -j DROP`, 'ok'),
        line('作用链：L3/L4 丢包 → 来自这个 IP 的扫描、爆破、上传全部超时。', 'dim'),
        line('边界：换 IP、走内网跳板、或者已经落地的 webshell 仍然有效。', 'warn'),
      ];
    }

    cmdWaf(args) {
      const blocked = this.blueOnly();
      if (blocked) return blocked;
      const ended = this.ended();
      if (ended) return ended;
      if (args.length < 2) return [line('用法：waf block /upload.php', 'hint')];
      const path = args[args.length - 1];
      if (!path.startsWith('/')) return [line('waf: 路径要以 / 开头', 'err')];
      if (!this.world.addWaf(path)) return [line(`WAF 规则已存在：${path}`, 'warn')];
      this.tick();
      return [
        line(`WAF 规则已生效：request-uri contains ${path} → deny`, 'ok'),
        line('作用链：HTTP 请求行匹配 → 403，上传根本到不了 PHP。', 'dim'),
        line('边界：只挡 HTTP；换路径、编码、或者非 HTTP 通道都不受影响。', 'warn'),
      ];
    }

    cmdEdr(args) {
      const blocked = this.blueOnly();
      if (blocked) return blocked;
      const ended = this.ended();
      if (ended) return ended;
      if (args.length < 2 || args[0] !== 'kill') return [line('用法：edr kill shell', 'hint')];
      if (!this.world.shellUploaded || this.world.shellDead) return [line('EDR：没有找到存活的 webshell 进程。', 'warn')];
      this.world.shellDead = true;
      this.tick();
      return [
        line('EDR 已终止 php-fpm 子进程并隔离落盘文件。', 'ok'),
        line('作用链：进程树 php-fpm → sh -c 被识别 → 杀进程 + 删除 shell.php。', 'dim'),
        line('边界：攻击者可能重新上传；要同时堵上传点（WAF / 补丁）。', 'warn'),
      ];
    }

    cmdPatch() {
      const blocked = this.blueOnly();
      if (blocked) return blocked;
      const ended = this.ended();
      if (ended) return ended;
      this.world.patchedUpload = true;
      this.tick();
      return [
        line('上传点已修补：扩展名白名单 + 禁止 PHP 执行。', 'ok'),
        line('作用链：即使文件落地，也不能被当作 PHP 执行。', 'dim'),
        line('边界：已经落地的 shell 不会消失，要另外清（EDR）。', 'warn'),
      ];
    }
  }

  ZDD.RangeWorld = RangeWorld;
  ZDD.RangeEngine = RangeEngine;
})(typeof globalThis !== 'undefined' ? globalThis : this);
