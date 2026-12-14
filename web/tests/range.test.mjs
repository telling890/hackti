/* 红蓝靶场（Cyber Range）网页端测试。
 * 直接加载 range.js，验证世界模型、攻击链、防守动作与传感器。
 * 运行：node tests/range.test.mjs
 */
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';
import { dirname, resolve } from 'node:path';
import { readFileSync } from 'node:fs';
import assert from 'node:assert/strict';

const require = createRequire(import.meta.url);
const here = dirname(fileURLToPath(import.meta.url));
const root = resolve(here, '..');

require(`${root}/js/data/game-data.js`);
require(`${root}/js/core/range.js`);

const ZDD = globalThis.ZDD;
const tests = [];
function test(name, fn) {
  tests.push([name, fn]);
}

function newEngine() {
  return ZDD.RangeEngine.load();
}

function text(lines) {
  return lines.map((line) => line.text).join('\n');
}

function enterWeb(engine) {
  text(engine.run('hydra -l admin -P rockyou.txt ssh://203.0.113.10'));
  text(engine.run('ssh admin@203.0.113.10'));
}

// ---------------------------------------------------------------------------
// 世界
// ---------------------------------------------------------------------------
test('场景：两台主机，DB 只允许 WEB 访问', () => {
  const engine = newEngine();
  assert.equal(Object.keys(engine.world.hosts).length, 2);
  assert.equal(engine.world.canReach('WEB-01', 'DB-01'), true);
  assert.equal(engine.world.canReach('ATK', 'DB-01'), false);
  assert.equal(engine.world.canReach('ATK', 'WEB-01'), true);
});

test('任务：列出并切换到弱口令', () => {
  const engine = newEngine();
  const list = text(engine.run('missions'));
  assert.match(list, /上传点/);
  assert.match(list, /弱口令/);
  assert.match(list, /三跳横向/);
  engine.run('mission weak-ssh');
  assert.equal(engine.world.rangeId, 'weak-ssh');
});

test('场景：不发起任何真实网络请求', () => {
  const source = readFileSync(`${root}/js/core/range.js`, 'utf8');
  assert.ok(!source.includes('fetch('));
  assert.ok(!source.includes('XMLHttpRequest'));
  assert.ok(!source.includes('http.request'));
});

// ---------------------------------------------------------------------------
// 红队
// ---------------------------------------------------------------------------
test('nmap 找到 22 / 80，并触发扫描告警', () => {
  const engine = newEngine();
  const output = text(engine.run('nmap -sV 203.0.113.10'));
  assert.match(output, /OpenSSH/);
  assert.match(output, /nginx/);
  assert.equal(engine.world.alerts[0].kind, 'scan');
});

test('gobuster 找到上传点', () => {
  const engine = newEngine();
  assert.match(text(engine.run('gobuster dir -u http://203.0.113.10 -w common.txt')), /\/upload\.php/);
});

test('hydra 找到弱口令，ssh 切换 shell', () => {
  const engine = newEngine();
  assert.match(text(engine.run('hydra -l admin -P rockyou.txt ssh://203.0.113.10')), /Summer2026!/);
  engine.run('ssh admin@203.0.113.10');
  assert.equal(engine.world.shellHost, 'WEB-01');
  assert.match(engine.prompt, /admin@WEB-01/);
});

test('上传 webshell 并执行命令', () => {
  const engine = newEngine();
  enterWeb(engine);
  engine.run('curl -F file=@shell.php http://203.0.113.10/upload.php');
  assert.equal(engine.world.shellUploaded, true);
  const output = text(engine.run('curl "http://203.0.113.10/uploads/shell.php?cmd=id"'));
  assert.match(output, /www-data/);
  assert.ok(engine.world.processes.some((item) => item.cmdline.includes('sh -c id')));
});

