#!/usr/bin/env node
/* HACKTI 网页版浏览器测试：红蓝对抗选边 → 终端 → 结算。 */
import { openSession, sleep } from './cdp.mjs';

const session = await openSession({ width: 1440, height: 900, url: process.env.HACKTI_URL || undefined });

try {
  session.check('启动即选边', await session.evaluate(`__hackti.state === 'boot'`));
  const boot = await session.evaluate(`document.getElementById('term-screen').textContent`);
  session.check('启动页包含红蓝两边', boot.includes('RED') && boot.includes('BLUE') && boot.includes('14 回合'));
  await session.evaluate(`__hackti.submit('difficulty hard')`);
  session.check('难度可切换', await session.evaluate(`__hackti.difficulty === 'hard'`));
  await session.evaluate(`__hackti.submit('difficulty normal')`);
  await session.evaluate(`__hackti.submit('profile')`);
  session.check('生涯档案可查看', (await session.evaluate(`document.getElementById('term-screen').textContent`)).includes('OPERATOR PROFILE'));

  // 详细手册：真实键盘输入 guide，翻页后退出。
  await session.evaluate(`document.getElementById('term-input').focus()`);
  await session.send('Input.insertText', { text: 'guide' });
  await session.send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Enter', code: 'Enter', windowsVirtualKeyCode: 13, nativeVirtualKeyCode: 13 });
  await session.send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'Enter', code: 'Enter', windowsVirtualKeyCode: 13, nativeVirtualKeyCode: 13 });
  await sleep(150);
  session.check('手册可以打开', await session.evaluate(`__hackti.state === 'guide'`));
  session.check('手册第一页内容', (await session.evaluate(`document.getElementById('term-screen').textContent`)).includes('先读我'));
  await session.evaluate(`__hackti.submit('next')`);
  session.check('手册可以翻页', await session.evaluate(`__hackti.guidePage === 1`));
  await session.evaluate(`__hackti.submit('abort')`);
  session.check('手册可以退出', await session.evaluate(`__hackti.state === 'boot'`));

  // 教程：真实键盘输入 tutorial blue，按步骤走完。
  await session.evaluate(`document.getElementById('term-input').focus()`);
  await session.send('Input.insertText', { text: 'tutorial blue' });
  await session.send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Enter', code: 'Enter', windowsVirtualKeyCode: 13, nativeVirtualKeyCode: 13 });
  await session.send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'Enter', code: 'Enter', windowsVirtualKeyCode: 13, nativeVirtualKeyCode: 13 });
  await sleep(150);
  session.check('教程可以启动', await session.evaluate(`__hackti.state === 'tutorial' && __hackti.lesson.side === 'blue'`));
  for (const command of [
    'whoami',
    'alerts',
    'iptables -A INPUT -s 203.0.113.77 -j DROP',
    'reset ssh',
    'patch upload',
    'edr kill shell',
    'trace',
  ]) {
    await session.evaluate(`__hackti.submit(${JSON.stringify(command)})`);
    await sleep(60);
  }
  session.check('教程可以完成', await session.evaluate(`__hackti.state === 'tutorial_end' && __hackti.lesson.completed`));
  session.check('教程完成提示', (await session.evaluate(`document.getElementById('term-screen').textContent`)).includes('教程完成'));

  await session.evaluate(`__hackti.submit('red')`);
  await sleep(120);
  session.check('教程后可以开正式对局', await session.evaluate(`__hackti.state === 'duel' && __hackti.duel.side === 'red'`));

  // 真实键盘输入：先重开一局，验证 Enter 能提交 red。
  await session.evaluate(`__hackti.submit('switch')`);
  await session.evaluate(`document.getElementById('term-input').focus()`);
  await session.send('Input.insertText', { text: 'red' });
  await session.send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Enter', code: 'Enter', windowsVirtualKeyCode: 13, nativeVirtualKeyCode: 13 });
  await session.send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'Enter', code: 'Enter', windowsVirtualKeyCode: 13, nativeVirtualKeyCode: 13 });
  await sleep(120);
  session.check('进入红队对局', await session.evaluate(`__hackti.state === 'duel' && __hackti.duel.side === 'red'`));
  session.check('HUD 显示两个 flag', (await session.evaluate(`document.getElementById('hud').textContent`)).includes('FLAGS'));

  await session.evaluate(`__hackti.submit('nmap -sV 203.0.113.10')`);
  await sleep(120);
  const scan = await session.evaluate(`document.getElementById('term-screen').textContent`);
  session.check('nmap 输出真实服务', scan.includes('OpenSSH') && scan.includes('22'));
  session.check('蓝队 AI 有反应', scan.includes('蓝队 AI'));
  session.check('检测度上升', (await session.evaluate(`__hackti.duel.world.detection`)) > 0);

  for (const command of [
    'proxy rotate',
    'hydra -l admin -P rockyou.txt ssh://203.0.113.10',
    'ssh admin@203.0.113.10',
    'cat /var/www/html/flag.txt',
    'cat /var/www/html/config.php',
    'mysql -h 10.0.1.30 -u dbadmin -p S3cretDb! -e "select * from secrets"',
    'nmap -sS 203.0.113.10',
    'nmap -sS 203.0.113.10',
    'exfil',
  ]) {
    if (await session.evaluate(`__hackti.state !== 'duel'`)) break;
    await session.evaluate(`__hackti.submit(${JSON.stringify(command)})`);
    await sleep(80);
  }
  session.check('红队可以赢下对局', await session.evaluate(`__hackti.state === 'end' && __hackti.duel.winner === 'red'`));
  session.check('结算显示 MATCH OVER', (await session.evaluate(`document.getElementById('term-screen').textContent`)).includes('MATCH OVER'));

  await session.evaluate(`__hackti.submit('rematch')`);
  session.check('rematch 重开', await session.evaluate(`__hackti.state === 'duel' && __hackti.duel.winner === ''`));

  await session.evaluate(`__hackti.submit('switch')`);
  await session.evaluate(`__hackti.submit('blue')`);
  await sleep(100);
  session.check('可以换到蓝队', await session.evaluate(`__hackti.state === 'duel' && __hackti.duel.side === 'blue'`));
  await session.evaluate(`__hackti.submit('reset ssh')`);
  session.check('蓝队能重置口令', (await session.evaluate(`document.getElementById('term-screen').textContent`)).includes('口令已强制重置'));
  await session.screenshot('hackti-duel');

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
