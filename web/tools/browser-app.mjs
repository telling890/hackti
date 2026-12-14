#!/usr/bin/env node
/* HACKTI 网页版浏览器测试：合同 → 任务 → 终端 → 结算。 */
import { openSession, sleep } from './cdp.mjs';

const session = await openSession({ width: 1440, height: 900 });

try {
  session.check('启动即终端合同界面', await session.evaluate(`__hackti.state === 'boot'`));
  const boot = await session.evaluate(`document.getElementById('term-screen').textContent`);
  session.check('合同列表包含三个任务', boot.includes('上传点') && boot.includes('弱口令') && boot.includes('三跳横向'));
  session.check('HUD 显示合同状态', (await session.evaluate(`document.getElementById('hud').textContent`)).includes('CONTRACTS'));

  await session.evaluate(`__hackti.submit('select 03')`);
  session.check('前置未完成时锁定 03', await session.evaluate(`__hackti.state === 'boot' && document.getElementById('term-screen').textContent.includes('还没解锁')`));

  await session.evaluate(`__hackti.submit('select 02')`);
  await sleep(120);
  session.check('进入 02 弱口令任务', await session.evaluate(`__hackti.state === 'mission' && __hackti.missionId === 'weak-ssh'`));
  session.check('HUD 显示任务与目标', (await session.evaluate(`document.getElementById('hud').textContent`)).includes('OBJECTIVE'));

  await session.evaluate(`__hackti.submit('nmap -sV 203.0.113.10')`);
  await sleep(120);
  const scan = await session.evaluate(`document.getElementById('term-screen').textContent`);
  session.check('nmap 输出真实服务', scan.includes('OpenSSH') && scan.includes('22'));
  session.check('检测度上升', (await session.evaluate(`__hackti.engine.world.detection`)) > 0);

  for (const command of [
    'hydra -l admin -P rockyou.txt ssh://203.0.113.10',
    'ssh admin@203.0.113.10',
    'cat /home/admin/flag.txt',
  ]) {
    await session.evaluate(`__hackti.submit(${JSON.stringify(command)})`);
    await sleep(100);
  }
  session.check('拿到 flag 后进入复盘', await session.evaluate(`__hackti.state === 'debrief' && __hackti.lastOutcome === '成功'`));
  const debrief = await session.evaluate(`document.getElementById('term-screen').textContent`);
  session.check('复盘显示得分与评级', debrief.includes('得分') && debrief.includes('评级'));
  session.check('进度写入 localStorage', await session.evaluate(`Boolean(JSON.parse(localStorage.getItem('hackti.progress.v1')).completed['weak-ssh'])`));

  await session.evaluate(`__hackti.submit('retry')`);
  session.check('retry 重开任务', await session.evaluate(`__hackti.state === 'mission'`));
  await session.screenshot('hackti-app');

  await session.resize(390, 844, true);
  await sleep(200);
  const columns = await session.evaluate(`getComputedStyle(document.querySelector('.shell')).gridTemplateColumns`);
  session.check('手机端单列布局', !columns.includes(' '), columns);

  session.check('无页面异常', session.pageErrors.length === 0, session.pageErrors.join(' | '));
  session.check('无 console.error', session.consoleErrors.length === 0, session.consoleErrors.join(' | '));

  const failed = session.summary();
  await session.close();
  process.exit(failed > 0 ? 1 : 0);
} catch (error) {
  console.error(error && error.stack ? error.stack : error);
  await session.close();
  process.exit(1);
}
