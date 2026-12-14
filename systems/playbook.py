# -*- coding: utf-8 -*-
"""真实防御手段（Defense Playbook）。

设计口径（与 design/新玩法-真实防御手段.md 一致）：

1. 每个手段都是现实中存在的安全控制：SIEM 关联检索、邮件沙箱、EDR 终止进程、
   WAF 虚拟补丁、IOC 封禁、MFA / 会话吊销；
2. **客观前置**（没调查、没账号、没来源 IP、AP/资金不够）→ 直接禁用并给出原因；
3. **判断类前置**（这层该不该用这个手段）→ 允许执行，但不生效、照常扣 AP 与资金，
   并写清真实原因（真实运维里选错工具就是这样）；
4. 本模块只做“校验 + 效果”，不碰界面；界面通过 game.available_techniques() 取列表。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, TYPE_CHECKING

if TYPE_CHECKING:  # 仅用于类型提示，避免循环 import
    from game import Game


# 沙箱能分析的样本来源：邮件附件、Web 落地文件、零日利用链
SANDBOX_TYPES = frozenset({"钓鱼邮件", "Web 流量异常", "零日漏洞"})
# WAF / 虚拟补丁只对对外 Web 面有效
WEB_TYPES = frozenset({"Web 流量异常", "零日漏洞"})
# 没有 EDR 代理的设备（网络设备）
NO_EDR_DEVICES = frozenset({"GW-01"})


@dataclass(frozen=True)
class Technique:
    """一种真实安全控制。"""

    id: str
    name: str
    layer: str          # 情报 / 网络 / 主机 / 身份
    ap: int
    money: int
    effect: str         # intel / contain / eradicate
    summary: str        # 一句话：它到底做什么
    requirement: str    # 面向玩家写的前置条件
    need_ip: bool = False
    need_account: bool = False
    need_contained: bool = False


TECHNIQUES: tuple[Technique, ...] = (
    Technique(
        id="siem_hunt",
        name="威胁狩猎（SIEM 关联检索）",
        layer="情报",
        ap=1,
        money=20,
        effect="intel",
        summary="用已有关键字在全区日志里反查，找出同一批攻击者的其它痕迹。",
        requirement="需要先调查过这条告警",
    ),
    Technique(
        id="sandbox",
        name="邮件 / 样本沙箱",
        layer="情报",
        ap=1,
        money=30,
        effect="intel",
        summary="把附件或落地样本丢进沙箱跑一遍，看它到底想做什么。",
        requirement="需要先调查；适用于钓鱼、Web、零日类事件",
    ),
    Technique(
        id="edr_kill",
        name="EDR 终止恶意进程",
        layer="主机",
        ap=2,
        money=40,
        effect="eradicate",
        summary="在主机上直接杀掉恶意进程并删除持久化，根因随之消失。",
        requirement="需要先调查并已控制该事件；只能用在有 EDR 代理的设备上",
        need_contained=True,
    ),
    Technique(
        id="waf_rule",
        name="WAF 虚拟补丁",
        layer="网络",
        ap=1,
        money=50,
        effect="contain",
        summary="在 WAF 上加一条拦截规则，替还没打上的补丁挡一段时间。",
        requirement="需要先调查；只对 Web / 零日类事件有效",
    ),
    Technique(
        id="block_ioc",
        name="IOC 封禁（IP / 域名 / 哈希）",
        layer="网络",
        ap=1,
        money=15,
        effect="contain",
        summary="把已确认的恶意 IOC 下发到防火墙与 DNS 黑洞。",
        requirement="需要先调查；该事件必须有明确的来源 IP",
        need_ip=True,
    ),
    Technique(
        id="mfa_lock",
        name="强制 MFA / 吊销会话",
        layer="身份",
        ap=1,
        money=25,
        effect="contain",
        summary="把涉事账号的会话全部踢下线，并要求重新做多因子认证。",
        requirement="需要先调查；该事件必须关联到具体账号",
        need_account=True,
    ),
)

_BY_ID = {item.id: item for item in TECHNIQUES}


class Playbook:
    """校验与执行真实防御手段。"""

    def __init__(self) -> None:
        self.techniques = TECHNIQUES

    # ------------------------------------------------------------------
    # 查询
    # ------------------------------------------------------------------
    def all(self) -> tuple[Technique, ...]:
        return self.techniques

    def get(self, technique_id: str) -> Technique | None:
        return _BY_ID.get(str(technique_id))

    # ------------------------------------------------------------------
    # 客观前置：只判断“有没有资格动手”，不判断“选得对不对”
    # ------------------------------------------------------------------
    def check(self, game: "Game", event: Any, technique: Technique) -> tuple[bool, str]:
        if getattr(game, "state", "playing") != "playing":
            return False, "本局已结束"
        if event is None:
            return False, "先选中一条告警"
        if getattr(event, "eradicated", False):
            return False, "该事件已经清除"
        if int(getattr(event, "investigations", 0)) <= 0:
            return False, "先调查告警，拿到证据再动手"
        if technique.need_contained and not getattr(event, "contained", False):
            return False, "先隔离或关停把攻击控制住，EDR 才有机会杀进程"
        if technique.need_ip and not str(getattr(event, "source_ip", "")).strip():
            return False, "这条事件没有可封禁的来源 IP"
        if technique.need_account and not str(getattr(event, "account", "")).strip():
            return False, "这条事件没有关联账号，无法吊销会话"
        player = game.player
        if player.action_points < technique.ap:
            return False, f"AP 不足（需要 {technique.ap} 点）"
        if player.funds < technique.money:
            return False, f"资金不足（需要 ¥{technique.money}）"
        return True, ""

    # ------------------------------------------------------------------
    # 执行：先做“选得对不对”的判断，再落到事件状态上
    # ------------------------------------------------------------------
    def execute(self, game: "Game", event: Any, technique: Technique) -> tuple[bool, str]:
        handler = getattr(self, f"_do_{technique.id}", None)
        if handler is None:
            return False, f"未实现的安全控制：{technique.id}"
        return handler(game, event)

    # -- 情报层 ---------------------------------------------------------
    def _do_siem_hunt(self, game: "Game", event: Any) -> tuple[bool, str]:
        campaign = str(getattr(event, "campaign_id", "") or "")
        peers = [
            item
            for item in game.events.events
            if item is not event
            and campaign
            and str(getattr(item, "campaign_id", "")) == campaign
            and not getattr(item, "eradicated", False)
        ]
        if not peers:
            clue = event.reveal_next_clue()
            if not clue:
                return False, "检索跑完了：这条事件在当前阶段没有更多可观察痕迹"
            return True, f"检索命中本事件的新痕迹：{clue}"
        found: list[str] = []
        for peer in peers:
            if int(getattr(peer, "investigations", 0)) <= 0:
                peer.investigations = 1
            clue = peer.reveal_next_clue()
            for alert in game.events.alerts:
                if alert.event_id == peer.event_id and not alert.investigated:
                    alert.mark_investigated("情报")
            if clue:
                found.append(f"「{peer.name}」{clue}")
        if not found:
            return False, "检索到同源事件，但它们当前阶段没有新的可观察痕迹"
        return True, "检索命中同源痕迹：" + "；".join(found[:3])

    def _do_sandbox(self, game: "Game", event: Any) -> tuple[bool, str]:
        event_type = str(getattr(event, "event_type", ""))
        if event_type not in SANDBOX_TYPES:
            return False, f"沙箱只分析邮件附件与 Web 落地样本，「{event_type}」这类事件要在主机上处置"
        clue = event.reveal_next_clue()
        if not clue:
            return False, "样本已经分析过了，没有更多可观察行为"
        return True, f"沙箱输出：{clue}"

    # -- 主机层 ---------------------------------------------------------
    def _do_edr_kill(self, game: "Game", event: Any) -> tuple[bool, str]:
        device_id = str(getattr(event, "active_device_id", ""))
        if device_id in NO_EDR_DEVICES:
            return False, f"{device_id} 是网络设备，没有 EDR 代理；这类入口请用 WAF 或 IOC 封禁"
        game.eradicate_event(event, "EDR 终止恶意进程", device_id=device_id)
        return True, f"已在 {device_id} 上终止恶意进程并清除持久化，根因已移除"

    # -- 网络层 ---------------------------------------------------------
    def _do_waf_rule(self, game: "Game", event: Any) -> tuple[bool, str]:
        event_type = str(getattr(event, "event_type", ""))
        if event_type not in WEB_TYPES:
            return False, f"WAF 只能挡已知的 Web 请求模式，「{event_type}」不经过 HTTP 面"
        device_id = str(getattr(event, "active_device_id", ""))
        game.contain_event(event, "WAF 虚拟补丁", device_id=device_id)
        # 虚拟补丁买时间：把下一次推进推迟一个回合
        event.last_advance_turn = int(getattr(game, "turn", event.last_advance_turn))
        return True, "WAF 规则已生效：攻击被挡在入口，下一次推进被推迟一个回合"

    def _do_block_ioc(self, game: "Game", event: Any) -> tuple[bool, str]:
        source_ip = str(getattr(event, "source_ip", "")).strip()
        if not source_ip:
            return False, "没有已确认的 IOC 可下发"
        device_id = str(getattr(event, "active_device_id", ""))
        game.contain_event(event, "IOC 封禁", device_id=device_id)
        event.source_blocked = True
        return True, f"IOC {source_ip} 已下发到防火墙与 DNS 黑洞，来源被切断"

    # -- 身份层 ---------------------------------------------------------
    def _do_mfa_lock(self, game: "Game", event: Any) -> tuple[bool, str]:
        account = str(getattr(event, "account", "")).strip()
        if not account:
            return False, "这条事件没有关联账号"
        device_id = str(getattr(event, "active_device_id", ""))
        game.contain_event(event, "MFA / 会话吊销", device_id=device_id)
        event.credentials_reset = True
        return True, f"{account} 的会话已全部失效，账号需要重新做多因素认证"


def technique_view(game: "Game", event: Any) -> list[dict[str, Any]]:
    """给界面用的列表：每条控制的说明、代价、当前能不能点、不能点的原因。"""
    playbook: Playbook = game.playbook
    rows: list[dict[str, Any]] = []
    for technique in playbook.all():
        enabled, reason = playbook.check(game, event, technique)
        rows.append(
            {
                "id": technique.id,
                "name": technique.name,
                "layer": technique.layer,
                "ap": technique.ap,
                "money": technique.money,
                "summary": technique.summary,
                "requirement": technique.requirement,
                "enabled": enabled,
                "reason": reason,
            }
        )
    return rows
