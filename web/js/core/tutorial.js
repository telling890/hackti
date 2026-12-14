/* HACKTI 教学关（网页版）：一步一步教红队 / 蓝队。 */
(function (global) {
  'use strict';
  const ZDD = (global.ZDD = global.ZDD || {});
  const line = (text, style) => ({ text: String(text || ''), style: style || 'out' });

  class Tutorial {
    constructor(side) {
      this.side = String(side).toLowerCase().startsWith('b') ? 'blue' : 'red';
      this.engine = ZDD.RangeEngine.load('upload');
      this.world = this.engine.world;
      this.world.tutorial = true;
      this.world.maxTicks = 999;
      this.world.persona = this.side;
      this.completed = false;
      this.stepIndex = 0;
      this.steps = this.side === 'blue' ? this.blueSteps() : this.redSteps();
      if (this.side === 'blue') this.seedBlue();
      this.world.persona = this.side;
    }

    redSteps() {
      return [
        {
          title: '确认身份',
          instruction: '先确认你在哪台机器。输入：whoami',
          hint: '红队默认是 kali；登录目标后 whoami 会变成 admin。',
          check: (_world, cmd) => cmd.trim().toLowerCase().startsWith('whoami'),
        },
        {
          title: '侦察',
          instruction: '先看目标开放了什么。输入：nmap -sV 203.0.113.10',
          hint: 'nmap 会列出 22/SSH 和 80/HTTP；这是后面两条路。',
          check: (world) => world.flows.some((item) => item.dstHost === 'WEB-01'),
        },
        {
          title: '找弱口令',
          instruction: '22 端口开着。输入：hydra -l admin -P rockyou.txt ssh://203.0.113.10',
          hint: 'hydra 只打弱口令字典；强口令会返回 0 valid passwords。',
          check: (world) => world.hasCred('WEB-01', 'admin'),
        },
        {
          title: '登录',
          instruction: '现在用刚拿到的凭据登录。输入：ssh admin@203.0.113.10',
          hint: '登录后提示符会变成 admin@WEB-01。',
          check: (world) => world.shellHost === 'WEB-01',
        },
        {
          title: '拿第一个 flag',
          instruction: '在 WEB 上找 flag。输入：cat /var/www/html/flag.txt',
          hint: 'flag 就在 Web 根目录，读完会显示 1/2。',
          check: (world) => world.capturedFlags.has('web'),
        },
        {
          title: '找数据库凭据',
          instruction: 'Web 配置里通常有数据库账号。输入：cat /var/www/html/config.php',
          hint: '输出里的 db_user / db_pass 就是下一步要用的。',
          check: (world) => Boolean(world.knownDbCreds),
        },
        {
          title: '拿第二个 flag',
          instruction: '在 WEB 上查库。输入：mysql -h 10.0.1.30 -u dbadmin -p S3cretDb! -e "select * from secrets"',
          hint: '数据库不在公网，必须已经站在 WEB-01 上。',
          check: (world) => world.capturedFlags.has('db'),
        },
        {
          title: '外带数据',
          instruction: '两个 flag 都拿到了，还要把数据带出去。输入：exfil',
          hint: 'exfil 需要目标 shell；蓝队可能封出站，拖住你。',
          check: (world) => world.exfiltrated,
        },
      ];
    }

    blueSteps() {
      return [
        {
          title: '确认身份',
          instruction: '先确认你的防守身份。输入：whoami',
          hint: '蓝队默认在控制台；whoami 让你养成先看环境的习惯。',
          check: (_world, cmd) => cmd.trim().toLowerCase().startsWith('whoami'),
        },
        {
          title: '看告警',
          instruction: '红队刚扫过、爆破过、还传了 shell。输入：alerts',
          hint: 'alerts 会列出扫描 / 爆破 / 上传 / webshell 四类告警。',
          check: (_world, cmd) => cmd.trim().toLowerCase().startsWith('alerts'),
        },
        {
          title: '封来源',
          instruction: '先把攻击来源挡在门外。输入：iptables -A INPUT -s 203.0.113.77 -j DROP',
          hint: '封 IP 只能挡住这个出口；红队换 IP 后还会回来。',
          check: (world) => world.firewallBlocks(world.attackerIp),
        },
        {
          title: '换口令',
          instruction: '爆破成功了，旧口令已经泄露。输入：reset ssh',
          hint: 'reset ssh 会把 admin 的口令换成强口令，旧 hydra 结果失效。',
          check: (world) => String((world.hosts['WEB-01'].users.admin || {}).password || '').startsWith('N7!'),
        },
        {
          title: '修上传点',
          instruction: '上传点还能被利用。输入：patch upload',
          hint: '补丁会做扩展名白名单 + 禁止 PHP 执行。',
          check: (world) => world.patchedUpload,
        },
        {
          title: '杀 shell',
          instruction: '已经落地的 webshell 不会因为补丁消失。输入：edr kill shell',
          hint: 'EDR 杀的是 Web 进程派生的 shell，不是封 IP。',
          check: (world) => world.shellDead,
        },
        {
          title: '看证据',
          instruction: '最后看一遍传感器留下了什么。输入：trace',
          hint: 'trace 显示的是防守方能看到的投影，不是全知视角。',
          check: (_world, cmd) => cmd.trim().toLowerCase().startsWith('trace'),
        },
      ];
    }

    seedBlue() {
      const world = this.world;
      world.persona = 'red';
      this.engine.run('nmap -sV 203.0.113.10');
      this.engine.run('hydra -l admin -P rockyou.txt ssh://203.0.113.10');
      this.engine.run('ssh admin@203.0.113.10');
      this.engine.run('curl -F file=@shell.php http://203.0.113.10/upload.php');
      this.engine.run('curl "http://203.0.113.10/uploads/shell.php?cmd=id"');
      world.persona = 'blue';
    }

    intro() {
      const out = [
        line(`TUTORIAL // ${this.side === 'blue' ? 'BLUE' : 'RED'}`, 'head'),
        line('教学关没有 AI 反击，按步骤输入命令即可；输入 hint 看提示，skip 跳过。', 'dim'),
        line('', 'out'),
      ];
      if (this.side === 'blue') {
        out.push(line('场景里已经发生了一次攻击：扫描、爆破、上传、webshell。', 'warn'));
        out.push(line('', 'out'));
      }
      out.push(this.stepLine());
      return out;
    }

    stepLine() {
      const step = this.steps[this.stepIndex];
      return line(`STEP ${this.stepIndex + 1}/${this.steps.length} · ${step.title}\n${step.instruction}`, 'warn');
    }

    command(raw) {
      const text = String(raw || '').trim();
      if (!text) return [];
      if (text.toLowerCase() === 'hint') {
        const step = this.completed ? null : this.steps[this.stepIndex];
        return [line(step ? `提示：${step.hint}` : '教程已完成。', 'hint')];
      }
      if (text.toLowerCase() === 'skip') return this.advance(true);
      this.world.persona = this.side;
      const out = this.engine.run(text);
      const step = this.completed ? null : this.steps[this.stepIndex];
      if (step && step.check(this.world, text)) out.push(...this.advance(false));
      else if (step) out.push(line('这一步还没完成。继续试，或输入 hint 看提示。', 'dim'));
      return out;
    }

    advance(skipped) {
      const step = this.steps[this.stepIndex];
      this.stepIndex += 1;
      const out = [line(`${skipped ? '已跳过：' : '[OK] 完成：'}${step.title}`, skipped ? 'dim' : 'ok')];
      if (this.stepIndex >= this.steps.length) {
        this.completed = true;
        out.push(line('', 'out'));
        out.push(line('教程完成。输入 red 开始正式红队对局，或 blue 换蓝队。', 'head'));
        out.push(line('正式局有蓝队 AI 反击，怀疑度到 100% 会输。', 'hint'));
        return out;
      }
      out.push(line('', 'out'));
      out.push(this.stepLine());
      return out;
    }

    status() {
      return {
        side: this.side,
        step: Math.min(this.stepIndex + 1, this.steps.length),
        total: this.steps.length,
        completed: this.completed,
      };
    }
  }

  ZDD.Tutorial = Tutorial;
})(typeof globalThis !== 'undefined' ? globalThis : this);
