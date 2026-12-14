/* 真实攻防（Real Ops）网页端测试。
 * 直接加载经典脚本，在 Node 里跑证据链、工具、控制点与推进阻断。
 * 运行：node tests/console.test.mjs
 */
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';
import { dirname, resolve } from 'node:path';
import assert from 'node:assert/strict';

const require = createRequire(import.meta.url);
const here = dirname(fileURLToPath(import.meta.url));
const root = resolve(here, '..');

[
  'js/data/game-data.js',
  'js/core/rng.js',
  'js/core/models.js',
  'js/core/log.js',
  'js/core/services.js',
  'js/core/upgrades.js',
  'js/core/risk.js',
  'js/core/events.js',
  'js/core/actions.js',
  'js/core/defense.js',
  'js/core/telemetry.js',
  'js/core/console.js',
  'js/core/score.js',
  'js/core/save.js',
  'js/core/difficulty.js',
  'js/core/game.js',
].forEach((file) => require(`${root}/${file}`));

const ZDD = globalThis.ZDD;
const tests = [];
function test(name, fn) {
  tests.push([name, fn]);
}

function memoryStorage() {
  const map = new Map();
  return {
    getItem: (key) => (map.has(key) ? map.get(key) : null),
    setItem: (key, value) => map.set(key, String(value)),
    removeItem: (key) => map.delete(key),
  };
}

function newGame(seed = 2024) {
  const game = new ZDD.Game({ data: ZDD.data, seed, storage: memoryStorage() });
  game.newGame({ briefing: false, difficulty: 'standard' });
  return game;
}

function phishing(game) {
  return game.events.events.find((event) => event.eventId === 'EVT-PHISH-01');
}

function texts(lines) {
  return lines.map((line) => line.text).join('\n');
}

// ---------------------------------------------------------------------------
// 数据与证据
// ---------------------------------------------------------------------------
test('ops.json 覆盖六个事件类型的全部阶段', () => {
  const counts = {};
  for (const config of ZDD.data.events.events) {
    counts[config.type] = Math.max(counts[config.type] || 0, config.stages.length);
  }
  assert.deepEqual(ZDD.realOps.validateOps(ZDD.data.ops, counts), []);
});

test('开局证据：钓鱼事件有 mail / dns / flow', () => {
  const game = newGame();
  game.telemetry.refresh();
  const kinds = new Set(game.telemetry.visible().filter((item) => item.eventId === 'EVT-PHISH-01').map((item) => item.kind));
  assert.ok(kinds.has('mail'));
  assert.ok(kinds.has('dns'));
  assert.ok(kinds.has('flow'));
});

test('证据编号稳定且唯一', () => {
  const game = newGame();
  game.telemetry.refresh();
  const labels = game.telemetry.visible().map((item) => item.label);
  assert.ok(labels.every((label) => /^E-\d{4}$/.test(label)));
  assert.equal(new Set(labels).size, labels.length);
});

test('pcap 只保留 2 回合', () => {
  const game = newGame();
  game.telemetry.refresh();
  assert.ok(game.telemetry.visible().some((item) => item.sensor === 'pcap'));
  game.turn = 3;
  game.telemetry.refresh();
  assert.ok(!game.telemetry.visible().some((item) => item.sensor === 'pcap'));
  assert.ok(game.telemetry.visible().some((item) => item.sensor === 'netflow'));
});

// ---------------------------------------------------------------------------
// 取证命令
// ---------------------------------------------------------------------------
test('grep 命中 DNS 日志并记录证据', () => {
  const game = newGame();
  const output = game.console.run('grep paypa1 /var/log/dns.log');
  assert.match(texts(output), /paypa1-secure\.example\.com/);
  assert.ok(game.telemetry.collected.size > 0);
});

test('管道 grep | tail 只保留一行', () => {
  const game = newGame();
  const output = game.console.run('grep -i invoice /var/log/mail.log | tail -n 1');
  assert.equal(output.filter((line) => line.style === 'out').length, 1);
});

test('grep 不存在的文件报真实错误', () => {
  const game = newGame();
  assert.match(texts(game.console.run('grep x /var/log/nope.log')), /No such file/);
});

test('tcpdump 过滤与 TLS 提示', () => {
  const game = newGame();
  const event = phishing(game);
  assert.match(texts(game.console.run('tcpdump -nn port 25')), /198\.51\.100\.23/);
  event.stageIndex = 1;
  game.telemetry.refresh();
  assert.match(texts(game.console.run('tcpdump -A port 443')), /TLS/);
});

test('tshark 显示过滤', () => {
  const game = newGame();
  const output = texts(game.console.run("tshark -r capture.pcap -Y 'ip.addr == 198.51.100.23'"));
  assert.match(output, /TCP/);
});

test('dig 查询与 NXDOMAIN', () => {
  const game = newGame();
  assert.match(texts(game.console.run('dig -t TXT paypa1-secure.example.com')), /v=spf1/);
  assert.match(texts(game.console.run('dig paypa1-secure.example.com')), /TXT/);
  assert.match(texts(game.console.run('dig never.example.com')), /NXDOMAIN/);
});

