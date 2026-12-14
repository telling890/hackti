/* 证据与传感器（Real Ops）：网页版镜像。
 * 与桌面版 systems/telemetry.py 一一对应：
 *   1. 攻击者每一步都会留下痕迹，但只有被传感器采集到的那部分才成为证据；
 *   2. 每种传感器有自己的「看得到 / 看不到 / 保留几回合」；
 *   3. 证据是只读事实，结论由玩家用工具查、用控制点动手。
 */
(function (global) {
  'use strict';
  const ZDD = (global.ZDD = global.ZDD || {});

  const ALLOWED_KINDS = ['flow', 'dns', 'http', 'auth', 'process', 'file', 'mail'];

  const KIND_LABELS = {
    flow: '网络流',
    dns: 'DNS',
    http: 'HTTP',
    auth: '认证',
    process: '进程',
    file: '文件',
    mail: '邮件',
  };

  const SENSORS = {
    netflow: {
      id: 'netflow',
      name: 'NetFlow / 连接日志',
      sees: '五元组、字节数、起止时间',
      blind: '报文内容（只知道连了谁，不知道传了什么）',
      retention: 6,
      coverage: '核心交换机 / 出口',
    },
    pcap: {
      id: 'pcap',
      name: '全流量抓包',
      sees: '明文载荷、TLS 握手与 SNI',
      blind: 'TLS 之后的密文',
      retention: 2,
      coverage: '网关镜像口（只留 2 回合）',
    },
    dns: {
      id: 'dns',
      name: 'DNS 查询日志',
      sees: '查询名、应答 IP、客户端',
      blind: '域名之后被用来做什么',
      retention: 6,
      coverage: '内网 DNS',
    },
    proxy: {
      id: 'proxy',
      name: 'HTTP 代理日志',
      sees: 'URL、Host、User-Agent、状态码',
      blind: '加密流量的内容',
      retention: 4,
      coverage: '办公网出口代理',
    },
    waf: {
      id: 'waf',
      name: 'WAF 访问日志',
      sees: '请求行、URI、Body 长度、拦截动作',
      blind: '非 HTTP 流量',
      retention: 4,
      coverage: 'WEB-01 前置 WAF',
    },
    edr: {
      id: 'edr',
      name: 'EDR 进程遥测',
      sees: '进程树、命令行、落盘文件、哈希',
      blind: '网络设备（GW-01 无代理）与内存里的无文件攻击',
      retention: 6,
      coverage: '端点代理',
    },
    auth: {
      id: 'auth',
      name: '身份认证日志',
      sees: '登录结果、账号、来源 IP、MFA 状态',
      blind: '拿到票据之后做了什么',
      retention: 6,
      coverage: '域控 / 网关 / 主机',
    },
    mail: {
      id: 'mail',
      name: '邮件网关日志',
      sees: '发件人、收件人、附件、SPF/DKIM 结果',
      blind: '附件里的实际代码行为',
      retention: 6,
      coverage: '邮件网关',
    },
    yara: {
      id: 'yara',
      name: 'YARA 文件扫描',
      sees: '主动扫描命中规则的样本',
      blind: '没扫过的主机、已删除的文件',
      retention: 1,
      coverage: '按需扫描',
    },
  };

  const SENSOR_ORDER = Object.keys(SENSORS);

  const FILE_SPECS = {
    '/var/log/auth.log': { title: 'SSH / 域认证日志', kinds: ['auth'], sensors: ['auth'] },
    '/var/log/nginx/access.log': { title: 'Nginx 访问日志', kinds: ['http'], sensors: ['waf', 'proxy', 'pcap'] },
    '/var/log/mail.log': { title: '邮件网关日志', kinds: ['mail'], sensors: ['mail', 'pcap'] },
    '/var/log/dns.log': { title: 'DNS 查询日志', kinds: ['dns'], sensors: ['dns', 'pcap'] },
    '/var/log/netflow.log': { title: 'NetFlow 连接日志', kinds: ['flow'], sensors: ['netflow'] },
    '/var/log/edr.json': { title: 'EDR 进程与文件遥测（JSON Lines）', kinds: ['process', 'file'], sensors: ['edr', 'yara'] },
    '/rules/malware.yar': {
      title: 'YARA 规则集（只读）',
      kinds: [],
      sensors: [],
      static: [
        'rule Mimikatz_Credential_Dump',
        '{',
        '    strings:',
        '        $a = "sekurlsa::logonpasswords" ascii nocase',
        '        $b = "lsass.exe" ascii nocase',
        '    condition:',
        '        any of them',
        '}',
        '',
        'rule CobaltStrike_Beacon',
        '{',
        '    strings:',
        '        $a = { 4D 5A 90 00 }',
        '        $b = "beacon.dll" ascii',
        '    condition:',
        '        $a at 0 and $b',
        '}',
        '',
        'rule Ransomware_Note',
        '{',
        '    strings:',
        '        $a = "Your files have been encrypted" ascii nocase',
        '        $b = "bitcoin" ascii nocase',
        '    condition:',
        '        all of them',
        '}',
      ],
    },
  };

  const PROVE_TEXT = {
    flow: '两台主机之间在某个端口建立了连接，持续多久、传了多少字节',
    dns: '谁在什么时候把哪个域名解析到了哪个 IP',
    http: '发起了哪个请求、命中了哪个 URI、返回了什么状态码',
    auth: '哪个账号从哪个 IP 登录、成功还是失败、有没有走 MFA',
    process: '进程树、完整命令行、父进程与落盘路径',
    file: '文件落在哪台机器、什么路径、哈希是多少',
    mail: '谁发给谁、主题、附件名、SPF/DKIM 结果',
  };

  const BLIND_TEXT = {
    flow: '连接里到底传了什么（加密流量只剩元数据）',
    dns: '域名解析之后被用来做什么',
    http: '登录之后的会话内容与非 HTTP 流量',
    auth: '拿到会话票据之后的横向移动',
    process: '内存里加载了什么模块、有没有无文件执行',
    file: '文件是否被执行过',
    mail: '附件里的代码实际会做什么',
  };

  const PLACEHOLDER_RE = /\$\{([a-z_]+)\}/g;
  const ALLOWED_PLACEHOLDERS = new Set([
    'src_ip', 'account', 'user', 'target', 'device', 'event', 'severity', 'stage_name',
  ]);

  function pad2(value) {
    return String(value).padStart(2, '0');
  }

  function stamp(turn, seed) {
    const hour = (22 + Math.max(0, Number(turn) - 1)) % 24;
    const minute = (Number(seed) * 7 + 11) % 60;
    const second = (Number(seed) * 13 + 3) % 60;
    return {
      syslog: `Dec 13 ${pad2(hour)}:${pad2(minute)}:${pad2(second)}`,
      nginx: `13/Dec/2026:${pad2(hour)}:${pad2(minute)}:${pad2(second)} +0800`,
    };
  }

  function seedOf(artifact) {
    const parts = String(artifact.factId || '').split('.');
    const last = Number(parts[parts.length - 1]);
    return (Number.isFinite(last) ? last : 0) + Number(artifact.stageIndex) * 3;
  }

  function substitute(value, event) {
    const account = String((event && event.account) || '');
    const mapping = {
      src_ip: String((event && event.sourceIp) || ''),
      account,
      user: account ? account.split('@')[0] : '',
      target: String((event && event.targetId) || ''),
      device: String((event && event.activeDeviceId) || ''),
      event: String((event && event.name) || ''),
      severity: String((event && event.severity) || 0),
      stage_name: String((event && event.stageName) || ''),
    };
    if (typeof value === 'string') {
      return value.replace(PLACEHOLDER_RE, (match, name) => (
        Object.prototype.hasOwnProperty.call(mapping, name) ? mapping[name] : match
      ));
    }
    if (Array.isArray(value)) return value.map((item) => substitute(item, event));
    if (value && typeof value === 'object') {
      const out = {};
      for (const [key, item] of Object.entries(value)) out[key] = substitute(item, event);
      return out;
    }
    return value;
  }

  function opsTable(ops) {
    const source = ops || (ZDD.data && ZDD.data.ops) || {};
    return (source && source.types) || {};
  }

  function opFor(eventType, ops) {
    const entry = opsTable(ops)[String(eventType)];
    return entry && typeof entry === 'object' ? entry : {};
  }

  class Artifact {
    constructor(options) {
      Object.assign(this, options);
      this.label = this.label || '';
    }

    get sensorName() {
      const sensor = SENSORS[this.sensor];
      return sensor ? sensor.name : this.sensor;
    }

    get kindLabel() {
      return KIND_LABELS[this.kind] || this.kind;
    }

    get(key, fallback) {
      const value = this.fields ? this.fields[key] : undefined;
      if (value === undefined || value === null) return fallback === undefined ? '' : fallback;
      return value;
    }

    summary() {
      const f = this.fields || {};
      if (this.kind === 'flow') {
        const extra = f.tls ? `（TLS，SNI ${f.sni || '-'}）` : '';
        return `${f.src_ip || '?'}:${f.sport || '?'} → ${f.dst_ip || '?'}:${f.dport || '?'}/${f.proto || 'tcp'} ${f.bytes || 0} 字节${extra}`;
      }
      if (this.kind === 'dns') {
        return `${f.client_ip || '?'} 查询 ${f.qname || '?'} ${f.qtype || 'A'} → ${f.answer || '?'}`;
      }
      if (this.kind === 'http') {
        return `${f.client_ip || '?'} ${f.method || 'GET'} ${f.host || ''}${f.uri || '/'} → ${f.status || '?'}`;
      }
      if (this.kind === 'auth') {
        return `${f.user || '?'} 从 ${f.src_ip || '?'} 登录：${f.action || '?'}`;
      }
      if (this.kind === 'process') {
        return `${f.host || '?'} 上 ${f.parent || '?'} 启动 ${f.process || '?'}（pid ${f.pid || '?'}）`;
      }
      if (this.kind === 'file') {
        return `${f.host || '?'} ${f.path || '?'}（${f.event || 'created'}）`;
      }
      if (this.kind === 'mail') {
        const attachment = f.attachment ? `，附件 ${f.attachment}` : '';
        return `${f.from || '?'} → ${f.to || '?'}：《${f.subject || '无主题'}》${attachment}`;
      }
      return this.factId;
    }

    proves() {
      return PROVE_TEXT[this.kind] || '这条证据能证明的事实';
    }

    cannotProve() {
      const extra = BLIND_TEXT[this.kind] || '';
      const sensor = SENSORS[this.sensor];
      if (sensor && sensor.blind && !extra.includes(sensor.blind)) {
        return `${extra}；另外这个传感器本身也看不到：${sensor.blind}`;
      }
      return extra;
    }
  }

  function renderLines(artifact) {
    const seed = seedOf(artifact);
    const t = stamp(artifact.turn, seed);
    const f = artifact.fields || {};
    if (artifact.kind === 'flow') {
      let line = `${t.syslog} ${f.src_ip || '?'}:${f.sport || '?'} -> ${f.dst_ip || '?'}:${f.dport || '?'} `
        + `${f.proto || 'tcp'} ${f.bytes || 0} bytes / ${f.packets || 1} pkts`;
      if (f.tls) line += ` tls sni=${f.sni || '-'}`;
      return [line];
    }
    if (artifact.kind === 'dns') {
      return [`${t.syslog} client ${f.client_ip || '?'}#${f.sport || 53124}: query: ${f.qname || '?'} ${f.qtype || 'A'} -> ${f.answer || '?'}`];
    }
    if (artifact.kind === 'http') {
      return [`${f.client_ip || '?'} - - [${t.nginx}] "${f.method || 'GET'} ${f.uri || '/'} HTTP/1.1" `
        + `${f.status || 200} ${f.size || 0} "-" "${f.user_agent || 'curl/8.5.0'}" host=${f.host || '-'}`];
    }
    if (artifact.kind === 'auth') {
      return [`${t.syslog} ${f.host || 'gw01'} sshd[${2200 + seed}]: ${f.action || 'Failed password'} `
        + `for ${f.user || '?'} from ${f.src_ip || '?'} port ${f.sport || 51234} ssh2`];
    }
    if (artifact.kind === 'process' || artifact.kind === 'file') {
      return [JSON.stringify(Object.assign({ ts: t.syslog }, f))];
    }
    if (artifact.kind === 'mail') {
      const msgid = `${f.src_ip || 'unknown'}-${String(seed).padStart(4, '0')}`;
      const lines = [
        `${t.syslog} mailgw postfix/smtpd[${8000 + seed}]: connect from unknown[${f.src_ip || '?'}]`,
        `${t.syslog} mailgw amavis[${9000 + seed}]: ${msgid} From: ${f.from || '?'} To: ${f.to || '?'} Subject: ${f.subject || '-'}`,
      ];
      if (f.attachment) {
        lines.push(`${t.syslog} mailgw amavis[${9000 + seed}]: ${msgid} Attachment: ${f.attachment} (application/octet-stream)`);
      }
      if (f.spf) {
        lines.push(`${t.syslog} mailgw postfix/policy[${7000 + seed}]: ${msgid} SPF=${f.spf} dkim=${f.dkim || 'none'}`);
      }
      return lines;
    }
    return [artifact.summary()];
  }

  class Telemetry {
    constructor(game, ops) {
      this.game = game;
      this.ops = ops || { types: opsTable() };
      if (!this.ops || !this.ops.types) this.ops = { types: opsTable() };
      this.artifacts = [];
      this.collected = new Set();
      this.labels = new Map();
      this.labelSeq = 0;
    }

    reset() {
      this.artifacts = [];
      this.collected.clear();
      this.labels.clear();
      this.labelSeq = 0;
    }

    stageTurn(event, index) {
      const start = Number(event.startTurn || 1);
      const current = Math.max(1, Number(this.game.turn || 1));
      if (Array.isArray(event.stageTurns) && index < event.stageTurns.length) return Number(event.stageTurns[index]);
      return Math.min(current, start + index);
    }

    buildStage(event, index, assignLabels) {
      const entry = opFor(event.eventType, this.ops);
      const stages = entry.stages || [];
      const spec = stages[index];
      if (!spec || typeof spec !== 'object') return [];
      const currentTurn = Math.max(1, Number(this.game.turn || 1));
      const turn = Math.min(currentTurn, this.stageTurn(event, index));
      const rows = [];
      (spec.artifacts || []).forEach((fact, factIndex) => {
        if (!fact || ALLOWED_KINDS.indexOf(fact.kind) < 0) return;
        const fields = substitute(fact.fields || {}, event);
        const sensors = fact.sensors || (fact.sensor ? [fact.sensor] : []);
        for (const sensor of sensors) {
          if (!SENSORS[sensor]) continue;
          const factId = `${event.eventId}.${index}.${factIndex}`;
          const artifactId = `${factId}.${sensor}`;
          let label = '';
          if (assignLabels) {
            label = this.labels.get(artifactId) || '';
            if (!label) {
              this.labelSeq += 1;
              label = `E-${String(this.labelSeq).padStart(4, '0')}`;
              this.labels.set(artifactId, label);
            }
          }
          const stageName = (event.stages && event.stages[index] && event.stages[index].name) || '';
          rows.push(new Artifact({
            artifactId,
            factId,
            eventId: event.eventId,
            eventName: event.name,
            eventType: event.eventType,
            stageIndex: index,
            stageName,
            kind: String(fact.kind),
            sensor: String(sensor),
            turn,
            fields,
            label,
          }));
        }
      });
      return rows;
    }

    previewStage(event, index) {
      return this.buildStage(event, index, false);
    }

    refresh() {
      const rows = [];
      for (const event of (this.game.events ? this.game.events.events : [])) {
        const entry = opFor(event.eventType, this.ops);
        const stages = entry.stages || [];
        if (!stages.length) continue;
        const last = Math.min(Number(event.stageIndex || 0), stages.length - 1);
        for (let index = 0; index <= last; index += 1) {
          rows.push(...this.buildStage(event, index, true));
        }
      }
      rows.sort((a, b) => (
        a.turn - b.turn
        || String(a.eventId).localeCompare(String(b.eventId))
        || a.stageIndex - b.stageIndex
        || String(a.artifactId).localeCompare(String(b.artifactId))
      ));
      this.artifacts = rows;
    }

    visible() {
      const turn = Math.max(1, Number(this.game.turn || 1));
      return this.artifacts.filter((artifact) => {
        const sensor = SENSORS[artifact.sensor];
        const retention = sensor ? sensor.retention : 1;
        return turn - artifact.turn < retention;
      });
    }

    expired() {
      const turn = Math.max(1, Number(this.game.turn || 1));
      return this.artifacts.filter((artifact) => {
        const sensor = SENSORS[artifact.sensor];
        const retention = sensor ? sensor.retention : 1;
        return turn - artifact.turn >= retention;
      });
    }

    query(filters) {
      const opts = filters || {};
      return this.visible().filter((item) => {
        if (opts.kind && item.kind !== opts.kind) return false;
        if (opts.sensor && item.sensor !== opts.sensor) return false;
        if (opts.eventId && item.eventId !== opts.eventId) return false;
        if (opts.stageIndex !== undefined && item.stageIndex !== opts.stageIndex) return false;
        return true;
      });
    }

    forFile(path) {
      const spec = FILE_SPECS[path];
      if (!spec) return [];
      const kinds = new Set(spec.kinds);
      const sensors = new Set(spec.sensors);
      return this.visible().filter((item) => kinds.has(item.kind) && sensors.has(item.sensor));
    }

    forEvent(eventId) {
      return this.visible().filter((item) => item.eventId === eventId);
    }

    mark(ids) {
      const visibleIds = new Set(this.visible().map((item) => item.artifactId));
      let added = 0;
      for (const id of ids || []) {
        if (visibleIds.has(id) && !this.collected.has(id)) {
          this.collected.add(id);
          added += 1;
        }
      }
      return added;
    }

    findings() {
      const byFact = new Map();
      for (const artifact of this.artifacts) {
        if (!this.collected.has(artifact.artifactId)) continue;
        if (!byFact.has(artifact.factId)) byFact.set(artifact.factId, []);
        byFact.get(artifact.factId).push(artifact);
      }
      const rows = [];
      for (const [factId, group] of byFact) {
        group.sort((a, b) => String(a.sensor).localeCompare(String(b.sensor)));
        const first = group[0];
        rows.push({
          factId,
          label: first.label,
          eventId: first.eventId,
          eventName: first.eventName,
          stage: first.stageIndex + 1,
          turn: first.turn,
          kind: first.kind,
          kindLabel: first.kindLabel,
          summary: first.summary(),
          sensors: group.map((item) => item.sensor),
          labels: group.map((item) => item.label),
          proves: first.proves(),
          cannotProve: first.cannotProve(),
        });
      }
      rows.sort((a, b) => String(a.label).localeCompare(String(b.label)));
      return rows;
    }

    sensorRows() {
      return Object.values(SENSORS).map((sensor) => Object.assign({}, sensor));
    }

    substitute(value, event) {
      return substitute(value, event);
    }

    toState() {
      return {
        collected: Array.from(this.collected).sort(),
        labels: Object.fromEntries(this.labels),
        label_seq: this.labelSeq,
      };
    }

    applyState(state) {
      if (!state || typeof state !== 'object') return;
      this.collected = new Set((state.collected || []).map(String));
      this.labels = new Map(Object.entries(state.labels || {}));
      this.labelSeq = Number(state.label_seq || this.labels.size) || 0;
      this.refresh();
      this.labelSeq = Math.max(this.labelSeq, this.labels.size);
    }
  }

  function describeFile(path) {
    return FILE_SPECS[path] ? FILE_SPECS[path].title : '';
  }

  /** 检查 ops.json 是否覆盖所有事件类型与阶段；返回问题数组（空 = 通过）。 */
  function validateOps(ops, eventTypes) {
    const problems = [];
    const table = (ops && ops.types) || {};
    if (!table || typeof table !== 'object') return ['types 必须是对象'];
    for (const [eventType, stageCount] of Object.entries(eventTypes || {})) {
      const entry = table[eventType];
      if (!entry || typeof entry !== 'object') {
        problems.push(`缺少事件类型：${eventType}`);
        continue;
      }
      const stages = entry.stages;
      if (!Array.isArray(stages)) {
        problems.push(`${eventType}: stages 必须是列表`);
        continue;
      }
      if (stages.length < stageCount) problems.push(`${eventType}: 只有 ${stages.length} 个阶段，事件需要 ${stageCount} 个`);
      stages.slice(0, stageCount).forEach((stage, index) => {
        if (!stage || typeof stage !== 'object') {
          problems.push(`${eventType}[${index}]: 阶段必须是对象`);
          return;
        }
        if (!stage.red || !stage.red.command || !stage.red.why) {
          problems.push(`${eventType}[${index}]: red.command / red.why 缺失`);
        }
        if (!Array.isArray(stage.artifacts) || stage.artifacts.length < 2) {
          problems.push(`${eventType}[${index}]: 证据少于 2 条`);
          return;
        }
        stage.artifacts.forEach((fact, factIndex) => {
          if (!fact || ALLOWED_KINDS.indexOf(fact.kind) < 0) {
            problems.push(`${eventType}[${index}][${factIndex}]: 未知 kind ${fact && fact.kind}`);
          }
          if (!Array.isArray(fact.sensors) || !fact.sensors.length) {
            problems.push(`${eventType}[${index}][${factIndex}]: sensors 必须是非空列表`);
            return;
          }
          for (const sensor of fact.sensors) {
            if (!SENSORS[sensor]) problems.push(`${eventType}[${index}][${factIndex}]: 未知传感器 ${sensor}`);
          }
          const matches = JSON.stringify(fact.fields || {}).match(/\$\{([a-z_]+)\}/g) || [];
          for (const match of matches) {
            const name = match.slice(2, -1);
            if (!ALLOWED_PLACEHOLDERS.has(name)) {
              problems.push(`${eventType}[${index}][${factIndex}]: 未知占位符 \${${name}}`);
            }
          }
        });
      });
    }
    return problems;
  }

  ZDD.Telemetry = Telemetry;
  ZDD.Artifact = Artifact;
  ZDD.realOps = {
    SENSORS,
    SENSOR_ORDER,
    FILE_SPECS,
    ALLOWED_KINDS,
    KIND_LABELS,
    renderLines,
    describeFile,
    validateOps,
    opFor,
    substitute,
  };
})(typeof globalThis !== 'undefined' ? globalThis : this);
