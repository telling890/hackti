/* 真实防御手段（Defense Playbook）：6 种现实安全控制的校验与效果。
 * 与桌面版 systems/playbook.py 一一对应：
 *   1. 客观前置（没调查、AP/资金不足、没有 IP / 账号、尚未控制）→ 直接拒绝；
 *   2. 判断类前置（类型或层不匹配）→ 允许执行，但不生效，资源照扣；
 *   3. 本模块只做“校验 + 效果”，界面通过 game.availableTechniques() 取列表。
 */
(function (global) {
  'use strict';
  const ZDD = (global.ZDD = global.ZDD || {});

  // 沙箱能分析的样本来源：邮件附件、Web 落地文件、零日利用链
  const SANDBOX_TYPES = ['钓鱼邮件', 'Web 流量异常', '零日漏洞'];
  // WAF / 虚拟补丁只对对外 Web 面有效
  const WEB_TYPES = ['Web 流量异常', '零日漏洞'];
  // 没有 EDR 代理的设备（网络设备）
  const NO_EDR_DEVICES = ['GW-01'];

  const TECHNIQUES = [
    {
      id: 'siem_hunt',
      name: '威胁狩猎（SIEM 关联检索）',
      layer: '情报',
      ap: 1,
      money: 20,
      effect: 'intel',
      summary: '用已有关键字在全区日志里反查，找出同一批攻击者的其它痕迹。',
      requirement: '需要先调查过这条告警',
    },
    {
      id: 'sandbox',
      name: '邮件 / 样本沙箱',
      layer: '情报',
      ap: 1,
      money: 30,
      effect: 'intel',
      summary: '把附件或落地样本丢进沙箱跑一遍，看它到底想做什么。',
      requirement: '需要先调查；适用于钓鱼、Web、零日类事件',
    },
    {
      id: 'edr_kill',
      name: 'EDR 终止恶意进程',
      layer: '主机',
      ap: 2,
      money: 40,
      effect: 'eradicate',
      summary: '在主机上直接杀掉恶意进程并删除持久化，根因随之消失。',
      requirement: '需要先调查并已控制该事件；只能用在有 EDR 代理的设备上',
      needContained: true,
    },
    {
      id: 'waf_rule',
      name: 'WAF 虚拟补丁',
      layer: '网络',
      ap: 1,
      money: 50,
      effect: 'contain',
      summary: '在 WAF 上加一条拦截规则，替还没打上的补丁挡一段时间。',
      requirement: '需要先调查；只对 Web / 零日类事件有效',
    },
    {
      id: 'block_ioc',
      name: 'IOC 封禁（IP / 域名 / 哈希）',
      layer: '网络',
      ap: 1,
      money: 15,
      effect: 'contain',
      summary: '把已确认的恶意 IOC 下发到防火墙与 DNS 黑洞。',
      requirement: '需要先调查；该事件必须有明确的来源 IP',
      needIp: true,
    },
    {
      id: 'mfa_lock',
      name: '强制 MFA / 吊销会话',
      layer: '身份',
      ap: 1,
      money: 25,
      effect: 'contain',
      summary: '把涉事账号的会话全部踢下线，并要求重新做多因子认证。',
      requirement: '需要先调查；该事件必须关联到具体账号',
      needAccount: true,
    },
  ];

  const BY_ID = new Map(TECHNIQUES.map((item) => [item.id, item]));

  function get(techniqueId) {
    return BY_ID.get(String(techniqueId)) || null;
  }

  // ------------------------------------------------------------------
  // 客观前置：只判断“有没有资格动手”，不判断“选得对不对”
  // ------------------------------------------------------------------
  function checkTechnique(game, event, technique) {
    if (!technique) return [false, '没有这个安全控制'];
    if (!game || game.state !== 'playing') return [false, '本局已结束'];
    if (!event) return [false, '先选中一条告警'];
    if (event.eradicated) return [false, '该事件已经清除'];
    if (Number(event.investigations || 0) <= 0) return [false, '先调查告警，拿到证据再动手'];
    if (technique.needContained && !event.contained) {
      return [false, '先隔离或关停把攻击控制住，EDR 才有机会杀进程'];
    }
    if (technique.needIp && !String(event.sourceIp || '').trim()) {
      return [false, '这条事件没有可封禁的来源 IP'];
    }
    if (technique.needAccount && !String(event.account || '').trim()) {
      return [false, '这条事件没有关联账号，无法吊销会话'];
    }
    const player = game.player;
    if (Number(player.actionPoints) < technique.ap) {
      return [false, `AP 不足（需要 ${technique.ap} 点）`];
    }
    if (Number(player.funds) < technique.money) {
      return [false, `资金不足（需要 ¥${technique.money}）`];
    }
    return [true, ''];
  }

  // ------------------------------------------------------------------
  // 具体效果：与 playbook.py 的 _do_* 一一对应
  // ------------------------------------------------------------------
  function doSiemHunt(game, event) {
    const campaign = String(event.campaignId || '');
    const peers = game.events.events.filter((item) => (
      item !== event
      && campaign
      && String(item.campaignId || '') === campaign
      && !item.eradicated
    ));
    if (!peers.length) {
      const clue = event.revealNextClue();
      if (!clue) return [false, '检索跑完了：这条事件在当前阶段没有更多可观察痕迹'];
      return [true, `检索命中本事件的新痕迹：${clue}`];
    }
    const found = [];
    for (const peer of peers) {
      if (Number(peer.investigations || 0) <= 0) peer.investigations = 1;
      const clue = peer.revealNextClue();
      for (const alert of game.events.alerts) {
        if (alert.eventId === peer.eventId && !alert.investigated) {
          alert.markInvestigated('情报');
        }
      }
      if (clue) found.push(`「${peer.name}」${clue}`);
    }
    if (!found.length) return [false, '检索到同源事件，但它们当前阶段没有新的可观察痕迹'];
    return [true, `检索命中同源痕迹：${found.slice(0, 3).join('；')}`];
  }

  function doSandbox(game, event) {
    const eventType = String(event.eventType || '');
    if (!SANDBOX_TYPES.includes(eventType)) {
      return [false, `沙箱只分析邮件附件与 Web 落地样本，「${eventType}」这类事件要在主机上处置`];
    }
    const clue = event.revealNextClue();
    if (!clue) return [false, '样本已经分析过了，没有更多可观察行为'];
    return [true, `沙箱输出：${clue}`];
  }

  function doEdrKill(game, event) {
    const deviceId = String(event.activeDeviceId || '');
    if (NO_EDR_DEVICES.includes(deviceId)) {
      return [false, `${deviceId} 是网络设备，没有 EDR 代理；这类入口请用 WAF 或 IOC 封禁`];
    }
    game.eradicateEvent(event, 'EDR 终止恶意进程', { deviceId });
    return [true, `已在 ${deviceId} 上终止恶意进程并清除持久化，根因已移除`];
  }

  function doWafRule(game, event) {
    const eventType = String(event.eventType || '');
    if (!WEB_TYPES.includes(eventType)) {
      return [false, `WAF 只能挡已知的 Web 请求模式，「${eventType}」不经过 HTTP 面`];
    }
    const deviceId = String(event.activeDeviceId || '');
    game.containEvent(event, 'WAF 虚拟补丁', { deviceId });
    // 虚拟补丁买时间：把下一次推进推迟一个回合
    event.lastAdvanceTurn = Number(game.turn);
    return [true, 'WAF 规则已生效：攻击被挡在入口，下一次推进被推迟一个回合'];
  }

  function doBlockIoc(game, event) {
    const sourceIp = String(event.sourceIp || '').trim();
    if (!sourceIp) return [false, '没有已确认的 IOC 可下发'];
    const deviceId = String(event.activeDeviceId || '');
    game.containEvent(event, 'IOC 封禁', { deviceId });
    event.sourceBlocked = true;
    return [true, `IOC ${sourceIp} 已下发到防火墙与 DNS 黑洞，来源被切断`];
  }

  function doMfaLock(game, event) {
    const account = String(event.account || '').trim();
    if (!account) return [false, '这条事件没有关联账号'];
    const deviceId = String(event.activeDeviceId || '');
    game.containEvent(event, 'MFA / 会话吊销', { deviceId });
    event.credentialsReset = true;
    return [true, `${account} 的会话已全部失效，账号需要重新做多因素认证`];
  }

  const HANDLERS = {
    siem_hunt: doSiemHunt,
    sandbox: doSandbox,
    edr_kill: doEdrKill,
    waf_rule: doWafRule,
    block_ioc: doBlockIoc,
    mfa_lock: doMfaLock,
  };

  function executeTechnique(game, event, technique) {
    if (!technique) return [false, '没有这个安全控制'];
    const handler = HANDLERS[technique.id];
    if (!handler) return [false, `未实现的安全控制：${technique.id}`];
    return handler(game, event);
  }

  /** 给界面用的列表：每条控制的说明、代价、当前能不能点、不能点的原因。 */
  function techniqueView(game, event) {
    return TECHNIQUES.map((technique) => {
      const [enabled, reason] = checkTechnique(game, event, technique);
      return {
        id: technique.id,
        name: technique.name,
        layer: technique.layer,
        ap: technique.ap,
        money: technique.money,
        summary: technique.summary,
        requirement: technique.requirement,
        enabled,
        reason,
      };
    });
  }

  ZDD.Defense = {
    TECHNIQUES,
    get,
    checkTechnique,
    executeTechnique,
    techniqueView,
  };
})(typeof globalThis !== 'undefined' ? globalThis : this);

