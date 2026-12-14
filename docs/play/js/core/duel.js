/* HACKTI · 红蓝对抗核心（网页版）
 * 红队：14 回合内拿 WEB / DB 两个 flag。
 * 蓝队：14 回合内守住，或用溯源把红队打到 100%。
 */
(function (global) {
  'use strict';
  const ZDD = (global.ZDD = global.ZDD || {});
  const line = (text, style) => ({ text: String(text || ''), style: style || 'out' });

  function runAs(engine, persona, command) {
    engine.world.persona = persona;
    return engine.run(command);
  }

  class BlueAI {
    constructor(difficulty) {
      this.difficulty = difficulty || 'normal';
      this.lastBlock = -10;
      this.blockCooldown = this.difficulty === 'hard' ? 3 : 4;
      this.sshReset = false;
      this.dbRevoked = false;
      this.alerts = [];
    }

    has(kind, window = 3) {
      return this.alerts.slice(-window).some((item) => item.kind === kind);
    }

    act(duel) {
      const world = duel.world;
      this.alerts = world.alerts.slice();
      if (!this.alerts.length) return [];
      if (this.difficulty === 'easy' && duel.round % 3 === 0) return [];

      if (this.has('scan', 4) && duel.round - this.lastBlock >= this.blockCooldown && !world.firewallBlocks(world.attackerIp)) {
        world.firewall.push({ ip: world.attackerIp, tick: world.tick });
        this.lastBlock = duel.round;
        return [line('[蓝队 AI] 封禁了攻击来源 IP，红队需要换出口。', 'warn')];
      }
      if (this.has('upload', 3) && !world.patchedUpload) {
        world.patchedUpload = true;
        return [line('[蓝队 AI] 给上传点打了扩展名白名单补丁。', 'warn')];
      }
      if (world.shellUploaded && !world.shellDead && this.has('webshell', 3)) {
        world.shellDead = true;
        return [line('[蓝队 AI] EDR 终止了 Web 进程派生的 shell。', 'warn')];
      }
      if (this.has('brute', 4) && !this.sshReset && duel.round >= 5) {
        const web = world.hosts['WEB-01'];
        if (web) web.users.admin = { password: 'N7!vQ2xL#2026', sudo: true };
        this.sshReset = true;
        world.knownCreds.delete('WEB-01|admin');
        world.knownDbCreds = null;
        return [line('[蓝队 AI] 重置了 SSH 口令，之前的弱口令失效。', 'warn')];
      }
      if (this.has('db', 4) && !this.dbRevoked) {
        const db = world.hosts['DB-01'];
        if (db) db.users.dbadmin = { password: 'R8#kPz!2026', sudo: false };
        this.dbRevoked = true;
        world.knownDbCreds = null;
        return [line('[蓝队 AI] 回收并轮换了数据库账号。', 'warn')];
      }
      if (world.flagsTotal && world.flagsCount >= world.flagsTotal && !world.egressBlocked && world.egressCharges > 0) {
        runAs(duel.engine, 'blue', 'egress block');
        return [line('[蓝队 AI] 封禁出站流量，红队暂时无法 exfil。', 'warn')];
      }
      if (this.difficulty !== 'easy' && duel.round % 3 === 0) {
        world.detectionBonus = Math.min(60, world.detectionBonus + 4);
        return [line('[蓝队 AI] 提高了日志留存与溯源权重。', 'dim')];
      }
      return [];
    }
  }

  class RedAI {
    constructor(difficulty) {
      this.difficulty = difficulty || 'normal';
      this.sshTries = 0;
      this.lastAction = '';
    }

    act(duel) {
      const world = duel.world;
      if (world.firewallBlocks(world.attackerIp)) {
        runAs(duel.engine, 'red', 'proxy rotate');
        this.lastAction = '切换出口 IP';
        return [];
      }
      if (this.difficulty === 'easy' && duel.round % 4 === 0) return [];

      if (world.shellHost === 'ATK') {
        if (!world.hasCred('WEB-01', 'admin') && this.sshTries === 0) {
          runAs(duel.engine, 'red', 'hydra -l admin -P rockyou.txt ssh://203.0.113.10');
          this.sshTries += 1;
          this.lastAction = 'SSH 爆破';
          return [];
        }
        runAs(duel.engine, 'red', 'ssh admin@203.0.113.10');
        this.sshTries += 1;
        this.lastAction = '尝试 SSH 登录';
        if (world.shellHost === 'ATK' && this.sshTries >= 3) {
          runAs(duel.engine, 'red', 'hydra -l admin -P rockyou.txt ssh://203.0.113.10');
          this.sshTries = 0;
        }
        return [];
      }
      if (!world.capturedFlags.has('web')) {
        runAs(duel.engine, 'red', 'cat /var/www/html/flag.txt');
        this.lastAction = '读取 Web flag';
        return [];
      }
      if (!world.knownDbCreds) {
        runAs(duel.engine, 'red', 'cat /var/www/html/config.php');
        this.lastAction = '读取数据库配置';
        return [];
      }
      if (!world.capturedFlags.has('db')) {
        runAs(duel.engine, 'red', 'mysql -h 10.0.1.30 -u dbadmin -p S3cretDb! -e "select * from secrets"');
        this.lastAction = '查询数据库 secrets';
        return [];
      }
      if (!world.exfiltrated) {
        runAs(duel.engine, 'red', 'exfil');
        this.lastAction = '外带数据';
        return [];
      }
      this.lastAction = '维持访问';
      return [];
    }
  }

  class Duel {
    constructor(side, difficulty) {
      this.side = String(side).toLowerCase().startsWith('b') ? 'blue' : 'red';
      this.difficulty = ['easy', 'normal', 'hard'].includes(difficulty) ? difficulty : 'normal';
      this.engine = ZDD.RangeEngine.load('upload');
      this.world = this.engine.world;
      this.world.persona = this.side;
      this.round = 1;
      if (this.difficulty === 'easy') {
        this.maxRounds = 16;
        this.world.proxyCharges = 3;
        this.world.egressCharges = 0;
        this.world.honeypotCharges = 2;
      } else if (this.difficulty === 'hard') {
        this.maxRounds = 12;
        this.world.proxyCharges = 1;
        this.world.egressCharges = 2;
        this.world.honeypotCharges = 1;
      } else {
        this.maxRounds = 14;
        this.world.proxyCharges = 2;
        this.world.egressCharges = 1;
        this.world.honeypotCharges = 1;
      }
      this.winner = '';
      this.ai = this.side === 'red' ? new BlueAI(this.difficulty) : new RedAI(this.difficulty);
      this.lastAi = '';
      this.statusNote = '';
    }

    command(text) {
      const command = String(text || '').trim();
      if (!command) return [];
      if (this.winner) return [line(`对局已结束：${this.winnerLabel()}。输入 rematch 再来一局。`, 'warn')];
      const out = [];
      if (this.side === 'red') {
        this.world.persona = 'red';
        out.push(...this.engine.run(command));
      } else if (command.toLowerCase() === 'trace') {
        out.push(...this.engine.run('trace'));
        this.world.blueTrace = Math.min(100, this.world.blueTrace + 8);
        out.push(line(`蓝队溯源进度 +8：${this.world.blueTrace}%`, this.world.blueTrace >= 100 ? 'ok' : 'dim'));
      } else {
        this.world.persona = 'blue';
        out.push(...this.engine.run(command));
      }

      this.check();
      if (!this.winner) {
        const before = this.world.alerts.length;
        const aiOut = this.ai.act(this);
        if (this.side === 'blue') {
          const gained = this.world.alerts.length - before;
          if (gained) out.push(line(`[传感器] 红队活动新增 ${gained} 条告警，输入 alerts 查看。`, 'warn'));
          this.lastAi = this.ai.lastAction || '';
        } else {
          out.push(...aiOut);
          if (aiOut.length) this.lastAi = aiOut[0].text;
        }
        this.check();
      }
      this.round += 1;
      if (!this.winner && this.round > this.maxRounds) {
        this.winner = 'blue';
        this.statusNote = '回合耗尽，蓝队守住';
      }
      out.push(this.statusLine());
      return out;
    }

    check() {
      if (this.world.exfiltrated) {
        this.winner = 'red';
        this.statusNote = '红队拿齐 flag 并 exfil';
        return;
      }
      if (this.world.detection >= 100) {
        this.winner = 'blue';
        this.statusNote = '蓝队溯源到 100%';
      }
    }

    winnerLabel() {
      return this.winner === 'red' ? '红队胜' : (this.winner === 'blue' ? '蓝队胜' : '进行中');
    }

    statusLine() {
      if (this.winner) return line(`对局结束 · ${this.winnerLabel()} · ${this.statusNote}`, this.winner === this.side ? 'ok' : 'warn');
      return line(
        `回合 ${this.round}/${this.maxRounds} · flags ${this.world.flagsCount}/${this.world.flagsTotal} · `
        + `怀疑度 ${this.world.detection}% · 蓝队溯源 ${this.world.blueTrace}%`,
        'dim',
      );
    }

    status() {
      return {
        side: this.side,
        round: this.round,
        maxRounds: this.maxRounds,
        flags: this.world.flagsCount,
        flagsTotal: this.world.flagsTotal,
        detection: this.world.detection,
        trace: this.world.blueTrace,
        winner: this.winner,
        lastAi: this.lastAi,
        difficulty: this.difficulty,
      };
    }
  }

  ZDD.Duel = Duel;
})(typeof globalThis !== 'undefined' ? globalThis : this);