test('上传 / webshell 触发 http 与 edr 告警', () => {
  const engine = newEngine();
  enterWeb(engine);
  engine.run('curl -F file=@shell.php http://203.0.113.10/upload.php');
  engine.run('curl "http://203.0.113.10/uploads/shell.php?cmd=id"');
  const kinds = new Set(engine.world.alerts.map((item) => item.kind));
  assert.ok(kinds.has('upload'));
  assert.ok(kinds.has('webshell'));
});

test('config.php 泄露数据库凭据', () => {
  const engine = newEngine();
  enterWeb(engine);
  assert.match(text(engine.run('cat /var/www/html/config.php')), /db_pass/);
  assert.deepEqual(engine.world.knownDbCreds, ['dbadmin', 'S3cretDb!']);
});

test('从攻击机直接连 DB 失败', () => {
  const engine = newEngine();
  const output = text(engine.run('mysql -h 10.0.1.30 -u dbadmin -p S3cretDb! -e "select * from secrets"'));
  assert.match(output, /2003/);
  assert.equal(engine.world.flagRead, false);
});

test('完整链路拿到 flag', () => {
  const engine = newEngine();
  enterWeb(engine);
  engine.run('curl -F file=@shell.php http://203.0.113.10/upload.php');
  engine.run('cat /var/www/html/config.php');
  const output = text(engine.run('mysql -h 10.0.1.30 -u dbadmin -p S3cretDb! -e "select * from secrets"'));
  assert.match(output, /FLAG\{/);
  assert.equal(engine.world.capturedFlags.has('db'), true);
  assert.equal(engine.world.flagRead, false);
  engine.run('cat /var/www/html/flag.txt');
  assert.equal(engine.world.flagRead, true);
  engine.run('exfil');
  assert.equal(engine.world.exfiltrated, true);
});

test('弱口令任务：读文件拿 flag', () => {
  const engine = ZDD.RangeEngine.load('weak-ssh');
  engine.run('nmap -sV 203.0.113.10');
  engine.run('hydra -l admin -P rockyou.txt ssh://203.0.113.10');
  engine.run('ssh admin@203.0.113.10');
  const output = text(engine.run('cat /home/admin/flag.txt'));
  assert.match(output, /FLAG\{weak-ssh/);
  assert.equal(engine.world.flagRead, true);
});

test('三跳横向：必须逐级跳', () => {
  const engine = ZDD.RangeEngine.load('pivot');
  engine.run('nmap -sV 192.0.2.101');
  engine.run('hydra -l wang -P rockyou.txt ssh://192.0.2.101');
  engine.run('ssh wang@192.0.2.101');
  assert.match(text(engine.run('mysql -h 10.0.1.30 -u dbadmin -p S3cretDb! -e "select * from secrets"')), /No route/);
  engine.run('nmap -sV 10.0.1.20');
  engine.run('hydra -l admin -P rockyou.txt ssh://10.0.1.20');
  engine.run('ssh admin@10.0.1.20');
  engine.run('cat /var/www/html/config.php');
  assert.match(text(engine.run('mysql -h 10.0.1.30 -u dbadmin -p S3cretDb! -e "select * from secrets"')), /FLAG\{pivot/);
});

test('trace 显示传感器投影', () => {
  const engine = newEngine();
  engine.run('nmap -sV 203.0.113.10');
  const output = text(engine.run('trace'));
  assert.match(output, /netflow/);
  assert.match(output, /端口扫描/);
});

test('debrief 给 ATT&CK 与拦截建议', () => {
  const engine = newEngine();
  enterWeb(engine);
  engine.run('curl -F file=@shell.php http://203.0.113.10/upload.php');
  const output = text(engine.run('debrief'));
  assert.match(output, /ATT&CK/);
  assert.match(output, /T1595/);
  assert.match(output, /WAF/);
});

// ---------------------------------------------------------------------------
// 蓝队
// ---------------------------------------------------------------------------
test('WAF 挡住上传', () => {
  const engine = newEngine();
  enterWeb(engine);
  engine.run('persona blue');
  engine.run('waf block /upload.php');
  engine.run('persona red');
  assert.match(text(engine.run('curl -F file=@shell.php http://203.0.113.10/upload.php')), /403/);
  assert.equal(engine.world.shellUploaded, false);
});

test('补丁挡住上传', () => {
  const engine = newEngine();
  enterWeb(engine);
  engine.run('persona blue');
  engine.run('patch upload');
  engine.run('persona red');
  assert.match(text(engine.run('curl -F file=@shell.php http://203.0.113.10/upload.php')), /403/);
});

test('防火墙挡住扫描与爆破', () => {
  const engine = newEngine();
  engine.run('persona blue');
  engine.run('iptables -A INPUT -s 203.0.113.77 -j DROP');
  engine.run('persona red');
  assert.match(text(engine.run('nmap -sV 203.0.113.10')), /ignored states/);
  assert.match(text(engine.run('hydra -l admin -P rockyou.txt ssh://203.0.113.10')), /timeout/);
});

test('EDR 杀掉 webshell', () => {
  const engine = newEngine();
  enterWeb(engine);
  engine.run('curl -F file=@shell.php http://203.0.113.10/upload.php');
  engine.run('persona blue');
  engine.run('edr kill shell');
  engine.run('persona red');
  assert.match(text(engine.run('curl "http://203.0.113.10/uploads/shell.php?cmd=id"')), /404/);
});

test('蓝队控制点要求 blue 身份', () => {
  const engine = newEngine();
  assert.match(text(engine.run('iptables -A INPUT -s 203.0.113.77 -j DROP')), /persona blue/);
});

test('红队动作要求 red 身份', () => {
  const engine = newEngine();
  engine.run('persona blue');
  assert.match(text(engine.run('nmap -sV 203.0.113.10')), /persona red/);
});

test('蓝队能看告警 / netflow / http 日志', () => {
  const engine = newEngine();
  engine.run('nmap -sV 203.0.113.10');
  engine.run('gobuster dir -u http://203.0.113.10 -w common.txt');
  engine.run('persona blue');
  assert.match(text(engine.run('alerts')), /端口扫描/);
  assert.match(text(engine.run('netflow')), /203\.0\.113\.77/);
  assert.match(text(engine.run('http-log')), /GET/);
});

// ---------------------------------------------------------------------------
// 回合
// ---------------------------------------------------------------------------
test('回合用尽后拒绝继续', () => {
  const engine = newEngine();
  for (let index = 0; index <= engine.world.maxTicks; index += 1) {
    engine.run('nmap -sV 203.0.113.10');
  }
  assert.match(text(engine.run('nmap -sV 203.0.113.10')), /回合用完|蓝队/);
});

test('status 与 help', () => {
  const engine = newEngine();
  assert.match(text(engine.run('status')), /回合/);
  assert.match(text(engine.run('help')), /nmap/);
});

test('静默扫描不触发扫描告警', () => {
  const engine = newEngine();
  engine.run('nmap -sS 203.0.113.10');
  assert.equal(engine.world.alerts.some((item) => item.kind === 'scan'), false);
});

test('exfil 需要两个 flag 和 shell', () => {
  const engine = newEngine();
  assert.match(text(engine.run('exfil')), /还差 flag/);
  enterWeb(engine);
  engine.run('cat /var/www/html/flag.txt');
  engine.run('cat /var/www/html/config.php');
  engine.run('mysql -h 10.0.1.30 -u dbadmin -p S3cretDb! -e "select * from secrets"');
  engine.run('exfil');
  assert.equal(engine.world.exfiltrated, true);
});

test('egress block 能暂时阻止 exfil', () => {
  const engine = newEngine();
  enterWeb(engine);
  engine.run('cat /var/www/html/flag.txt');
  engine.run('cat /var/www/html/config.php');
  engine.run('mysql -h 10.0.1.30 -u dbadmin -p S3cretDb! -e "select * from secrets"');
  engine.world.persona = 'blue';
  engine.run('egress block');
  engine.world.persona = 'red';
  assert.match(text(engine.run('exfil')), /封锁/);
  assert.equal(engine.world.exfiltrated, false);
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