test('nmap 暴露服务版本', () => {
  const game = newGame();
  const output = texts(game.console.run('nmap -sV -p 22,80,443 WEB-01'));
  assert.match(output, /nginx/);
  assert.match(output, /443/);
});

test('red 复盘替换账号占位符', () => {
  const game = newGame();
  const output = texts(game.console.run('red'));
  assert.match(output, /swaks/);
  assert.match(output, /li\.na@example-corp\.test/);
  assert.ok(!output.includes('${account}'));
});

test('why 给出作用来源与结论边界', () => {
  const game = newGame();
  const output = texts(game.console.run('why'));
  assert.match(output, /为什么成功/);
  assert.match(output, /结论边界/);
});

// ---------------------------------------------------------------------------
// 控制点
// ---------------------------------------------------------------------------
test('iptables 命中当前阶段并控制事件', () => {
  const game = newGame();
  const event = phishing(game);
  const before = game.player.actionPoints;
  const output = texts(game.console.run('iptables -A INPUT -s 198.51.100.23 -j DROP'));
  assert.match(output, /命中当前阶段/);
  assert.equal(event.contained, true);
  assert.equal(game.player.actionPoints, before - 1);
});

test('重复规则不重复扣费', () => {
  const game = newGame();
  game.console.run('iptables -A INPUT -s 198.51.100.23 -j DROP');
  const ap = game.player.actionPoints;
  assert.match(texts(game.console.run('iptables -A INPUT -s 198.51.100.23 -j DROP')), /规则已存在/);
  assert.equal(game.player.actionPoints, ap);
});

test('未命中时解释边界', () => {
  const game = newGame();
  const event = phishing(game);
  const output = texts(game.console.run('iptables -A INPUT -s 203.0.113.99 -j DROP'));
  assert.match(output, /没有命中/);
  assert.match(output, /边界/);
  assert.equal(event.contained, false);
});

test('WAF 挡不住钓鱼邮件', () => {
  const game = newGame();
  const output = texts(game.console.run('waf block /upload.php'));
  assert.match(output, /没有命中/);
  assert.equal(phishing(game).contained, false);
});

test('EDR kill 要求先控制', () => {
  const game = newGame();
  assert.match(texts(game.console.run('edr kill PC-01')), /先隔离/);
  assert.equal(phishing(game).eradicated, false);
});

test('EDR kill 在控制后清除根因', () => {
  const game = newGame();
  const event = phishing(game);
  game.containEvent(event, '隔离设备', { deviceId: 'PC-01' });
  assert.match(texts(game.console.run('edr kill PC-01')), /根因移除|终止恶意进程/);
  assert.equal(event.eradicated, true);
});

test('ad revoke 命中认证证据', () => {
  const game = newGame();
  const event = phishing(game);
  event.stageIndex = 2;
  game.telemetry.refresh();
  const output = texts(game.console.run('ad revoke li.na'));
  assert.match(output, /命中当前阶段/);
  assert.equal(event.contained, true);
  assert.equal(event.credentialsReset, true);
});

test('dns sinkhole 命中域名解析', () => {
  const game = newGame();
  const event = phishing(game);
  const output = texts(game.console.run('dns sinkhole paypa1-secure.example.com'));
  assert.match(output, /命中当前阶段/);
  assert.equal(event.contained, true);
});

test('端口规则能预判并拦住下一跳', () => {
  const game = newGame();
  const event = phishing(game);
  game.console.run('iptables -A INPUT -s 198.51.100.23 -p tcp --dport 443 -j DROP');
  assert.equal(event.contained, false);
  assert.match(game.console.advanceBlock(event), /命中预演流量/);
});

test('没有规则时不阻断推进', () => {
  const game = newGame();
  assert.equal(game.console.advanceBlock(phishing(game)), '');
});

test('AP 不足时拒绝执行', () => {
  const game = newGame();
  game.player.actionPoints = 0;
  assert.match(texts(game.console.run('iptables -A INPUT -s 198.51.100.23 -j DROP')), /AP 不足/);
  assert.equal(phishing(game).contained, false);
});

// ---------------------------------------------------------------------------
// 存档
// ---------------------------------------------------------------------------
test('存档保留控制规则与证据板', () => {
  const game = newGame();
  game.console.run('grep paypa1 /var/log/dns.log');
  game.console.run('iptables -A INPUT -s 198.51.100.23 -j DROP');
  const [ok] = game.saveManager.save(game);
  assert.equal(ok, true);
  game.console.rules = [];
  const [loaded] = game.saveManager.load(game);
  assert.equal(loaded, true);
  assert.equal(game.console.rules.length, 1);
  assert.ok(game.telemetry.collected.size > 0);
});

// ---------------------------------------------------------------------------
let passed = 0;
let failed = 0;
for (const [name, fn] of tests) {
  try {
    fn();
    passed += 1;
    console.log(`  ok  ${name}`);
  } catch (error) {
    failed += 1;
    console.error(`  FAIL ${name}`);
    console.error(`       ${error && error.message ? error.message : error}`);
  }
}
console.log(`\n${passed}/${tests.length} 通过${failed ? `，${failed} 失败` : ''}`);
process.exit(failed ? 1 : 0);
