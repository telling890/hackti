/* 实战终端（Real Ops Console）：网页版镜像。
 * 与桌面版 systems/console.py 一一对应：
 *   1. 查询命令不花 AP；处置命令是真实控制点，有真实语法与边界；
 *   2. 每条命令执行完都写「作用链 + 边界 + 证据」；
 *   3. 失败时给真实工具风格的报错，不是「参数错误请重试」。
 */
(function (global) {
  'use strict';
  const ZDD = (global.ZDD = global.ZDD || {});
  const OPS = ZDD.realOps;
  const SENSORS = OPS.SENSORS;
  const FILE_SPECS = OPS.FILE_SPECS;

  const CONTROL_COSTS = {
    firewall: [1, 0],
    waf: [1, 20],
    edr_isolate: [1, 0],
    edr_kill: [2, 0],
    ad: [1, 10],
    dns: [1, 0],
    patch: [2, 30],
    isolate: [1, 0],
    release: [1, 0],
    protect: [1, 0],
  };

  const CONTROL_NAMES = {
    firewall: '防火墙',
    waf: 'WAF',
    ad: '身份管控',
    dns: 'DNS 黑洞',
    patch: '补丁',
    isolate: '网络隔离',
    release: '解除隔离',
    protect: '备份保护',
    edr_isolate: 'EDR 隔离',
    edr_kill: 'EDR 查杀',
  };

  const SERVICE_PORTS = {
    'GW-01': [[22, 'ssh', 'OpenSSH 8.2p1'], [443, 'https', 'nginx 1.18.0']],
    'MAIL-01': [[25, 'smtp', 'Postfix smtpd'], [110, 'pop3', 'Dovecot pop3d'], [143, 'imap', 'Dovecot imapd'], [587, 'submission', 'Postfix smtpd'], [993, 'imaps', 'Dovecot imapd']],
    'WEB-01': [[22, 'ssh', 'OpenSSH 8.2p1'], [80, 'http', 'nginx 1.18.0'], [443, 'https', 'nginx 1.18.0'], [8080, 'http-proxy', 'nginx 1.18.0']],
    'DB-01': [[22, 'ssh', 'OpenSSH 8.2p1'], [3306, 'mysql', 'MySQL 8.0.32']],
    'PC-01': [[135, 'msrpc', 'Microsoft Windows RPC'], [139, 'netbios-ssn', 'Microsoft Windows netbios-ssn'], [445, 'microsoft-ds', 'Microsoft Windows SMB'], [3389, 'ms-wbt-server', 'Microsoft Terminal Services']],
    'PC-02': [[135, 'msrpc', 'Microsoft Windows RPC'], [139, 'netbios-ssn', 'Microsoft Windows netbios-ssn'], [445, 'microsoft-ds', 'Microsoft Windows SMB'], [3389, 'ms-wbt-server', 'Microsoft Terminal Services']],
    'FIN-01': [[135, 'msrpc', 'Microsoft Windows RPC'], [139, 'netbios-ssn', 'Microsoft Windows netbios-ssn'], [445, 'microsoft-ds', 'Microsoft Windows SMB'], [3389, 'ms-wbt-server', 'Microsoft Terminal Services']],
    'BAK-01': [[22, 'ssh', 'OpenSSH 8.2p1'], [873, 'rsync', 'rsync 3.2.7']],
  };

  const PATCHED_VERSIONS = {
    'OpenSSH 8.2p1': 'OpenSSH 9.3p1',
    'nginx 1.18.0': 'nginx 1.24.0',
    'MySQL 8.0.32': 'MySQL 8.0.36',
  };

  const LOCAL_PROCESSES = [
    ['analyst', 2210, 1, 'python3 -m soc.dashboard'],
    ['analyst', 2211, 2210, 'python3 -m soc.telemetry --follow'],
    ['root', 1, 0, '/sbin/init'],
    ['root', 812, 1, '/usr/sbin/sshd -D'],
    ['analyst', 3301, 1, 'vim /home/analyst/notes/shift.md'],
    ['analyst', 3302, 1, 'tail -f /var/log/auth.log'],
  ];

  const WHOIS_DATA = [
    ['198.51.100.', '198.51.100.0/24', 'AS64500', 'EXAMPLE-NET', 'TEST-NET-2, RFC 5737（本游戏虚构）'],
    ['203.0.113.', '203.0.113.0/24', 'AS64501', 'EXAMPLE-CORP', 'TEST-NET-3, RFC 5737（本游戏虚构）'],
    ['192.0.2.', '192.0.2.0/24', 'AS64502', 'EXAMPLE-EDGE', 'TEST-NET-1, RFC 5737（本游戏虚构）'],
  ];

  const USAGE = {
    grep: 'grep [-i] [-v] [-n] [-c] 模式 文件...',
    tail: 'tail [-n N] [文件]',
    head: 'head [-n N] [文件]',
    tcpdump: 'tcpdump [-nn] [-A] [host IP | port N | tcp | udp] ...',
    tshark: "tshark -r capture.pcap [-Y '显示过滤']",
    dig: 'dig 域名 | dig -x IP',
    nmap: 'nmap -sV -p 22,80,443 目标',
    yara: 'yara -r /rules/malware.yar 主机|路径',
    iptables: 'iptables -A INPUT -s IP [-p tcp --dport N] -j DROP',
    waf: 'waf rule request-uri contains /路径 deny ｜ waf block /路径',
    edr: 'edr isolate 主机 ｜ edr kill 主机 [pid] ｜ edr scan 主机',
    ad: 'ad disable 账号 ｜ ad revoke 账号',
    dns: 'dns sinkhole 域名',
    patch: 'patch 主机 [包名]',
    osqueryi: "osqueryi \"select * from processes where host='PC-01'\"",
  };

  const MANUALS = {
    sensors: ['sensors —— 看传感器清单：每个传感器看得到 / 看不到什么、保留几回合。', '用法：sensors', '先看这个再查日志：没有采集，就没有证据。'],
    files: ['files —— 列出可查的日志文件与内容概览。', '用法：files'],
    findings: ['findings —— 证据板：你查过并记录下来的事实，按传感器标注来源。', '用法：findings'],
    grep: ['grep [-i] [-v] [-n] [-c] 模式 文件...', '  -i 忽略大小写；-v 反向匹配；-n 行号；-c 只数条数。', '模式是正则：grep -iE "failed|invalid" /var/log/auth.log', '真实教训：关键字猜错，日志就在你眼前你也看不见。'],
    tail: ['tail [-n N] 文件', '看文件末尾 N 行（默认 10）。常配合管道用。'],
    head: ['head [-n N] 文件', '看文件开头 N 行。'],
    cat: ['cat 文件...', '把一个或多个文件原样打出来。'],
    tcpdump: ['tcpdump [-nn] [-A] [过滤表达式]', '  过滤：host 1.2.3.4；src/dst host；port 443；src/dst port；tcp；udp；用 and 连接。', '  -A 打印明文载荷；没有 -A 只能看到五元组和长度。', '  只有 netflow / pcap 有数据；TLS 流量看不到内容。'],
    tshark: ['tshark -r capture.pcap [-Y "显示过滤"]', '  ip.addr == 198.51.100.23；tcp.port == 443；dns.qry.name contains "example"。', '  BPF 是抓包过滤，显示过滤是解析后过滤，两者语法不同。'],
    dig: ['dig 域名 [+short] ｜ dig -x IP', '查 DNS 记录。DNS 是攻击链里最便宜、最常被忽略的证据。'],
    nmap: ['nmap -sV -p 端口 目标', '  例：nmap -sV -p 22,80,443 203.0.113.10；端口写 - 表示全量。', '  你看到的版本指纹，就是攻击者眼里的入口清单。'],
    ps: ['ps aux', '看你自己这台值班机的进程；被入侵主机的进程要用 EDR / osqueryi 查。'],
    osqueryi: ['osqueryi "select pid, parent, cmdline from processes where host=\'PC-01\'"', '端点 SQL：支持 from processes，可加 where host=\'X\' / pid=数字。'],
    netstat: ['netstat -antp', '看当前连接与监听端口（Proto / Local / Foreign / State）。'],
    yara: ['yara -r /rules/malware.yar 目标', '用规则扫样本；目标可以是主机 ID 或文件路径。'],
    whois: ['whois IP', '查归属；本游戏用文档保留段，归属信息是虚构的。'],
    iptables: ['iptables -A INPUT -s IP [-p tcp --dport 端口] -j DROP', '  真实语义：在 L3/L4 按源 IP（和端口）丢包。', '  挡不住：换 IP、域名前置、已经建立的其它通道。'],
    nft: ['nft add rule ip filter input ip saddr IP [tcp dport N] drop', 'nftables 版本的防火墙规则。'],
    ufw: ['ufw deny from IP [to any port N]', 'ufw 是 iptables 的前端，语义一样。'],
    waf: ['waf rule request-uri contains /路径 deny ｜ waf block /路径', '  真实语义：HTTP L7 检查请求行/URI，命中就返回 403。', '  挡不住：加密隧道、非 HTTP 流量、换路径或编码。'],
    edr: ['edr isolate 主机 —— 终端网络隔离（保留管理通道）', 'edr kill 主机 [pid] —— 终止恶意进程并清持久化（要求先控制）', '  真实语义：EDR 看进程树与命令行；GW-01 没有代理。'],
    ad: ['ad disable 账号 ｜ ad revoke 账号', '  真实语义：禁用账号 / 吊销全部会话；挡不住本地账号与已签发的票据。'],
    dns: ['dns sinkhole 域名', '把域名解析到黑洞地址；只对走域名解析的 C2 有效。'],
    patch: ['patch 主机 [包名]', '打补丁修漏洞面；补丁不清马——已落地的后门要另外清。'],
    isolate: ['isolate 主机', '网络隔离：整台主机断网，业务会受影响。'],
    release: ['release 主机', '解除隔离，恢复业务。'],
    protect: ['protect backup', '把备份服务器切到离线保护，降低勒索损失。'],
    red: ['red [序号] —— 攻击者视角复盘：用了什么工具、什么命令、为什么成功。', 'red next —— 只看下一阶段的预兆（不给答案，练预判）。'],
    mitre: ['mitre —— 当前攻击链的 ATT&CK 战术/技术映射。'],
    why: ['why —— 作用来源：每一步留下了什么、证明了什么、攻击为什么成功。'],
    status: ['status —— 回合、行动点、资金与活动事件。'],
    help: ['help [命令] —— 命令列表；help grep 等价于 man grep。'],
  };

  function line(text, style, artifact) {
    return { text: String(text === undefined || text === null ? '' : text), style: style || 'out', artifact: artifact || '' };
  }

  function splitPipeline(text) {
    const parts = [];
    let current = '';
    let quote = '';
    for (const char of String(text)) {
      if (char === '"' || char === "'") {
        quote = quote === char ? '' : (quote || char);
        current += char;
      } else if (char === '|' && !quote) {
        parts.push(current.trim());
        current = '';
      } else {
        current += char;
      }
    }
    parts.push(current.trim());
    if (parts.some((part) => !part)) throw new Error("syntax error near unexpected token `|'");
    return parts;
  }

  function tokenize(text) {
    const tokens = [];
    let current = '';
    let quote = '';
    let started = false;
    for (let index = 0; index < text.length; index += 1) {
      const char = text[index];
      if (quote) {
        if (char === quote) {
          quote = '';
        } else if (char === '\\' && quote === '"' && index + 1 < text.length) {
          index += 1;
          current += text[index];
        } else {
          current += char;
        }
        started = true;
        continue;
      }
      if (char === '"' || char === "'") {
        quote = char;
        started = true;
        continue;
      }
      if (char === '\\' && index + 1 < text.length) {
        index += 1;
        current += text[index];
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

  class RealConsole {
    constructor(game) {
      this.game = game;
      this.telemetry = new ZDD.Telemetry(game);
      this.rules = [];
      this.ruleSeq = 0;
      this.history = [];
      this.lastError = null;
      this.handlers = {
        help: this.cmdHelp, man: this.cmdMan,
        sensors: this.cmdSensors, files: this.cmdFiles, findings: this.cmdFindings,
        status: this.cmdStatus, date: this.cmdDate, red: this.cmdRed, mitre: this.cmdMitre,
        why: this.cmdWhy, clear: this.cmdClear, exit: this.cmdExit,
        grep: this.cmdGrep, tail: this.cmdTail, head: this.cmdHead, cat: this.cmdCat,
        wc: this.cmdWc, sort: this.cmdSort, uniq: this.cmdUniq, cut: this.cmdCut,
        tcpdump: this.cmdTcpdump, tshark: this.cmdTshark, dig: this.cmdDig,
        nmap: this.cmdNmap, ps: this.cmdPs, osqueryi: this.cmdOsqueryi,
        netstat: this.cmdNetstat, yara: this.cmdYara, whois: this.cmdWhois,
        iptables: this.cmdIptables, nft: this.cmdNft, ufw: this.cmdUfw,
        waf: this.cmdWaf, edr: this.cmdEdr, ad: this.cmdAd, dns: this.cmdDns,
        patch: this.cmdPatch, isolate: this.cmdIsolate, release: this.cmdRelease,
        protect: this.cmdProtect,
      };
      this.aliases = {
        '?': 'help', cls: 'clear', quit: 'exit', dir: 'files', ls: 'files',
        日志: 'files', 传感器: 'sensors', 证据: 'findings', 红队: 'red', 状态: 'status', 说明: 'man',
      };
    }

    reset() {
      this.rules = [];
      this.ruleSeq = 0;
      this.telemetry.reset();
    }

    run(text) {
      const raw = String(text === undefined || text === null ? '' : text).trim();
      if (!raw) return [];
      this.history.push(raw);
      if (this.history.length > 200) this.history.shift();
      this.telemetry.refresh();
      let segments;
      try {
        segments = splitPipeline(raw);
      } catch (error) {
        return [line(`bash: ${error.message}`, 'err')];
      }
      let stdin = [];
      let result = [];
      for (const segment of segments) {
        let argv;
        try {
          argv = tokenize(segment);
        } catch (error) {
          return [line(`bash: ${error.message}`, 'err')];
        }
        if (!argv.length) continue;
        result = this.dispatch(argv, stdin);
        stdin = result.filter((item) => ['out', 'dim', 'warn', 'ok', 'hint'].includes(item.style));
      }
      const ids = result.filter((item) => item.artifact).map((item) => item.artifact);
      if (ids.length) this.telemetry.mark(ids);
      return result;
    }

    dispatch(argv, stdin) {
      let name = String(argv[0] || '').toLowerCase();
      name = this.aliases[name] || name;
      const handler = this.handlers[name];
      if (!handler) {
        return [line(`bash: ${argv[0]}: command not found`, 'err'), line('输入 help 看可用命令。', 'hint')];
      }
      try {
        return handler.call(this, argv.slice(1), stdin) || [];
      } catch (error) {
        if (error && error.usage) {
          const out = [line(`${name}: ${error.message}`, 'err')];
          if (USAGE[name]) out.push(line(`用法：${USAGE[name]}`, 'hint'));
          return out;
        }
        this.lastError = error;
        return [line(`${name}: 执行失败（${error && error.name ? error.name : 'Error'}）`, 'err')];
      }
    }

    usage(message) {
      const error = new Error(message);
      error.usage = true;
      return error;
    }

    turn() {
      return Number(this.game.turn || 1);
    }

    // ----------------------------------------------------------------
    // 基础信息
    // ----------------------------------------------------------------
    cmdClear() { return [line('', 'clear')]; }

    cmdExit() { return [line('', 'exit')]; }

    cmdHelp(args) {
      if (args.length) return this.cmdMan(args);
      return [
        line('实战终端：传感器 → 证据 → 工具 → 控制点', 'head'),
        line('查询：sensors files findings status date red mitre why'),
        line('取证：grep tail head cat wc sort uniq cut tcpdump tshark dig nmap ps osqueryi netstat yara whois'),
        line('处置：iptables nft ufw waf edr ad dns patch isolate release protect'),
        line('其他：help man clear exit'),
        line("管道：grep -i failed /var/log/auth.log | tail -n 5 | cut -d' ' -f1-4", 'hint'),
        line('先输入 sensors 看「你能看到什么」，再决定查哪里。', 'hint'),
      ];
    }

    cmdMan(args) {
      if (!args.length) return [line('man 后面跟命令名，例如：man tcpdump', 'hint')];
      const text = MANUALS[String(args[0]).toLowerCase()];
      if (!text) return [line(`man: 没有 ${args[0]} 的手册页`, 'err')];
      return text.map((item, index) => line(item, index ? 'dim' : 'head'));
    }

    cmdSensors() {
      const out = [line(`传感器清单（当前第 ${this.turn()} 回合）`, 'head')];
      for (const sensor of Object.values(SENSORS)) {
        out.push(line(`${sensor.id.padEnd(8, ' ')} ${sensor.name}（保留 ${sensor.retention} 回合）`, 'ok'));
        out.push(line(`  覆盖：${sensor.coverage}`, 'dim'));
        out.push(line(`  看得到：${sensor.sees}`));
        out.push(line(`  看不到：${sensor.blind}`, 'warn'));
      }
      out.push(line('保留期是硬约束：pcap 只留 2 回合，错过就永远看不到载荷。', 'hint'));
      return out;
    }

    cmdFiles() {
      const out = [line('可查的日志文件（数量 = 当前还能查到的证据行）', 'head')];
      for (const [path, spec] of Object.entries(FILE_SPECS)) {
        const count = spec.static ? `${spec.static.length} 行（静态规则）` : `${this.telemetry.forFile(path).length} 条证据`;
        out.push(line(`  ${path.padEnd(28, ' ')} ${spec.title}  ·  ${count}`));
      }
      if (this.telemetry.expired().length) {
        const sensors = Array.from(new Set(this.telemetry.expired().map((item) => item.sensor))).sort();
        out.push(line(`另有 ${this.telemetry.expired().length} 条证据已超出保留期（${sensors.join('、')}），查不到了。`, 'warn'));
      }
      return out;
    }

    cmdFindings() {
      const rows = this.telemetry.findings();
      if (!rows.length) {
        return [line('证据板还是空的。', 'warn'), line('用 grep / tcpdump / dig / osqueryi 查到的行会自动进入证据板。', 'hint')];
      }
      const out = [line(`证据板（${rows.length} 条事实）`, 'head')];
      for (const row of rows) {
        out.push(line(`${row.label}  [${row.kindLabel}]  ${row.eventName} · 阶段${row.stage} · 第${row.turn}回合 · ${row.sensors.join('、')}`, 'ok'));
        out.push(line(`  事实：${row.summary}`));
        out.push(line(`  能证明：${row.proves}`, 'dim'));
        out.push(line(`  不能证明：${row.cannotProve}`, 'warn'));
      }
      return out;
    }

    cmdStatus() {
      const player = this.game.player;
      const active = this.game.events.events.filter((event) => event.isActive);
      const out = [
        line(`回合 ${this.turn()}/10（${ZDD.clockText(this.turn())}）  AP ${player.actionPoints}  资金 ¥${player.funds}`, 'head'),
        line(`活动事件 ${active.length} 条，已下发控制规则 ${this.rules.length} 条`),
      ];
      for (const event of active) {
        out.push(line(`  ${event.eventId}  ${event.name}  ${event.progressText}  ${event.statusText}`));
      }
      return out;
    }

    cmdDate() {
      const left = Math.max(0, 10 - this.turn());
      return [line(`值班时间 ${ZDD.clockText(this.turn())}，还剩 ${left} 个回合。`)];
    }

    // ----------------------------------------------------------------
    // 红队视角
    // ----------------------------------------------------------------
    entryFor(event) {
      return OPS.opFor(event.eventType, this.telemetry.ops);
    }

    cmdRed(args) {
      const events = this.game.events.events;
      if (!events.length) return [line('现在没有可以复盘的事件。', 'warn')];
      if (args.length && ['next', 'next-stage'].includes(args[0])) {
        return this.redNext(events);
      }
      const out = [line('红队视角（只读复盘：攻击者做了什么、为什么能成）', 'head')];
      for (const event of events) {
        const stages = this.entryFor(event).stages || [];
        if (!stages.length) continue;
        const last = Math.min(Number(event.stageIndex || 0), stages.length - 1);
        out.push(line(`[${event.eventId}] ${event.name} · 阶段 ${last + 1}/${stages.length}`, 'ok'));
        for (let index = 0; index <= last; index += 1) {
          const stage = stages[index] || {};
          const red = stage.red || {};
          out.push(line(`  [${index + 1}] ${stage.tactic || ''} · ${stage.technique || ''}`, 'head'));
          out.push(line(`      $ ${OPS.substitute(red.command || '（未记录命令）', event)}`, 'cmd'));
          out.push(line(`      为什么成功：${red.why || ''}`, 'dim'));
          let arts = this.telemetry.visible().filter((item) => item.eventId === event.eventId && item.stageIndex === index);
          if (!arts.length) arts = this.telemetry.previewStage(event, index);
          if (arts.length) {
            out.push(line(`      留下：${arts.slice(0, 3).map((item) => `${item.kindLabel} ${item.label || '（未编号）'}`).join('；')}`, 'dim'));
          }
        }
      }
      out.push(line('红队只读：它不改变战局，只让你看见「攻击为什么能成」。', 'hint'));
      return out;
    }

    redNext(events) {
      const out = [line('下一阶段的预兆（只给迹象，不给答案）', 'head')];
      const list = Array.isArray(events) ? events : [events];
      for (const event of list) {
        const stages = this.entryFor(event).stages || [];
        const index = Number(event.stageIndex || 0) + 1;
        if (index >= stages.length) {
          out.push(line(`[${event.eventId}] 已经到最终阶段。`, 'warn'));
          continue;
        }
        out.push(line(`[${event.eventId}] 下一阶段：${stages[index].tactic || ''} · ${stages[index].technique || ''}`, 'ok'));
        for (const artifact of this.telemetry.previewStage(event, index).slice(0, 3)) {
          out.push(line(`  预计出现：${artifact.summary()}`, 'dim'));
        }
      }
      return out;
    }

    cmdMitre() {
      const out = [line('ATT&CK 映射（本局攻击链）', 'head')];
      for (const event of this.game.events.events) {
        const entry = this.entryFor(event);
        const stages = entry.stages || [];
        if (!stages.length) continue;
        const last = Math.min(Number(event.stageIndex || 0), stages.length - 1);
        out.push(line(`[${event.eventId}] ${event.name}`, 'ok'));
        out.push(line(`  ${stages.slice(0, last + 1).map((stage) => stage.technique || '').join(' → ')}`));
        if (Array.isArray(entry.mitre) && entry.mitre.length) {
          out.push(line(`  整链技术：${entry.mitre.join(', ')}`, 'dim'));
        }
      }
      return out;
    }

    cmdWhy() {
      const out = [line('作用来源：每一步留下了什么证据、为什么能成', 'head')];
      for (const event of this.game.events.events) {
        if (event.eradicated) continue;
        const stages = this.entryFor(event).stages || [];
        if (!stages.length) continue;
        const index = Math.min(Number(event.stageIndex || 0), stages.length - 1);
        const stage = stages[index] || {};
        out.push(line(`[${event.eventId}] ${event.name} 当前阶段 ${index + 1}/${stages.length}：${event.stageName}`, 'ok'));
        out.push(line(`  攻击工具：${(stage.red && stage.red.tool) || '?'}`, 'dim'));
        out.push(line(`  为什么成功：${(stage.red && stage.red.why) || ''}`, 'warn'));
        const arts = this.telemetry.visible().filter((item) => item.eventId === event.eventId && item.stageIndex === index);
        if (!arts.length) {
          out.push(line('  当前可见证据：无（传感器没覆盖 / 超出保留期 / 还没查）', 'warn'));
        } else {
          out.push(line('  当前可见证据：', 'dim'));
          for (const artifact of arts.slice(0, 6)) {
            out.push(line(`    ${artifact.label} ${artifact.sensorName}：${artifact.summary()}`, 'out', artifact.artifactId));
          }
        }
        out.push(line(`  结论边界：${arts.length ? arts[0].cannotProve() : '没有证据就没有结论'}`, 'hint'));
      }
      return out;
    }

    // ----------------------------------------------------------------
    // 文件与文本工具
    // ----------------------------------------------------------------
    fileLines(path) {
      const spec = FILE_SPECS[path];
      if (!spec) return null;
      if (Array.isArray(spec.static)) return spec.static.map((text) => ({ text, artifact: '' }));
      const rows = [];
      for (const artifact of this.telemetry.forFile(path)) {
        for (const text of OPS.renderLines(artifact)) rows.push({ text, artifact: artifact.artifactId });
      }
      return rows;
    }

    read(files, stdin) {
      const rows = [];
      const errors = [];
      if (!files.length) {
        for (const item of stdin) rows.push({ text: item.text, artifact: item.artifact || '', path: '' });
        return [rows, errors];
      }
      for (const path of files) {
        const data = this.fileLines(path);
        if (data === null) {
          errors.push(line(`grep: ${path}: No such file or directory`, 'err'));
          continue;
        }
        for (const item of data) rows.push({ text: item.text, artifact: item.artifact, path });
      }
      return [rows, errors];
    }

    parseGrepFlags(args) {
      const flags = {};
      const rest = [];
      for (const token of args) {
        if (token.startsWith('-') && token.length > 1 && token !== '-') {
          for (const char of token.slice(1)) {
            if (!'ivncEH'.includes(char)) throw this.usage(`invalid option -- '${char}'`);
            flags[char] = true;
          }
          continue;
        }
        rest.push(token);
      }
      return [flags, rest];
    }

    cmdGrep(args, stdin) {
      const [flags, rest] = this.parseGrepFlags(args);
      if (!rest.length) throw this.usage('缺少模式');
      const pattern = rest[0];
      const files = rest.slice(1);
      let regex;
      try {
        regex = new RegExp(pattern, flags.i ? 'i' : '');
      } catch (error) {
        return [line(`grep: 非法正则：${error.message}`, 'err')];
      }
      const [rows, errors] = this.read(files, stdin);
      const matched = [];
      for (const item of rows) {
        let hit = regex.test(item.text);
        if (flags.v) hit = !hit;
        if (hit) matched.push(item);
      }
      const out = errors.slice();
      if (flags.c) {
        if (files.length > 1) {
          const counts = {};
          for (const item of matched) counts[item.path] = (counts[item.path] || 0) + 1;
          for (const path of files) {
            if (this.fileLines(path) !== null) out.push(line(`${path}:${counts[path] || 0}`));
          }
        } else {
          out.push(line(String(matched.length)));
        }
        return out;
      }
      matched.forEach((item, index) => {
        const prefix = (files.length > 1 ? `${item.path}:` : '') + (flags.n ? `${index + 1}:` : '');
        out.push(line(prefix + item.text, 'out', item.artifact));
      });
      if (!matched.length && !errors.length) out.push(line('（没有匹配的行）', 'dim'));
      return out;
    }

    slice(args, stdin, tail) {
      let count = 10;
      const files = [];
      let index = 0;
      while (index < args.length) {
        const token = args[index];
        if (token === '-n' && index + 1 < args.length) {
          count = Number(args[index + 1]);
          if (!Number.isFinite(count)) throw this.usage('行数必须是整数');
          index += 2;
          continue;
        }
        if (token.startsWith('-n') && /^\d+$/.test(token.slice(2))) {
          count = Number(token.slice(2));
          index += 1;
          continue;
        }
        if (token.startsWith('-') && token !== '-') throw this.usage(`invalid option -- '${token}'`);
        files.push(token);
        index += 1;
      }
      const [rows, errors] = this.read(files, stdin);
      if (!rows.length) return errors.length ? errors : [line('', 'dim')];
      const chunk = tail ? rows.slice(-count) : rows.slice(0, count);
      return chunk.map((item) => line(item.text, 'out', item.artifact));
    }

    cmdTail(args, stdin) { return this.slice(args, stdin, true); }

    cmdHead(args, stdin) { return this.slice(args, stdin, false); }

    cmdCat(args, stdin) {
      const [rows, errors] = this.read(args, stdin);
      const out = errors.slice();
      for (const item of rows) out.push(line((args.length > 1 ? `${item.path}: ` : '') + item.text, 'out', item.artifact));
      return out;
    }

    cmdWc(args, stdin) {
      const files = args.filter((item) => !item.startsWith('-'));
      const [rows, errors] = this.read(files, stdin);
      const out = errors.slice();
      if (files.length) {
        for (const path of files) {
          const data = this.fileLines(path);
          if (data !== null) out.push(line(`${String(data.length).padStart(6, ' ')} ${path}`));
        }
      } else {
        out.push(line(String(rows.length).padStart(6, ' ')));
      }
      return out;
    }

    cmdSort(args, stdin) {
      const files = args.filter((item) => !item.startsWith('-'));
      const [rows, errors] = this.read(files, stdin);
      rows.sort((a, b) => String(a.text).localeCompare(String(b.text)));
      return errors.concat(rows.map((item) => line(item.text, 'out', item.artifact)));
    }

    cmdUniq(args, stdin) {
      const counting = args.includes('-c');
      const files = args.filter((item) => !item.startsWith('-'));
      const [rows, errors] = this.read(files, stdin);
      const out = errors.slice();
      let last = null;
      let count = 0;
      for (const item of rows.concat([{ text: '\u0000', artifact: '' }])) {
        if (item.text === last) {
          count += 1;
          continue;
        }
        if (last !== null) out.push(line(counting ? `${String(count).padStart(7, ' ')} ${last}` : last, 'out', item.artifact));
        last = item.text;
        count = 1;
      }
      return out;
    }

    cmdCut(args, stdin) {
      let delimiter = ' ';
      let fields = [1];
      const files = [];
      let index = 0;
      while (index < args.length) {
        const token = args[index];
        if (token === '-d' && index + 1 < args.length) {
          delimiter = args[index + 1];
          index += 2;
          continue;
        }
        if (token === '-f' && index + 1 < args.length) {
          fields = args[index + 1].split(',').map((part) => Number(part));
          if (fields.some((item) => !Number.isFinite(item))) throw this.usage('字段列表无效');
          index += 2;
          continue;
        }
        files.push(token);
        index += 1;
      }
      const [rows, errors] = this.read(files, stdin);
      const out = errors.slice();
      for (const item of rows) {
        const parts = String(item.text).split(delimiter);
        out.push(line(fields.map((number) => (number >= 1 && number <= parts.length ? parts[number - 1] : '')).join(delimiter), 'out', item.artifact));
      }
      return out;
    }

    // ----------------------------------------------------------------
    // 网络取证
    // ----------------------------------------------------------------
    bpfMatch(artifact, tokens) {
      if (artifact.kind !== 'flow') return false;
      const f = artifact.fields || {};
      const src = String(f.src_ip || '');
      const dst = String(f.dst_ip || '');
      const port = Number(f.dport || 0);
      let index = 0;
      while (index < tokens.length) {
        const token = tokens[index];
        if (token === 'and') {
          index += 1;
          continue;
        }
        if ((token === 'src' || token === 'dst') && ['host', 'port'].includes(tokens[index + 1])) {
          const kind = tokens[index + 1];
          const value = tokens[index + 2];
          if (kind === 'host') {
            if (token === 'src' && src !== value) return false;
            if (token === 'dst' && dst !== value) return false;
          } else if (port !== Number(value)) {
            return false;
          }
          index += 3;
          continue;
        }
        if (['host', 'port'].includes(token)) {
          const value = tokens[index + 1];
          if (token === 'host' && value !== src && value !== dst) return false;
          if (token === 'port' && port !== Number(value)) return false;
          index += 2;
          continue;
        }
        if (token === 'tcp' || token === 'udp') {
          if (String(f.proto || 'tcp').toLowerCase() !== token) return false;
          index += 1;
          continue;
        }
        throw this.usage(`不支持的过滤表达式：${token}`);
      }
      return true;
    }

    stampOf(artifact) {
      const hour = (22 + Math.max(0, Number(artifact.turn) - 1)) % 24;
      const minute = (Number(artifact.stageIndex) * 7 + 14) % 60;
      const second = (Number(artifact.stageIndex) * 13 + 7) % 60;
      return `${String(hour).padStart(2, '0')}:${String(minute).padStart(2, '0')}:${String(second).padStart(2, '0')}.${String((Number(artifact.stageIndex) * 137) % 900 + 100000)}`;
    }

    hexdump(text) {
      const bytes = Array.from(String(text).slice(0, 16)).map((char) => char.charCodeAt(0));
      const hexed = bytes.map((byte) => byte.toString(16).padStart(2, '0')).join(' ');
      return `${hexed.padEnd(48, ' ')}  ${String(text).slice(0, 16)}`;
    }

    cmdTcpdump(args) {
      const showPayload = args.includes('-A') || args.includes('-X');
      let tokens = args.filter((item) => !item.startsWith('-'));
      if (args.includes('-i')) {
        const at = args.indexOf('-i');
        tokens = args.filter((item, index) => index !== at && index !== at + 1 && !item.startsWith('-'));
      }
      const rows = this.telemetry.visible().filter((item) => item.kind === 'flow');
      const matched = rows.filter((item) => this.bpfMatch(item, tokens));
      const out = [
        line('tcpdump: verbose output suppressed, use -v or -vv for full protocol decode', 'dim'),
        line('listening on any, link-type LINUX_SLL (Linux cooked v1), capture size 262144 bytes', 'dim'),
      ];
      for (const artifact of matched) {
        const f = artifact.fields || {};
        const flags = f.flags === undefined ? '[S]' : String(f.flags);
        out.push(line(`${this.stampOf(artifact)} IP ${f.src_ip || '?'}.${f.sport || '?'} > ${f.dst_ip || '?'}.${f.dport || '?'}: `
          + `Flags ${flags}, seq ${100000 + matched.length}, win 64240, length ${f.bytes || 0}`, 'out', artifact.artifactId));
        if (showPayload) {
          const payload = String(f.payload || '');
          if (payload && !f.tls) {
            out.push(line(`        0x0000:  ${this.hexdump(payload).slice(0, 64)}`, 'dim', artifact.artifactId));
            out.push(line(`        ${payload.slice(0, 80)}`, 'warn', artifact.artifactId));
          } else if (f.tls) {
            out.push(line('        0x0000:  1603 0102 0001 0000  ...   （TLS 握手，之后是密文）', 'dim'));
          } else {
            out.push(line('        （没有载荷：netflow 只记录元数据，抓包已超出保留期）', 'dim'));
          }
        }
      }
      out.push(line(`${matched.length} packets captured`, 'dim'));
      if (!matched.length) out.push(line('（过滤器没有命中任何当前可见流量）', 'hint'));
      return out;
    }

    displayMatch(artifact, expression) {
      if (!expression || !expression.trim()) return true;
      const f = artifact.fields || {};
      const text = expression.trim();
      const tests = [
        ['ip.addr', (value) => [f.src_ip, f.dst_ip, f.client_ip].map(String).includes(value)],
        ['ip.src', (value) => String(f.src_ip || f.client_ip || '') === value],
        ['ip.dst', (value) => String(f.dst_ip || f.host || '') === value],
        ['tcp.port', (value) => String(f.dport || '') === value],
        ['udp.port', (value) => String(f.dport || '') === value],
        ['dns.qry.name', (value) => String(f.qname || '').toLowerCase().includes(value.toLowerCase())],
        ['http.request.uri', (value) => String(f.uri || '').toLowerCase().includes(value.toLowerCase())],
        ['http.host', (value) => String(f.host || '').toLowerCase().includes(value.toLowerCase())],
        ['tls.handshake.extensions_server_name', (value) => String(f.sni || '').toLowerCase().includes(value.toLowerCase())],
      ];
      for (const [key, test] of tests) {
        if (!text.startsWith(key)) continue;
        let rest = text.slice(key.length).trim();
        for (const operator of ['==', 'contains', 'matches']) {
          if (rest.startsWith(operator)) {
            rest = rest.slice(operator.length).trim();
            break;
          }
        }
        const value = rest.replace(/^["']|["']$/g, '');
        return Boolean(value) && test(value);
      }
      return true;
    }

    cmdTshark(args) {
      let display = '';
      const at = args.indexOf('-Y');
      if (at >= 0) {
        if (at + 1 >= args.length) throw this.usage('-Y 缺少显示过滤表达式');
        display = args[at + 1];
      }
      const rows = this.telemetry.visible().filter((item) => item.sensor === 'pcap');
      const matched = rows.filter((item) => this.displayMatch(item, display));
      const out = [line("Capturing on 'any'", 'dim')];
      matched.forEach((artifact, index) => {
        const f = artifact.fields || {};
        const frame = index + 1;
        if (artifact.kind === 'flow') {
          out.push(line(`${String(frame).padStart(5, ' ')} ${(frame * 0.001).toFixed(6).padStart(9, ' ')} ${f.src_ip} → ${f.dst_ip} `
            + `TCP ${f.bytes || 0} ${f.sport} → ${f.dport} [${f.tls ? 'TLS' : 'TCP'}] `
            + `${f.sni ? `SNI=${f.sni}` : ''}`, 'out', artifact.artifactId));
        } else if (artifact.kind === 'dns') {
          out.push(line(`${String(frame).padStart(5, ' ')} ${(frame * 0.001).toFixed(6).padStart(9, ' ')} ${f.client_ip} → 10.0.1.2 `
            + `DNS 74 Standard query 0x${String(1000 + frame).padStart(4, '0')} ${f.qname} ${f.qtype || 'A'}`, 'out', artifact.artifactId));
        } else if (artifact.kind === 'http') {
          out.push(line(`${String(frame).padStart(5, ' ')} ${(frame * 0.001).toFixed(6).padStart(9, ' ')} ${f.client_ip} → ${f.host} `
            + `HTTP 412 ${f.method || 'GET'} ${f.uri} → ${f.status}`, 'out', artifact.artifactId));
        } else if (artifact.kind === 'mail') {
          out.push(line(`${String(frame).padStart(5, ' ')} ${(frame * 0.001).toFixed(6).padStart(9, ' ')} ${f.src_ip} → 25 `
            + `SMTP 512 MAIL FROM:<${f.from}> RCPT TO:<${f.to}>`, 'out', artifact.artifactId));
        }
      });
      out.push(line(`${matched.length} packets shown`, 'dim'));
      if (display && !matched.length) out.push(line('（显示过滤没有命中；注意 tshark 是解析后过滤，语法与 tcpdump 不同）', 'hint'));
      return out;
    }

    cmdDig(args) {
      const short = args.includes('+short');
      const reverse = args.includes('-x');
      let qtype = 'A';
      let skipIndex = -1;
      const typeAt = args.indexOf('-t');
      if (typeAt >= 0) {
        if (typeAt + 1 >= args.length) throw this.usage('-t 缺少记录类型');
        skipIndex = typeAt + 1;
        qtype = String(args[skipIndex]).toUpperCase();
      }
      const names = args.filter((item, index) => index !== skipIndex && !item.startsWith('+') && !item.startsWith('-'));
      if (!names.length) throw this.usage('缺少域名或 IP');
      const target = names[0];
      const rows = this.telemetry.visible().filter((item) => item.kind === 'dns');
      if (reverse) {
        const matched = rows.filter((item) => String((item.fields || {}).answer || '') === target);
        if (!matched.length) return [line(';; no PTR record found（反查无结果；也可能是日志已超出保留期）', 'warn')];
        const out = [line(';; QUESTION SECTION:', 'dim'), line(`;${target}.in-addr.arpa. IN PTR`)];
        for (const artifact of matched) out.push(line(`${target}.in-addr.arpa. 300 IN PTR ${artifact.fields.qname}`, 'out', artifact.artifactId));
        return out;
      }
      const matched = rows.filter((item) => String((item.fields || {}).qname || '').toLowerCase() === target.toLowerCase()
        && String((item.fields || {}).qtype || 'A').toUpperCase() === qtype);
      if (!matched.length) {
        const out = [
          line(`; <<>> DiG 9.18.24 <<>> ${target}`, 'dim'),
          line(';; status: NXDOMAIN', 'warn'),
          line('（本回合的 DNS 日志里没有这个域名；可能没解析过，或超出保留期）', 'hint'),
        ];
        const others = rows.filter((item) => String((item.fields || {}).qname || '').toLowerCase() === target.toLowerCase());
        if (others.length) {
          const otherType = String((others[0].fields || {}).qtype || 'A');
          out.push(line(`（这个名字只有 ${otherType} 记录，试试 dig -t ${otherType}）`, 'hint'));
        }
        return out;
      }
      if (short) return matched.map((item) => line(String(item.fields.answer || ''), 'out', item.artifactId));
      const out = [
        line(`; <<>> DiG 9.18.24 <<>> ${target}`, 'dim'),
        line(';; QUESTION SECTION:', 'dim'),
        line(`;${target}. IN ${qtype}`),
        line(';; ANSWER SECTION:', 'dim'),
      ];
      for (const artifact of matched) out.push(line(`${target}. 300 IN ${qtype} ${artifact.fields.answer}`, 'out', artifact.artifactId));
      out.push(line(';; Query time: 1 msec', 'dim'));
      return out;
    }

    resolveDevice(target) {
      if (!target) return null;
      const direct = this.game.devices[target];
      if (direct) return direct;
      return Object.values(this.game.devices).find((device) => device.ip === target || device.name === target) || null;
    }

    cmdNmap(args) {
      let portsArg = '';
      const at = args.indexOf('-p');
      if (at >= 0) {
        if (at + 1 >= args.length) throw this.usage('-p 缺少端口');
        portsArg = args[at + 1];
      }
      const targets = args.filter((item, index) => !item.startsWith('-') && item !== portsArg && index !== at + 1);
      if (!targets.length) throw this.usage('缺少目标');
      const device = this.resolveDevice(targets[0]);
      if (!device) {
        return [
          line('Starting Nmap 7.94 ( https://nmap.org )', 'dim'),
          line(`Failed to resolve "${targets[0]}".`, 'err'),
          line('（本局只允许扫描自己的资产；输入设备 ID 或内网 IP）', 'hint'),
        ];
      }
      let wanted = null;
      if (portsArg) {
        wanted = new Set();
        for (const part of portsArg.split(',')) {
          if (part.includes('-')) {
            const [start, end] = part.split('-').map(Number);
            for (let port = start; port <= end; port += 1) wanted.add(port);
          } else {
            wanted.add(Number(part));
          }
        }
      }
      const out = [
        line('Starting Nmap 7.94 ( https://nmap.org ) at 2026-12-13 22:14 +0800', 'dim'),
        line(`Nmap scan report for ${device.deviceId} (${device.ip})`, 'ok'),
        line('Host is up (0.00042s latency).', 'dim'),
      ];
      let rows = SERVICE_PORTS[device.deviceId] || [];
      if (wanted) rows = rows.filter((row) => wanted.has(row[0]));
      if (!rows.length) {
        out.push(line('All 1000 scanned ports on the host are in ignored states.', 'dim'));
      } else {
        out.push(line('PORT     STATE SERVICE  VERSION', 'head'));
        for (const [port, service, version] of rows) {
          const shown = device.patched ? (PATCHED_VERSIONS[version] || version) : version;
          out.push(line(`${String(port).padEnd(8, ' ')} open  ${String(service).padEnd(8, ' ')} ${shown}`));
        }
      }
      out.push(line('Nmap done: 1 IP address (1 host up) scanned in 0.42 seconds', 'dim'));
      out.push(line('提示：版本指纹就是攻击者的入口清单；旧版本对应的是公开 CVE。', 'hint'));
      return out;
    }

    cmdPs() {
      const out = [line('USER       PID  PPID  COMMAND', 'head')];
      for (const [user, pid, ppid, command] of LOCAL_PROCESSES) {
        out.push(line(`${String(user).padEnd(10, ' ')} ${String(pid).padEnd(5, ' ')} ${String(ppid).padEnd(5, ' ')} ${command}`));
      }
      out.push(line('这只是你值班机的进程。被入侵主机的进程要用 osqueryi / EDR 遥测查。', 'hint'));
      return out;
    }

    cmdOsqueryi(args) {
      const query = args.join(' ').trim();
      if (!query) throw this.usage('缺少 SQL 查询');
      if (!query.includes('processes')) return [line('osqueryi: 只支持 processes 表（本局虚拟端点）', 'err')];
      const hostMatch = query.match(/host\s*=\s*['"]([^'"]+)['"]/);
      const pidMatch = query.match(/pid\s*=\s*(\d+)/);
      let rows = this.telemetry.visible().filter((item) => item.kind === 'process');
      if (hostMatch) rows = rows.filter((item) => String((item.fields || {}).host || '') === hostMatch[1]);
      if (pidMatch) rows = rows.filter((item) => String((item.fields || {}).pid || '') === pidMatch[1]);
      const out = [line('pid   ppid  host        process          cmdline', 'head')];
      for (const artifact of rows) {
        const f = artifact.fields || {};
        out.push(line(`${String(f.pid || '?').padEnd(5, ' ')} ${String(f.ppid || '?').padEnd(5, ' ')} ${String(f.host || '?').padEnd(11, ' ')} `
          + `${String(f.process || '?').padEnd(16, ' ')} ${f.cmdline || ''}`, 'out', artifact.artifactId));
      }
      if (!rows.length) out.push(line('（没有行：该主机没有 EDR 代理，或遥测已超出保留期）', 'warn'));
      return out;
    }

    cmdNetstat() {
      const localIps = new Set(Object.values(this.game.devices).map((device) => device.ip));
      const rows = this.telemetry.visible().filter((item) => item.kind === 'flow');
      const out = [line('Proto Local Address          Foreign Address        State', 'head')];
      for (const artifact of rows) {
        const f = artifact.fields || {};
        const src = String(f.src_ip || '');
        const dst = String(f.dst_ip || '');
        if (!localIps.has(src) && !localIps.has(dst)) continue;
        out.push(line(`${String(f.proto || 'tcp').padEnd(5, ' ')} ${`${src}:${f.sport || '?'}`.padEnd(24, ' ')} `
          + `${`${dst}:${f.dport || '?'}`.padEnd(23, ' ')} ESTABLISHED`, 'out', artifact.artifactId));
      }
      if (out.length === 1) out.push(line('（当前可见的连接日志为空）', 'warn'));
      return out;
    }

    cmdYara(args) {
      const cleaned = args.filter((item) => item !== '-r');
      if (cleaned.length < 2) throw this.usage('需要规则文件和目标');
      const [rulePath, target] = cleaned;
      if (!FILE_SPECS[rulePath] || !FILE_SPECS[rulePath].static) return [line(`error: could not open file ${rulePath}`, 'err')];
      const device = this.resolveDevice(target);
      let rows = this.telemetry.visible().filter((item) => item.kind === 'file');
      if (device) rows = rows.filter((item) => String((item.fields || {}).host || '') === device.deviceId);
      else rows = rows.filter((item) => String((item.fields || {}).path || '').startsWith(target));
      const out = [];
      for (const artifact of rows) {
        out.push(line(`${artifact.fields.rule || 'Malware_Generic'} ${artifact.fields.path || '?'}`, 'warn', artifact.artifactId));
      }
      if (!out.length) out.push(line('0 matches：规则没命中（也可能主机没有 EDR/文件证据）', 'dim'));
      out.push(line('YARA 只证明「文件像什么」，不证明「它做过什么」——行为要看 EDR 进程链。', 'hint'));
      return out;
    }

    cmdWhois(args) {
      if (!args.length) throw this.usage('缺少 IP');
      const ip = args[0];
      for (const [prefix, network, asn, name, note] of WHOIS_DATA) {
        if (ip.startsWith(prefix)) {
          return [
            line(`inetnum:      ${network}`),
            line(`origin:       ${asn}`),
            line(`netname:      ${name}`),
            line(`descr:        ${note}`, 'dim'),
            line('（本游戏使用 RFC 5737 文档保留段，归属为虚构数据）', 'hint'),
          ];
        }
      }
      return [line(`whois: no match for ${ip}`, 'warn')];
    }

    // ----------------------------------------------------------------
    // 控制点
    // ----------------------------------------------------------------
    spend(key, label) {
      const [ap, money] = CONTROL_COSTS[key] || [0, 0];
      const player = this.game.player;
      if (Number(player.actionPoints) < ap) return [line(`${label}: AP 不足（需要 ${ap} 点，现有 ${player.actionPoints} 点）`, 'err')];
      if (Number(player.funds) < money) return [line(`${label}: 资金不足（需要 ¥${money}，现有 ¥${player.funds}）`, 'err')];
      if (ap || money) this.game.spendResources(ap, money, `实战终端：${label}`);
      return null;
    }

    makeRule(kind, match, command, note) {
      this.ruleSeq += 1;
      const rule = { ruleId: `R-${String(this.ruleSeq).padStart(3, '0')}`, kind, match, turn: this.turn(), command, note: note || '' };
      this.rules.push(rule);
      return rule;
    }

    duplicate(kind, match) {
      return this.rules.find((rule) => rule.kind === kind && JSON.stringify(rule.match) === JSON.stringify(match)) || null;
    }

    ruleDisplay(rule) {
      const kind = CONTROL_NAMES[rule.kind] || rule.kind;
      if (rule.kind === 'firewall') {
        return `${kind} 封禁 ${rule.match.ip || '?'}${rule.match.port ? ` port ${rule.match.port}` : ''}`;
      }
      if (rule.kind === 'waf') return `${kind} 拦截 URI ${rule.match.path || '?'}`;
      if (rule.kind === 'ad') return `${kind} 禁用 ${rule.match.user || '?'}`;
      if (rule.kind === 'dns') return `${kind} 黑洞 ${rule.match.domain || '?'}`;
      return `${kind} ${JSON.stringify(rule.match)}`;
    }

    matchRule(rule, artifact) {
      const f = artifact.fields || {};
      if (rule.kind === 'firewall') {
        if (artifact.kind !== 'flow') return false;
        if (![String(f.src_ip || ''), String(f.dst_ip || '')].includes(String(rule.match.ip || ''))) return false;
        if (rule.match.port && Number(f.dport || 0) !== Number(rule.match.port)) return false;
        return true;
      }
      if (rule.kind === 'waf') {
        return artifact.kind === 'http' && Boolean(rule.match.path) && String(f.uri || '').toLowerCase().includes(String(rule.match.path).toLowerCase());
      }
      if (rule.kind === 'ad') {
        if (artifact.kind !== 'auth') return false;
        const user = String(rule.match.user || '').toLowerCase();
        const artifactUser = String(f.user || '').toLowerCase();
        if (!user) return false;
        return artifactUser === user || artifactUser.split('@')[0] === user.split('@')[0];
      }
      if (rule.kind === 'dns') {
        if (artifact.kind !== 'dns') return false;
        const domain = String(rule.match.domain || '').toLowerCase();
        const qname = String(f.qname || '').toLowerCase();
        return Boolean(domain) && (qname === domain || qname.endsWith(`.${domain}`));
      }
      return false;
    }

    currentArtifacts(event) {
      return this.telemetry.visible().filter((item) => item.eventId === event.eventId && item.stageIndex === event.stageIndex);
    }

    applyRuleEffect(rule, event) {
      if (event.eradicated) return;
      const deviceId = event.activeDeviceId;
      if (rule.kind === 'firewall') {
        this.game.containEvent(event, this.ruleDisplay(rule), { deviceId });
        return;
      }
      if (rule.kind === 'waf') {
        this.game.containEvent(event, this.ruleDisplay(rule), { deviceId });
        event.lastAdvanceTurn = this.turn();
        return;
      }
      if (rule.kind === 'ad') {
        this.game.containEvent(event, this.ruleDisplay(rule), { deviceId });
        event.credentialsReset = true;
        return;
      }
      if (rule.kind === 'dns') {
        this.game.containEvent(event, this.ruleDisplay(rule), { deviceId });
      }
    }

    applyRuleNow(rule) {
      const matched = [];
      for (const event of this.game.events.events) {
        if (!event.isActive) continue;
        const hits = this.currentArtifacts(event).filter((item) => this.matchRule(rule, item));
        if (!hits.length) continue;
        matched.push(...hits);
        this.applyRuleEffect(rule, event);
      }
      return matched;
    }

    chainText(rule) {
      if (rule.kind === 'firewall') return '防火墙在 L3/L4 按源 IP 丢包 → 该 IP 的会话被切断，攻击者的这条通道失效。';
      if (rule.kind === 'waf') return 'WAF 解析 HTTP 请求行 → URI 命中规则 → 返回 403，请求在到达应用前被拒。';
      if (rule.kind === 'ad') return '身份系统吊销会话/禁用账号 → 该账号后续认证被拒，攻击者持有的会话失效。';
      if (rule.kind === 'dns') return 'DNS 把域名解析到黑洞地址 → 依赖域名解析的 C2 找不到真实服务端。';
      return '控制点生效。';
    }

    ruleReport(rule, matched, boundary) {
      const out = [line(`规则已生效：${this.ruleDisplay(rule)}（${rule.ruleId}）`, 'ok')];
      if (matched.length) {
        const labels = matched.slice(0, 4).map((item) => item.label).join('、');
        out.push(line(`命中当前阶段：${matched[0].summary()}（证据 ${labels}）`, 'out', matched[0].artifactId));
        out.push(line('结果：事件已控制（攻击停止扩散，但根因还在；清除要另外做）。', 'ok'));
      } else {
        out.push(line('没有命中：当前可见证据里没有一条匹配这条规则。', 'warn'));
        out.push(line('可能原因：攻击者换了 IP/路径；传感器没覆盖；证据已超出保留期。', 'hint'));
      }
      out.push(line(`作用链：${this.chainText(rule)}`, 'dim'));
      out.push(line(`边界：${boundary}`, 'warn'));
      return out;
    }

    record(text, category) {
      try {
        this.game.logs.add(this.turn(), ZDD.clockText(this.turn()), category || '操作', text);
      } catch (error) {
        // 无头测试环境中日志系统可能不可用，不影响命令
      }
      try {
        this.game.pushMessage(text, 'green');
      } catch (error) {
        // 同上
      }
      try {
        this.game.touch();
      } catch (error) {
        // 同上
      }
    }

    cmdIptables(args) {
      let ip = '';
      let port = null;
      let action = 'DROP';
      let index = 0;
      while (index < args.length) {
        const token = args[index];
        if (['-s', '--source'].includes(token) && index + 1 < args.length) {
          ip = args[index + 1];
          index += 2;
          continue;
        }
        if (['--dport', '--destination-port'].includes(token) && index + 1 < args.length) {
          port = Number(args[index + 1]);
          if (!Number.isFinite(port)) throw this.usage('--dport 需要整数端口');
          index += 2;
          continue;
        }
        if (['-j', '--jump'].includes(token) && index + 1 < args.length) {
          action = String(args[index + 1]).toUpperCase();
          index += 2;
          continue;
        }
        index += 1;
      }
      if (!ip) throw this.usage('缺少 -s 源 IP');
      if (!['DROP', 'REJECT'].includes(action)) throw this.usage('只支持 -j DROP / -j REJECT');
      const match = { ip };
      if (port) match.port = port;
      const duplicate = this.duplicate('firewall', match);
      if (duplicate) return [line(`规则已存在（${duplicate.ruleId}，第 ${duplicate.turn} 回合下发），不重复下发。`, 'warn')];
      const denied = this.spend('firewall', '防火墙规则');
      if (denied) return denied;
      const rule = this.makeRule('firewall', match, `iptables ${args.join(' ')}`);
      const matched = this.applyRuleNow(rule);
      const out = this.ruleReport(rule, matched, '换 IP、域名前置、已经建立的其它 C2 不受影响；封 IP 通常只是买时间。');
      this.record(`防火墙规则 ${rule.ruleId}：${ip}${port ? `:${port}` : ''} DROP`);
      return out;
    }

    cmdNft(args) {
      const text = args.join(' ');
      const match = text.match(/saddr\s+([0-9.]+)/);
      if (!match) throw this.usage('缺少 saddr');
      const ip = match[1];
      const portMatch = text.match(/dport\s+(\d+)/);
      const ruleMatch = { ip };
      if (portMatch) ruleMatch.port = Number(portMatch[1]);
      const duplicate = this.duplicate('firewall', ruleMatch);
      if (duplicate) return [line(`规则已存在（${duplicate.ruleId}），不重复下发。`, 'warn')];
      const denied = this.spend('firewall', 'nftables 规则');
      if (denied) return denied;
      const rule = this.makeRule('firewall', ruleMatch, `nft ${text}`);
      const matched = this.applyRuleNow(rule);
      const out = this.ruleReport(rule, matched, 'nft 与 iptables 同层：换 IP、走域名前置仍然绕过。');
      this.record(`nftables 规则 ${rule.ruleId}：${ip} drop`);
      return out;
    }

    cmdUfw(args) {
      const at = args.indexOf('from');
      if (at < 0 || at + 1 >= args.length) throw this.usage('缺少 from IP');
      const ip = args[at + 1];
      const match = { ip };
      if (args.includes('port')) {
        const portAt = args.indexOf('port');
        match.port = Number(args[portAt + 1]);
        if (!Number.isFinite(match.port)) throw this.usage('port 需要整数');
      }
      const duplicate = this.duplicate('firewall', match);
      if (duplicate) return [line(`规则已存在（${duplicate.ruleId}），不重复下发。`, 'warn')];
      const denied = this.spend('firewall', 'ufw 规则');
      if (denied) return denied;
      const rule = this.makeRule('firewall', match, `ufw ${args.join(' ')}`);
      const matched = this.applyRuleNow(rule);
      const out = this.ruleReport(rule, matched, 'ufw 底层还是 iptables：同样只挡 IP/端口。');
      this.record(`ufw 规则 ${rule.ruleId}：deny from ${ip}`);
      return out;
    }

    cmdWaf(args) {
      const path = args.find((token) => token.startsWith('/'));
      if (!path) throw this.usage('需要 URI 路径，例如 waf block /upload.php');
      const match = { path };
      const duplicate = this.duplicate('waf', match);
      if (duplicate) return [line(`WAF 规则已存在（${duplicate.ruleId}），不重复下发。`, 'warn')];
      const denied = this.spend('waf', 'WAF 虚拟补丁');
      if (denied) return denied;
      const rule = this.makeRule('waf', match, `waf ${args.join(' ')}`);
      const matched = this.applyRuleNow(rule);
      const out = this.ruleReport(rule, matched, '只挡匹配到的 HTTP 请求；加密隧道、非 HTTP 流量、换路径或编码都能绕过。');
      this.record(`WAF 规则 ${rule.ruleId}：request-uri contains ${path} → deny`);
      return out;
    }

    cmdEdr(args) {
      if (!args.length) throw this.usage('需要 isolate / kill / scan');
      const sub = String(args[0]).toLowerCase();
      if (!['isolate', 'kill', 'scan'].includes(sub)) throw this.usage(`未知子命令 ${sub}`);
      if (args.length < 2) throw this.usage(`${sub} 需要主机`);
      const device = this.resolveDevice(args[1]);
      if (!device) return [line(`edr: 找不到主机 ${args[1]}`, 'err')];
      if (device.deviceId === 'GW-01') return [line('edr: GW-01 是网络设备，没有 EDR 代理；请用 WAF / 防火墙 / IOC 封禁。', 'err')];
      if (sub === 'isolate') {
        const denied = this.spend('edr_isolate', 'EDR 隔离');
        if (denied) return denied;
        device.isolate();
        try { this.game.recomputeAvailability(`EDR 隔离 ${device.name}，相关业务中断`); } catch (error) { /* noop */ }
        const events = this.game.eventsForDevice(device.deviceId).filter((item) => item.isActive);
        for (const event of events) this.game.containEvent(event, 'EDR 隔离', { deviceId: device.deviceId });
        const out = [line(`${device.name} 已由 EDR 隔离：只保留管理通道，业务流量全部断开。`, 'ok')];
        if (events.length) out.push(line(`已控制事件：${events.map((item) => item.name).join('、')}`));
        else {
          try { this.game.adjustMetric('reputation', -3, `误隔离 ${device.name}，业务受影响`); } catch (error) { /* noop */ }
          out.push(line('该主机当前没有活动事件——隔离会影响业务，可能属于误操作。', 'warn'));
        }
        out.push(line('作用链：EDR 在主机侧切断网络（不是关进程）→ C2、SMB、横向全部断。', 'dim'));
        out.push(line('边界：隔离≠清除；恶意进程还在，重启或解除隔离后可能复活。', 'warn'));
        this.record(`EDR 隔离 ${device.deviceId}`);
        return out;
      }
      if (sub === 'kill') {
        const events = this.game.controlledEventsForDevice(device.deviceId);
        const targetEvent = events.find((item) => item.contained);
        if (!targetEvent) {
          return [
            line('edr: 该主机上没有「已控制」的事件。先隔离/关断，否则杀掉后攻击者会立刻重跑。', 'err'),
            line('（真实 EDR 能直接 kill，但游戏要求先控制——这是处置顺序的教学点。）', 'hint'),
          ];
        }
        const denied = this.spend('edr_kill', 'EDR 查杀');
        if (denied) return denied;
        const processes = this.telemetry.visible().filter((item) => item.kind === 'process' && String((item.fields || {}).host || '') === device.deviceId);
        this.game.eradicateEvent(targetEvent, 'EDR 终止恶意进程', { deviceId: device.deviceId });
        const out = [line(`已在 ${device.name} 上终止恶意进程并删除持久化。`, 'ok')];
        if (processes.length) {
          const f = processes[processes.length - 1].fields || {};
          out.push(line(`证据：pid ${f.pid || '?'} ${f.process || '?'} ← ${f.parent || '?'}，命令行 ${f.cmdline || ''}`, 'dim', processes[processes.length - 1].artifactId));
        }
        out.push(line('作用链：EDR 看进程树 → 杀进程 + 删启动项/计划任务 → 根因移除。', 'dim'));
        out.push(line('边界：网络设备没有代理；已被窃取的凭据要另外吊销。', 'warn'));
        this.record(`EDR 查杀 ${device.deviceId}：${targetEvent.name}`);
        return out;
      }
      const denied = this.spend('edr_isolate', 'EDR 扫描');
      if (denied) return denied;
      const rows = this.telemetry.visible().filter((item) => item.kind === 'file' && String((item.fields || {}).host || '') === device.deviceId);
      const out = [line(`在 ${device.name} 上执行 YARA 扫描：命中 ${rows.length} 个文件`, rows.length ? 'ok' : 'dim')];
      for (const artifact of rows) out.push(line(`  ${artifact.fields.rule || 'Malware_Generic'}  ${artifact.fields.path || '?'}`, 'warn', artifact.artifactId));
      if (!rows.length) out.push(line('0 命中：可能这台上没有落盘样本，或 EDR 遥测没有文件证据。', 'hint'));
      return out;
    }

    cmdAd(args) {
      if (args.length < 2) throw this.usage('需要 disable / revoke 和账号');
      const sub = String(args[0]).toLowerCase();
      if (!['disable', 'revoke'].includes(sub)) throw this.usage(`未知子命令 ${sub}`);
      const user = args[1];
      const match = { user };
      const duplicate = this.duplicate('ad', match);
      if (duplicate) return [line(`身份规则已存在（${duplicate.ruleId}），不重复下发。`, 'warn')];
      const denied = this.spend('ad', '身份管控');
      if (denied) return denied;
      const rule = this.makeRule('ad', match, `ad ${sub} ${user}`);
      const matched = this.applyRuleNow(rule);
      const out = this.ruleReport(rule, matched, '只影响这个账号的认证；本地账号、已签发的票据、服务账号都不受控。');
      this.record(`身份管控 ${rule.ruleId}：${sub} ${user}`);
      return out;
    }

    cmdDns(args) {
      if (args.length < 2) throw this.usage('需要 sinkhole 和域名');
      const domain = args[args.length - 1];
      const match = { domain };
      const duplicate = this.duplicate('dns', match);
      if (duplicate) return [line(`DNS 规则已存在（${duplicate.ruleId}），不重复下发。`, 'warn')];
      const denied = this.spend('dns', 'DNS 黑洞');
      if (denied) return denied;
      const rule = this.makeRule('dns', match, `dns ${args.join(' ')}`);
      const matched = this.applyRuleNow(rule);
      const out = this.ruleReport(rule, matched, '只影响域名解析；直接连 IP、或用 IP 字面量的 C2 不受影响。');
      this.record(`DNS 黑洞 ${rule.ruleId}：${domain}`);
      return out;
    }

    cmdPatch(args) {
      if (!args.length) throw this.usage('需要主机');
      const device = this.resolveDevice(args[0]);
      if (!device) return [line(`patch: 找不到主机 ${args[0]}`, 'err')];
      const denied = this.spend('patch', '安装补丁');
      if (denied) return denied;
      device.applyPatch();
      try { this.game.recomputeAvailability(`${device.name} 安装补丁，进入短暂维护`); } catch (error) { /* noop */ }
      const eradicated = [];
      for (const event of this.game.eventsForDevice(device.deviceId)) {
        if (event.eradicated) continue;
        if (['Web 流量异常', '零日漏洞'].includes(event.eventType)) {
          this.game.eradicateEvent(event, '安装安全补丁', { deviceId: device.deviceId });
          eradicated.push(event.name);
        }
      }
      const out = [line(`${device.name} 补丁安装完成（${args[1] || '安全更新'}）。`, 'ok')];
      if (eradicated.length) out.push(line(`漏洞利用链被切断：${eradicated.join('、')}`, 'ok'));
      else out.push(line('补丁只修漏洞面；已经落地的后门不会因此消失，清理要用 EDR。', 'warn'));
      out.push(line('作用链：补丁消除「可被利用的版本/配置」→ 未来同类利用失败。', 'dim'));
      this.record(`安装补丁 ${device.deviceId}`);
      return out;
    }

    cmdIsolate(args) {
      if (!args.length) throw this.usage('需要主机');
      const device = this.resolveDevice(args[0]);
      if (!device) return [line(`isolate: 找不到主机 ${args[0]}`, 'err')];
      const denied = this.spend('isolate', '网络隔离');
      if (denied) return denied;
      device.isolate();
      try { this.game.recomputeAvailability(`隔离 ${device.name}，相关业务中断`); } catch (error) { /* noop */ }
      const events = this.game.eventsForDevice(device.deviceId).filter((item) => item.isActive);
      for (const event of events) this.game.containEvent(event, '隔离设备', { deviceId: device.deviceId });
      const out = [line(`${device.name} 已隔离。`, events.length ? 'ok' : 'warn')];
      out.push(line('作用链：整台主机断网 → 攻击链的横向路径被切断。', 'dim'));
      out.push(line('边界：不断根因；隔离期间业务受影响。', 'warn'));
      this.record(`隔离 ${device.deviceId}`);
      return out;
    }

    cmdRelease(args) {
      if (!args.length) throw this.usage('需要主机');
      const device = this.resolveDevice(args[0]);
      if (!device) return [line(`release: 找不到主机 ${args[0]}`, 'err')];
      const denied = this.spend('release', '解除隔离');
      if (denied) return denied;
      device.restore();
      try {
        this.game.recomputeAvailability(`解除隔离 ${device.name}，业务恢复`);
        this.game.resumeEventsOn(device.deviceId);
      } catch (error) { /* noop */ }
      this.record(`解除隔离 ${device.deviceId}`);
      return [line(`${device.name} 已解除隔离，业务恢复。`, 'ok')];
    }

    cmdProtect(args) {
      if (!args.length || !['backup', 'bak', 'BAK-01'].includes(args[0])) throw this.usage('protect backup');
      const device = this.game.devices['BAK-01'];
      if (!device) return [line('protect: 找不到备份服务器', 'err')];
      if (device.backupProtected) return [line('备份服务器已经处于保护状态。', 'warn')];
      const denied = this.spend('protect', '备份保护');
      if (denied) return denied;
      device.protectBackup();
      this.record('备份服务器进入离线保护');
      return [line('BAK-01 已进入离线保护：勒索软件无法加密备份。', 'ok')];
    }

    // ----------------------------------------------------------------
    // 事件推进时的二次判定
    // ----------------------------------------------------------------
    advanceBlock(event) {
      if (!this.rules.length) return '';
      const index = Number(event.stageIndex || 0) + 1;
      const rows = this.telemetry.previewStage(event, index);
      for (const rule of this.rules) {
        for (const artifact of rows) {
          if (this.matchRule(rule, artifact)) {
            return `${this.ruleDisplay(rule)} 命中预演流量（${artifact.summary()}）`;
          }
        }
      }
      return '';
    }

    // ----------------------------------------------------------------
    // 存档
    // ----------------------------------------------------------------
    toState() {
      return {
        rules: this.rules.map((rule) => Object.assign({}, rule, { match: Object.assign({}, rule.match) })),
        rule_seq: this.ruleSeq,
      };
    }

    applyState(state) {
      if (!state || typeof state !== 'object') return;
      this.rules = (state.rules || []).filter((item) => item && typeof item === 'object').map((item) => ({
        ruleId: String(item.ruleId || ''),
        kind: String(item.kind || ''),
        match: Object.assign({}, item.match || {}),
        turn: Number(item.turn || 1),
        command: String(item.command || ''),
        note: String(item.note || ''),
      }));
      this.ruleSeq = Number(state.rule_seq || this.rules.length) || 0;
    }
  }

  RealConsole.commandNames = Object.keys({
    help: 1, man: 1, sensors: 1, files: 1, findings: 1, status: 1, date: 1, red: 1, mitre: 1, why: 1,
    grep: 1, tail: 1, head: 1, cat: 1, wc: 1, sort: 1, uniq: 1, cut: 1,
    tcpdump: 1, tshark: 1, dig: 1, nmap: 1, ps: 1, osqueryi: 1, netstat: 1, yara: 1, whois: 1,
    iptables: 1, nft: 1, ufw: 1, waf: 1, edr: 1, ad: 1, dns: 1, patch: 1,
    isolate: 1, release: 1, protect: 1,
  });

  ZDD.RealConsole = RealConsole;
})(typeof globalThis !== 'undefined' ? globalThis : this);
