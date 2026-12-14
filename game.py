# -*- coding: utf-8 -*-
"""游戏主控制器：状态机、回合流程、指标结算与界面调度。

界面绘制委托给 ui/ 下的各个面板，游戏规则委托给 systems/ 下的管理器，
本模块只负责“把它们连起来”，避免逻辑与绘制混在一起。
"""

from __future__ import annotations

import math
import random
from collections import deque
from enum import Enum
from typing import Any

import pygame

import settings
from models.device import Device, validate_device_configs
from models.player_state import ALL_LABELS, METRIC_LABELS, MetricKey, PlayerState
from systems.action_manager import ActionResult, ActionManager, ActionOption, Target
from systems.audio_manager import get_audio
from systems.console import Console
from systems.difficulty import DifficultySet
from systems.event_manager import EventManager
from systems.log_system import LogSystem
from systems.playbook import Playbook, technique_view
from systems.risk_engine import RiskEngine
from systems.save_manager import SaveManager
from systems.score_system import ScoreReport, ScoreSystem
from systems.service_manager import ServiceManager
from systems.telemetry import Telemetry
from systems.upgrade_system import Upgrade, UpgradeTree
from ui import draw_utils
from ui.action_panel import ActionPanel
from ui.alert_panel import AlertPanel
from ui.briefing_screen import BriefingScreen
from ui.button import Button
from ui.console_screen import ConsoleScreen
from ui.dashboard import Dashboard
from ui.decision_screen import DecisionScreen
from ui.device_panel import DevicePanel
from ui.effects import EffectsManager
from ui.history_screen import HistoryScreen
from ui.log_panel import LogPanel
from ui.menu_screen import HelpOverlay, MenuScreen
from ui.network_view import NetworkView
from ui.playbook_screen import PlaybookScreen
from ui.range_screen import RangeScreen
from ui.result_screen import ResultScreen
from ui.tutorial_screen import TutorialGuide, TutorialScreen
from ui.upgrade_screen import UpgradeScreen


class GameState(str, Enum):
    MENU = "menu"
    PLAYING = "playing"
    PAUSED = "paused"
    RESULT = "result"


# C1：每种操作一个音色——同一个“做对了”，听起来必须不一样
ACTION_SOUNDS: dict[str, str] = {
    "investigate": "investigate",
    "isolate": "isolate",
    "unisolate": "restore",
    "shutdown": "powerdown",
    "startup": "powerup",
    "eradicate": "clean",
    "delete_mail": "mail",
    "reset_password": "reset",
    "patch": "patch",
    "block_source": "block",
    "restore_backup": "restore",
    "protect_backup": "backup",
}


class Game:
    def __init__(
        self,
        screen: pygame.Surface,
        seed: int | None = None,
        save_path: object | None = None,
        history_path: object | None = None,
    ) -> None:
        self.screen = screen
        self.seed = int(seed) if seed is not None else random.randint(1000, 9999)
        self.clock = pygame.time.Clock()
        self.running = True
        self.state = GameState.MENU

        # ------------------------------------------------------------------
        # 数据加载：放在构造阶段，数据损坏时能立刻给出明确错误
        # ------------------------------------------------------------------
        device_payload = settings.load_json(settings.DEVICES_FILE)
        if not isinstance(device_payload, dict):
            raise settings.DataError("devices.json 的根节点必须是 JSON 对象")
        self._device_configs = validate_device_configs(device_payload.get("devices"))
        self._event_payload = EventManager.load_payload(settings.EVENTS_FILE)
        service_payload = settings.load_json(settings.SERVICES_FILE)
        if not isinstance(service_payload, dict):
            raise settings.DataError("services.json 的根节点必须是 JSON 对象")
        self.services = ServiceManager(service_payload)
        upgrade_payload = settings.load_json(settings.UPGRADES_FILE)
        if not isinstance(upgrade_payload, dict):
            raise settings.DataError("upgrades.json 的根节点必须是 JSON 对象")
        self.upgrade_tree = UpgradeTree(upgrade_payload)
        # 兼容旧接口：加固项目列表（顺序为 检测线 → 响应线 → 韧性线，每线按层排）
        self.upgrade_catalog: list[Upgrade] = list(self.upgrade_tree.upgrades)
        decision_payload = settings.load_json(settings.DECISIONS_FILE)
        decisions = decision_payload.get("decisions", []) if isinstance(decision_payload, dict) else []
        if not isinstance(decisions, list):
            raise settings.DataError("decisions.json 中的 decisions 必须是列表")
        self.decisions: list[dict[str, Any]] = [
            item for item in decisions if isinstance(item, dict) and item.get("id")
        ]
        difficulty_payload = settings.load_json(settings.DIFFICULTY_FILE)
        if not isinstance(difficulty_payload, dict):
            raise settings.DataError("difficulty.json 的根节点必须是 JSON 对象")
        self.difficulty_set = DifficultySet(difficulty_payload)
        self.difficulty_id = self.difficulty_set.default_id

        # ------------------------------------------------------------------
        # 界面组件
        # ------------------------------------------------------------------
        self.dashboard = Dashboard()
        self.network_view = NetworkView(settings.LAYOUT["network"])
        self.device_panel = DevicePanel(settings.LAYOUT["device"])
        self.alert_panel = AlertPanel(settings.LAYOUT["alerts"])
        self.log_panel = LogPanel(settings.LAYOUT["log"])
        self.action_panel = ActionPanel(settings.LAYOUT["actions"])
        self.menu = MenuScreen()
        self.help = HelpOverlay()
        self.result_screen = ResultScreen()
        self.shop = UpgradeScreen()
        self.history_screen = HistoryScreen()
        self.playbook_screen = PlaybookScreen()
        self.console_screen = ConsoleScreen()
        self.range_screen = RangeScreen()
        self.decision_screen = DecisionScreen()
        self.tutorial_screen = TutorialScreen()
        self.tutorial_guide = TutorialGuide()
        self.briefing = BriefingScreen()
        self.effects = EffectsManager()
        self.audio = get_audio()

        self.bottom_buttons = {
            "advance": Button(
                (406, 618, 186, 40),
                "推进回合 →",
                style="primary",
                font_size=14,
                tag="advance",
            ),
            "pause": Button(
                (406, 666, 186, 30),
                "暂停（Esc）",
                style="ghost",
                font_size=12,
                tag="pause",
            ),
        }
        # 真实攻防入口：不是只有快捷键，主界面也放一个能点的按钮
        self.console_button = Button(
            (812, 305, 150, 27),
            "实战终端（~）",
            style="default",
            font_size=12,
            tag="console",
        )
        self.pause_buttons = {
            "resume": Button((420, 270, 440, 40), "继续值班", style="primary"),
            "save": Button((420, 318, 440, 40), "保存进度（F5）"),
            "load": Button((420, 366, 440, 40), "读取进度（F9）"),
            "shop": Button((420, 414, 440, 40), "安全加固（U）"),
            "restart": Button((420, 462, 440, 40), "重新开始本局"),
            "menu": Button((420, 510, 440, 40), "返回主菜单", style="ghost"),
        }

        # ------------------------------------------------------------------
        # 游戏数据（new_game 时重置）
        # ------------------------------------------------------------------
        self.rng = random.Random(self.seed)
        self.player = PlayerState()
        self.devices: dict[str, Device] = {
            config["id"]: Device.from_config(config) for config in self._device_configs
        }
        self.logs = LogSystem()
        self.events = EventManager(self._event_payload, self.rng, self.logs)
        self.telemetry = Telemetry(self)
        self.console = Console(self)
        self.risk = RiskEngine()
        self.actions = ActionManager()
        self.playbook = Playbook()
        self.score_system = ScoreSystem()
        self.save_manager = SaveManager(save_path=save_path, history_path=history_path)

        self.turn = 0
        self.selected_device_id: str | None = None
        self.selected_alert: Any = None
        self.messages: deque[dict[str, Any]] = deque(maxlen=120)
        self.data_leak = False
        self.ransomware_failed = False
        self.security_breach = False
        self.low_availability_turns = 0
        self.combo = 0
        self.best_combo = 0
        self.seen_decisions: set[str] = set()
        self.tutorial_mode = False
        self.report: ScoreReport | None = None
        self.hints_used = 0
        self.timeline: list[dict[str, Any]] = []
        self.pending_delayed: list[dict[str, Any]] = []
        self.decision_history: list[dict[str, Any]] = []

        # 体验包 B：回合结算摘要 + 夜色/失败预兆的全屏层缓存
        self.turn_recap: dict[str, Any] | None = None
        self.recap_until = 0
        self._overlay_cache: dict[tuple[int, int, int, int], pygame.Surface] = {}

        self.background = self._build_background()
        self.logs.add(0, settings.clock_text(0), "系统", "监控中心启动，等待值班员开始游戏。")

    # ==================================================================
    # 初始化与背景
    # ==================================================================
    def _build_background(self) -> pygame.Surface:
        surface = pygame.Surface(settings.SCREEN_SIZE)
        surface.fill(settings.BG)
        for x in range(0, settings.SCREEN_WIDTH, 40):
            pygame.draw.line(surface, settings.BG_GRID, (x, 0), (x, settings.SCREEN_HEIGHT))
        for y in range(0, settings.SCREEN_HEIGHT, 40):
            pygame.draw.line(surface, settings.BG_GRID, (0, y), (settings.SCREEN_WIDTH, y))
        glow = pygame.Surface(settings.SCREEN_SIZE, pygame.SRCALPHA)
        pygame.draw.circle(glow, (0, 60, 80, 26), (640, 90), 420)
        surface.blit(glow, (0, 0))
        # B4 用的红色暗角：只在连续低可用性时叠加，按 alpha 呼吸
        vignette = pygame.Surface(settings.SCREEN_SIZE, pygame.SRCALPHA)
        for inset in range(56):
            alpha = int(76 * (1 - inset / 56) ** 2)
            if alpha <= 0:
                continue
            pygame.draw.rect(
                vignette,
                (236, 88, 84, alpha),
                (inset, inset, settings.SCREEN_WIDTH - inset * 2, settings.SCREEN_HEIGHT - inset * 2),
                1,
            )
        self._vignette = vignette
        return surface

    def new_game(self, tutorial: bool = False, briefing: bool = False, difficulty: str | None = None) -> None:
        if difficulty:
            self.difficulty_id = self.difficulty_set.get(difficulty).mode_id
        self.rng = random.Random(self.seed)
        self.player = PlayerState()
        self.devices = {config["id"]: Device.from_config(config) for config in self._device_configs}
        self.services.views(self.devices)  # 提前校验服务引用的设备是否存在
        self.logs = LogSystem()
        self.tutorial_mode = tutorial
        self.events = EventManager(self._event_payload, self.rng, self.logs, tutorial=tutorial)
        self.telemetry = Telemetry(self)
        self.console = Console(self)
        self.console_screen.reset()
        self.turn = 0
        self.selected_device_id = None
        self.selected_alert = None
        self.messages.clear()
        self.data_leak = False
        self.ransomware_failed = False
        self.security_breach = False
        self.low_availability_turns = 0
        self.combo = 0
        self.best_combo = 0
        self.seen_decisions = set()
        self.report = None
        self.hints_used = 0
        self.timeline = []
        self.pending_delayed = []
        self.decision_history = []
        self.turn_recap = None
        self.recap_until = 0
        self.effects = EffectsManager()
        self.state = GameState.PLAYING
        self.shop.close()
        self.history_screen.close()
        self.playbook_screen.close()
        self.console_screen.close()
        self.decision_screen.close()
        self.tutorial_screen.close()
        self.result_screen.timeline_visible = False
        self.tutorial_guide.reset()
        self.briefing.close()
        self.help.hide()
        try:
            pygame.key.stop_text_input()
        except pygame.error:
            pass

        self.log_panel.scroll = 0
        self.log_panel.keyword = ""
        self.log_panel.category = "全部"
        self.log_panel.input_active = False
        self.log_panel._cache_key = None
        self.alert_panel.scroll = 0
        self.action_panel._signature = None

        self.logs.add(
            0,
            settings.clock_text(0),
            "系统",
            f"值班开始：{settings.COMPANY_NAME}，随机种子 {self.seed}，难度 {self.difficulty_mode.name}。",
        )
        self.audio.play_ambient()
        self.recompute_availability("开局网络状态")
        self.start_turn()
        self.push_message("提示：先看告警和日志，再决定隔离或删除邮件。", settings.ACCENT)
        self.push_message(
            "真实攻防：按 ~ 或点击「实战终端」——先取证，再选控制点。",
            settings.ACCENT,
        )
        self.push_message("主管·陈可：今晚客户在催交付，任何停服都要先报备。", settings.TEXT_DIM)
        self.push_message("安全平台：告警等级在调查前显示为“待评估”，先调查再处置更稳。", settings.TEXT_DIM)
        self.push_message("公关·林岚：如果媒体来问，先别擅自回应，把情况同步给我。", settings.PURPLE)
        self.push_message("IT 运维·阿哲：备份服务器在 BAK-01，别等数据库被加密才想起它。", settings.ORANGE)
        if briefing:
            self.briefing.open()

    # ==================================================================
    # 回合流程
    # ==================================================================
    def start_turn(self) -> None:
        self.turn += 1
        # 生活线：先结算夜班消耗（第 1 回合不消耗），再按体力档位恢复行动点
        self.player.turn = self.turn
        if self.turn >= settings.LIFE_DECAY_START_TURN:
            self._apply_life_decay()
        self.player.refresh_turn(self.turn)
        self.logs.add(
            self.turn,
            settings.clock_text(self.turn),
            "系统",
            f"第 {self.turn} 回合开始，行动点重置为 {self.player.action_points}。",
        )
        self.push_message(
            f"第 {self.turn} 回合开始（{settings.clock_text(self.turn)}），行动点已重置。",
            settings.ACCENT,
        )
        self._announce_ap_penalty()
        service_income = self.services.income(
            self.devices, int(self.modifiers.get("income_floor", 0))
        )
        income_bonus = int(self.modifiers.get("income_bonus", 0))
        self.adjust_metric(
            MetricKey.FUNDS,
            service_income + income_bonus,
            f"服务收入（SLA 结算，满额 ¥{settings.TURN_INCOME}）"
            + (f" + 多线路加固 ¥{income_bonus}" if income_bonus else ""),
            push=False,
        )
        if service_income < settings.TURN_INCOME:
            lost = settings.TURN_INCOME - service_income
            self.logs.add(
                self.turn,
                settings.clock_text(self.turn),
                "系统",
                f"SLA 结算：部分服务降级/中断，本回合收入减少 ¥{lost}。",
            )
            self.push_message(
                f"SLA 结算：服务未满负荷，收入 -¥{lost}。业务状态见左下角值班简报。",
                settings.ORANGE,
            )
        self.adjust_metric(MetricKey.FUNDS, -settings.TURN_UPKEEP, "值班运维成本", push=False)
        self.audio.play("turn")
        # B2：22/01/04/07 点各给一次整点节拍
        beat = self.NIGHT_BEATS.get(self.turn)
        if beat:
            self.effects.add_banner(beat[0], beat[1], settings.PURPLE)
            self.effects.flash((2, 6, 12), 40)
            # 横幅会被后续事件覆盖，日志里再留一条，复盘时也能看到
            self.logs.add(self.turn, settings.clock_text(self.turn), "系统", f"{beat[0]}　{beat[1]}")
        if self.player.funds <= settings.FUNDS_WARN:
            self.push_message("资金偏低：后续操作的可用选项会受限，请谨慎花费。", settings.ORANGE)
        self.events.start_turn(self)
        self.process_delayed_effects()
        self._maybe_trigger_decision()
        self.action_panel._signature = None
        self.log_panel._cache_key = None

    def _maybe_trigger_decision(self) -> None:
        if self.tutorial_mode:
            return
        if self.state != GameState.PLAYING:
            return
        for decision in self.decisions:
            decision_id = str(decision.get("id", ""))
            if not decision_id or decision_id in self.seen_decisions:
                continue
            try:
                turn = int(decision.get("turn", -1))
            except (TypeError, ValueError):
                continue
            if turn != self.turn:
                continue
            self.seen_decisions.add(decision_id)
            self.decision_screen.open(decision)
            self.audio.play("alert")
            kind = str(decision.get("kind", "") or "")
            prefix = "生活场景" if kind == "life" else "紧急决策"
            self.push_message(f"{prefix}：{decision.get('title', '')}", settings.ORANGE)
            return

    def end_turn(self) -> None:
        if self.state != GameState.PLAYING:
            return
        recap_before = self._recap_snapshot()
        self.events.advance_events(self)
        if self.state != GameState.PLAYING:
            return
        # 攻击战役在事件推进之后结算：同一攻击者会因为你放着不管而加快节奏
        self.events.advance_campaigns(self)
        if self.state != GameState.PLAYING:
            return
        for device in self.devices.values():
            device.tick_maintenance()
        self.recompute_availability("回合结算：设备状态更新")

        outages = self.services.critical_outages(self.devices)
        if outages:
            names = "、".join(view.config.short_name for view in outages[:3])
            penalty = min(3, len(outages))
            mitigation = int(self.modifiers.get("sla_reputation_mitigation", 0))
            effective = max(0, penalty - mitigation)
            if effective:
                self.adjust_metric(
                    MetricKey.REPUTATION,
                    -effective,
                    f"SLA 违约：{names}",
                    push=False,
                )
            self.player.stats["sla_breaches"] = int(self.player.stats.get("sla_breaches", 0)) + 1
            detail = f"声誉 -{effective}" if effective else "多线路缓冲生效，声誉未受影响"
            self.logs.add(
                self.turn,
                settings.clock_text(self.turn),
                "系统",
                f"SLA 违约：{names} 中断，{detail}。",
            )
            self.push_message(
                f"SLA 违约：{names} 仍处于中断状态，{detail}。",
                settings.RED if effective else settings.ORANGE,
            )

        if self.player.availability <= settings.AVAILABILITY_FAIL:
            self.low_availability_turns += 1
            self.push_message(
                f"警告：服务可用性 {self.player.availability}% 低于 {settings.AVAILABILITY_FAIL}%"
                f"（连续 {self.low_availability_turns} 回合）。",
                settings.ORANGE,
            )
        else:
            self.low_availability_turns = 0

        # B1：这一回合发生了什么，留给界面播 1.7 秒
        self._set_turn_recap(recap_before)

        if self.player.security_failed():
            self.finish("security")
            return
        if self.player.integrity_failed():
            self.finish("integrity")
            return
        if self.low_availability_turns >= settings.AVAILABILITY_FAIL_TURNS:
            self.finish("availability")
            return
        if self.turn >= settings.TOTAL_TURNS:
            self.finish("time")
            return
        self.start_turn()

    # ==================================================================
    # 体验包 B：回合结算摘要 / 夜色 / 失败预兆
    # ==================================================================
    RECAP_MS = 1700

    NIGHT_TINTS = (
        (1, (30, 78, 146, 10)),
        (3, (24, 58, 122, 12)),
        (5, (16, 34, 86, 15)),
        (7, (22, 44, 94, 12)),
        (9, (98, 76, 46, 8)),
    )

    NIGHT_BEATS = {
        1: ("22:00 · 交接完毕", "值班开始，10 小时后早会。"),
        4: ("01:00 · 深夜", "值班第 4 小时，还有 6 回合到早会。"),
        7: ("04:00 · 最难熬的一段", "值班第 7 小时，还有 3 回合到早会。"),
        10: ("07:00 · 天快亮了", "最后一次结算，再撑 1 小时。"),
    }

    def _recap_snapshot(self) -> dict[str, Any]:
        """回合推进前的快照：只存摘要需要的字段，不参与任何判定。"""
        player = self.player
        return {
            "turn": self.turn,
            "security": player.security,
            "availability": player.availability,
            "integrity": player.integrity,
            "reputation": player.reputation,
            "funds": player.funds,
            "energy": player.energy,
            "mood": player.mood,
            "family": player.family,
            "alerts": len(self.events.alerts),
            "stages": {event.event_id: event.stage_index for event in self.events.events},
        }

    def _build_turn_recap(self, before: dict[str, Any]) -> dict[str, Any]:
        """把“本回合的因果”压成 3~5 条短句，外加一条下回合预警。"""
        items: list[tuple[str, tuple[int, int, int]]] = []

        def add(text: str, color: tuple[int, int, int]) -> None:
            if text and len(items) < 5:
                items.append((text, color))

        labels = (
            ("security", "系统安全度"),
            ("availability", "服务可用性"),
            ("integrity", "数据完整度"),
            ("reputation", "公司声誉"),
        )
        for key, label in labels:
            delta = int(getattr(self.player, key)) - int(before[key])
            if delta:
                add(f"{label} {delta:+d}", settings.GREEN if delta > 0 else settings.RED)
        funds = self.player.funds - int(before["funds"])
        if funds:
            add(f"资金 {funds:+d}", settings.GREEN if funds > 0 else settings.RED)

        for key in settings.LIFE_KEYS:
            delta = int(getattr(self.player, key)) - int(before.get(key, getattr(self.player, key)))
            if delta:
                add(
                    f"{settings.LIFE_LABELS[key]} {settings.format_signed(delta)}",
                    settings.GREEN if delta > 0 else settings.ORANGE,
                )

        new_alerts = len(self.events.alerts) - int(before["alerts"])
        if new_alerts > 0:
            add(f"新增告警 {new_alerts} 条", settings.ORANGE)

        for event in self.events.events:
            previous = before["stages"].get(event.event_id)
            if previous is None or not event.is_active:
                continue
            if event.stage_index > previous:
                add(f"「{event.name}」推进到“{event.stage_name}”", settings.ORANGE)
                break

        next_lines: list[str] = []
        left = settings.AVAILABILITY_FAIL_TURNS - self.low_availability_turns
        if self.low_availability_turns > 0 and self.state == GameState.PLAYING:
            next_lines.append(
                f"可用性已连续 {self.low_availability_turns} 回合不足 "
                f"{settings.AVAILABILITY_FAIL}%，再 {left} 回合触发「过度防御」"
            )
        for event in self.events.active_events():
            if not event.next_device_id:
                continue
            target = self.devices.get(event.next_device_id)
            next_lines.append(
                f"「{event.name}」可能向 "
                f"{target.short_name if target else event.next_device_id} 横向移动"
            )
            break
        if self.threat_level >= 4:
            next_lines.append(f"威胁等级 {self.threat_level}/5，攻击已进入扩散期")

        return {
            "turn": before["turn"],
            "clock": settings.clock_text(before["turn"]),
            "items": items,
            "next": next_lines[:2],
        }

    def _set_turn_recap(self, before: dict[str, Any]) -> None:
        self.turn_recap = self._build_turn_recap(before)
        self.recap_until = pygame.time.get_ticks() + self.RECAP_MS

    def recap_visible(self) -> bool:
        return self.turn_recap is not None and pygame.time.get_ticks() < self.recap_until

    def _overlay(self, color: tuple[int, int, int, int]) -> pygame.Surface:
        """按颜色缓存整屏半透明层，避免每帧都新建 Surface。"""
        layer = self._overlay_cache.get(color)
        if layer is None:
            layer = pygame.Surface(settings.SCREEN_SIZE, pygame.SRCALPHA)
            layer.fill(color)
            self._overlay_cache[color] = layer
        return layer

    def _night_color(self) -> tuple[int, int, int, int]:
        color = self.NIGHT_TINTS[0][1]
        for turn, value in self.NIGHT_TINTS:
            if self.turn >= turn:
                color = value
        return color

    def _draw_night_tint(self) -> None:
        """B2：夜色随时钟走，22 点偏冷、03 点最沉、06 点回温。"""
        if self.state not in (GameState.PLAYING, GameState.PAUSED):
            return
        self.screen.blit(self._overlay(self._night_color()), (0, 0))

    def _draw_collapse_warning(self) -> None:
        """B4：连续两回合可用性不足，画面发灰、边缘红光加重。"""
        if self.state != GameState.PLAYING or self.low_availability_turns < 2:
            return
        pulse = (math.sin(pygame.time.get_ticks() / 620.0) + 1.0) / 2.0
        self.screen.blit(self._overlay((24, 28, 38, int(12 + 12 * pulse))), (0, 0))
        self._vignette.set_alpha(int(90 + 90 * pulse))
        self.screen.blit(self._vignette, (0, 0))

    def finish_tutorial(self, start: bool) -> None:
        self.tutorial_guide.reset()
        self.tutorial_mode = False
        self.tutorial_screen.close()
        self.briefing.close()
        if start:
            self.new_game()
        else:
            self.audio.stop_ambient()
            self.state = GameState.MENU

    def finish(self, reason: str) -> None:
        # 值班结束时，尚未到期的延迟后果也一并结算，保证结算界面能解释完整因果
        self.process_delayed_effects(force=True)
        self.state = GameState.RESULT
        self.briefing.close()
        # 结算时如果还有决策浮层挂着（例如回合开始就判负），必须先关掉，否则它会盖住结算页
        self.decision_screen.close()
        self.audio.stop_ambient()
        summary = self.build_summary(reason)
        self.report = self.score_system.evaluate(summary)
        if not self.tutorial_mode:
            self.save_manager.append_history(self.report, summary, self.seed)
            self._report_steam_achievements(summary)
        self.audio.play("success" if self.report.ending_key == "perfect" else "fail")
        self.effects.flash(settings.GREEN if self.report.ending_key == "perfect" else settings.RED, 55)
        self.logs.add(
            self.turn,
            settings.clock_text(self.turn),
            "系统",
            f"值班结束，结局：{self.report.ending_title}，得分 {self.report.score}（{self.report.grade}）。",
        )
        self.selected_alert = None
        self.action_panel._signature = None
        self.log_panel._cache_key = None

    def _report_steam_achievements(self, summary: dict[str, Any]) -> None:
        """把结算结果上报给 Steam（未装 Steam / 未登录时静默跳过）。

        只有真的在 Steam 环境里跑时才 import，避免打包体积和启动依赖。
        """
        try:
            import steam_bridge
        except Exception:
            return
        try:
            if not steam_bridge.is_ready():
                return
            steam_bridge.unlock_from_report(self.report, summary)
        except Exception:
            pass

    def build_summary(self, reason: str) -> dict[str, Any]:
        events = self.events.events
        resolved = [event for event in events if event.eradicated]
        controlled_only = [event for event in events if event.contained and not event.eradicated]
        missed = [event for event in events if not event.contained and not event.eradicated]
        identified = [event for event in events if event.investigations > 0]
        response_turns = list(self.player.stats.get("response_turns", []))
        average = sum(response_turns) / len(response_turns) if response_turns else 0.0
        campaigns = self.events.campaign_status()
        return {
            "reason": reason,
            "turn": self.turn,
            "total_turns": self.player.total_turns,
            "security": self.player.security,
            "funds": self.player.funds,
            "reputation": self.player.reputation,
            "availability": self.player.availability,
            "integrity": self.player.integrity,
            # 生活线：体力 / 心情 / 家庭与生活分
            "energy": self.player.energy,
            "mood": self.player.mood,
            "family": self.player.family,
            "life_score": self.player.life_score,
            "total_events": len(events),
            "resolved": len(resolved),
            "controlled_only": len(controlled_only),
            "controlled_only_names": [event.name for event in controlled_only],
            "missed": len(missed),
            "missed_names": [event.name for event in missed],
            "identified": len(identified),
            "response_turns": response_turns,
            "average_response": average,
            "false_positives_seen": int(self.player.stats.get("false_positives_seen", 0)),
            "false_positives_checked": int(self.player.stats.get("false_positives_checked", 0)),
            "false_isolations": int(self.player.stats.get("false_isolations", 0)),
            "data_leak": self.data_leak,
            "ransomware_failed": self.ransomware_failed,
            "security_breach": self.security_breach,
            "best_combo": self.best_combo,
            "service_availability": self.services.availability(self.devices),
            "service_income": self.services.income(
                self.devices, int(self.modifiers.get("income_floor", 0))
            ),
            "sla_breaches": int(self.player.stats.get("sla_breaches", 0)),
            "campaigns": campaigns,
            "campaigns_cleared": len(
                [
                    item
                    for item in campaigns
                    if item.get("spawned") and item.get("resolved") == item.get("spawned")
                ]
            ),
            "difficulty_id": self.difficulty_id,
            "difficulty_name": self.difficulty_mode.name,
            "timeline": [dict(item) for item in self.timeline],
            "decision_history": [dict(item) for item in self.decision_history],
            "invalid_actions": int(self.player.stats.get("invalid_actions", 0)),
            "false_isolation_loss": int(self.player.stats.get("false_isolation_loss", 0)),
            "doctrine": self.doctrine(),
            "dangerous_event": self.dangerous_event(),
        }

    def doctrine(self) -> str:
        counts = {"detect": 0, "respond": 0, "resilience": 0}
        for upgrade in self.upgrade_tree.upgrades:
            if upgrade.upgrade_id in self.player.upgrades:
                counts[upgrade.track] = counts.get(upgrade.track, 0) + 1
        ranked = sorted(counts.items(), key=lambda item: item[1], reverse=True)
        top = ranked[0] if ranked else ("", 0)
        second = ranked[1] if len(ranked) > 1 else ("", 0)
        if top[1] < 2 or (second and second[1] == top[1]):
            return "混合型"
        return {"detect": "情报主导型", "respond": "响应主导型", "resilience": "韧性主导型"}.get(
            top[0], "混合型"
        )

    def dangerous_event(self) -> dict[str, Any] | None:
        resolved = [event for event in self.events.events if event.eradicated]
        if not resolved:
            return None
        event = max(resolved, key=lambda item: (item.severity, item.stage_index))
        return {
            "name": event.name,
            "severity": event.severity,
            "stage": event.stage_index + 1,
        }

    def consume_action_hint(self, option: ActionOption, target: Target) -> str:
        """新手模式的一次关键操作提示；只提示，不阻止操作。"""
        mode = self.difficulty_mode
        if mode.hints <= 0 or self.hints_used >= mode.hints:
            return ""
        alert = target.alert
        device = target.device
        event = self.event_for_alert(alert) if alert is not None else None
        reason = ""
        action_id = option.action_id
        if action_id == "delete_mail" and event is not None and event.stage_index > 1:
            reason = "邮件删除已经太晚，凭据可能已经泄露；考虑重置凭据或清除设备。"
        elif action_id == "unisolate" and device is not None and self.controlled_events_for_device(device.device_id):
            reason = "解除隔离会让被压制的攻击重新活跃；先清除根因，再恢复业务。"
        elif action_id == "shutdown" and device is not None and device.importance >= 4:
            reason = "关闭关键设备会中断业务并扣声誉；确认这是必要控制，而不是过度防御。"
        elif action_id == "isolate" and device is not None and device.importance >= 4 and not self.events_for_device(device.device_id):
            reason = "该设备承载关键业务且没有活动事件，隔离可能造成误封和业务中断。"
        if not reason:
            return ""
        self.hints_used += 1
        self.logs.add(
            self.turn,
            settings.clock_text(self.turn),
            "系统",
            f"新手提示：{reason}",
            source=device.name if device else "",
        )
        self.record_timeline("hint", f"新手提示：{reason}")
        return reason

    # ==================================================================
    # 指标与资源
    # ==================================================================
    @property
    def difficulty_mode(self) -> Any:
        """当前难度配置（缺失时回退到默认标准模式）。"""
        return self.difficulty_set.get(self.difficulty_id)

    def record_timeline(self, kind: str, text: str, **extra: Any) -> dict[str, Any]:
        """记录真实发生的因果事件，供结算时间线使用。"""
        entry: dict[str, Any] = {
            "turn": int(self.turn),
            "clock": settings.clock_text(self.turn),
            "kind": str(kind),
            "text": str(text),
        }
        entry.update(extra)
        self.timeline.append(entry)
        if len(self.timeline) > 240:
            self.timeline = self.timeline[-240:]
        return entry

    @property
    def threat_level(self) -> int:
        """威胁等级随未处置事件数量上升，最多 5 级。"""
        active = len([event for event in self.events.events if event.is_active])
        return max(1, min(5, 1 + active))

    @property
    def threat_multiplier(self) -> float:
        return 1.0 + 0.08 * (self.threat_level - 1)

    @property
    def modifiers(self) -> dict[str, float]:
        """已启用加固的合并效果表，供各系统按需读取。"""
        return self.upgrade_tree.modifiers(self.player.upgrades)

    @property
    def confidence_bonus(self) -> float:
        bonus = float(self.modifiers.get("confidence_bonus", 0.0))
        # 心情 < 40：判断力下降，在原加成上再 -0.10（置信度降低 → 风险区间变宽）
        if self.player.mood < settings.LIFE_MOOD_FOCUS:
            bonus += settings.LIFE_MOOD_CONFIDENCE_PENALTY
        return bonus

    def buy_upgrade(self, upgrade_id: str) -> tuple[bool, str]:
        item = self.upgrade_tree.get(upgrade_id)
        if item is None:
            return False, "没有找到该加固项目"
        allowed, reason = self.upgrade_tree.check(item, self.player.upgrades)
        if not allowed:
            return False, reason
        cost = int(item.cost)
        if self.player.funds < cost:
            return False, f"资金不足（需要 ¥{cost}）"
        self.adjust_metric(
            MetricKey.FUNDS,
            -cost,
            f"购买安全加固「{item.name}」",
            push=False,
        )
        self.player.upgrades.add(upgrade_id)
        self.audio.play("upgrade")
        self.effects.flash(settings.GREEN, 36)
        self.effects.add_floater(f"加固完成：{item.name}", settings.GREEN, (settings.SCREEN_WIDTH // 2, 96))
        self.push_message(
            f"安全加固已启用：{item.name}（{self.upgrade_tree.describe(item)}，-¥{cost}）。",
            settings.GREEN,
        )
        return True, f"已启用「{item.name}」"

    def choose_decision(self, index: int) -> None:
        screen = self.decision_screen
        decision = screen.decision
        if not screen.visible or not isinstance(decision, dict):
            return
        choices = decision.get("choices", [])
        if not isinstance(choices, list) or not (0 <= index < len(choices)):
            return
        choice = choices[index]
        if not isinstance(choice, dict):
            return
        label = str(choice.get("label", "选择"))
        decision_id = str(decision.get("id", ""))
        title = str(decision.get("title", "值班决策"))
        kind = str(decision.get("kind", "") or "")
        scene = "life" if kind == "life" else "decision"
        # 直接成本：玩家在选项上能合理预知的代价，正常记录
        effects = choice.get("effects", {})
        if isinstance(effects, dict):
            self._apply_choice_effects(effects, title, scene)
        # 隐藏影响：立即生效但不写入精确数值日志，避免变成算术题；
        # 只进入结算时间线，由最终复盘解释。
        hidden = choice.get("hidden_effects", {})
        hidden_actual: dict[str, int] = {}
        if isinstance(hidden, dict):
            for key, value in hidden.items():
                if key not in METRIC_LABELS and key not in settings.LIFE_KEYS and key != "action_points":
                    continue
                try:
                    delta = int(value)
                except (TypeError, ValueError):
                    continue
                if key == "action_points":
                    old = int(self.player.action_points)
                    new = max(0, min(99, old + delta))
                    if new != old:
                        self.player.action_points = new
                        hidden_actual[key] = new - old
                    continue
                actual = self.player.adjust(key, delta, f"值班决策「{title}」的隐性影响")
                if actual:
                    hidden_actual[key] = actual
        delayed_items = choice.get("delayed", [])
        if not isinstance(delayed_items, list):
            delayed_items = []
        for item in delayed_items:
            if not isinstance(item, dict):
                continue
            try:
                after = max(1, min(3, int(item.get("after_turns", 1))))
            except (TypeError, ValueError):
                after = 1
            pending = {
                "due_turn": min(self.player.total_turns + 1, self.turn + after),
                "source_id": decision_id,
                "source_title": title,
                "choice_label": label,
                "condition": item.get("condition", {}),
                "effects": item.get("effects", {}),
                "text": str(item.get("text", "")),
                "else_effects": item.get("else_effects", {}),
                "else_text": str(item.get("else_text", "")),
            }
            self.pending_delayed.append(pending)
            self.record_timeline(
                "decision_delayed",
                f"决策「{title}」选择「{label}」，将在第 {pending['due_turn']} 回合产生后续影响",
                decision_id=decision_id,
            )
        self.decision_history.append(
            {
                "id": decision_id,
                "turn": self.turn,
                "title": title,
                "choice": label,
                "choice_index": int(index),
                "known_effects": dict(effects) if isinstance(effects, dict) else {},
                "hidden_effects": hidden_actual,
            }
        )
        self.record_timeline(
            "decision",
            f"第 {self.turn} 回合决策「{title}」：选择「{label}」",
            decision_id=decision_id,
        )
        if hidden_actual:
            hidden_summary = "、".join(
                f"{ALL_LABELS.get(key, key)} {value:+d}" for key, value in hidden_actual.items()
            )
            self.record_timeline(
                "decision_hidden",
                f"「{title}」选择「{label}」的隐性影响：{hidden_summary}",
                decision_id=decision_id,
            )
        result = str(choice.get("result", ""))
        self.push_message(f"决策：{label}。{result}", settings.ACCENT)
        self.effects.add_banner(f"决策：{label}", result[:46], settings.ORANGE)
        self.audio.play("click")
        self.decision_screen.close()

    # ------------------------------------------------------------------
    # 决策效果路由：公司指标 / 生活数值 / 行动点
    # ------------------------------------------------------------------
    def _apply_choice_effects(self, effects: dict[str, Any], title: str, scene: str = "decision") -> None:
        """选项上写出来的直接成本：按 key 路由到不同系统与日志分类。"""
        life_reason = f"生活场景「{title}」" if scene == "life" else f"值班决策「{title}」"
        for key, value in effects.items():
            try:
                delta = int(value)
            except (TypeError, ValueError):
                continue
            if key in settings.LIFE_KEYS:
                self.adjust_life(key, delta, life_reason)
            elif key == "action_points":
                self.adjust_action_points(delta, life_reason)
            elif key in METRIC_LABELS:
                self.adjust_metric(key, delta, f"值班决策「{title}」")

    # ------------------------------------------------------------------
    # 延迟决策后果
    # ------------------------------------------------------------------
    def _condition_met(self, condition: Any) -> bool:
        if not isinstance(condition, dict) or not condition:
            return True
        for key, value in condition.items():
            if key == "active_events_at_least":
                count = len([event for event in self.events.events if event.is_active])
                if count < int(value):
                    return False
            elif key == "threat_at_least":
                if self.threat_level < int(value):
                    return False
            elif key == "service_outage_at_least":
                count = len([view for view in self.services.views(self.devices) if view.status == "中断"])
                if count < int(value):
                    return False
            elif key == "data_leak":
                if bool(self.data_leak) != bool(value):
                    return False
            elif key == "false_isolation_at_least":
                if int(self.player.stats.get("false_isolations", 0)) < int(value):
                    return False
            elif key == "security_below":
                if self.player.security >= int(value):
                    return False
            # 生活条件：严格小于 / 大于等于，和规范里的阈值一一对应
            elif key == "energy_below":
                if self.player.energy >= int(value):
                    return False
            elif key == "energy_at_least":
                if self.player.energy < int(value):
                    return False
            elif key == "mood_below":
                if self.player.mood >= int(value):
                    return False
            elif key == "mood_at_least":
                if self.player.mood < int(value):
                    return False
            elif key == "family_below":
                if self.player.family >= int(value):
                    return False
            elif key == "family_at_least":
                if self.player.family < int(value):
                    return False
            else:
                return False
        return True

    def _apply_effect_map(self, effects: Any, reason: str, *, metric_category: str = "系统") -> None:
        """结算一组效果：公司指标走 adjust_metric，生活键/AP 走各自的通道。"""
        if not isinstance(effects, dict):
            return
        for key, value in effects.items():
            try:
                delta = int(value)
            except (TypeError, ValueError):
                continue
            if not delta:
                continue
            if key in METRIC_LABELS:
                self.adjust_metric(key, delta, reason, category=metric_category)
            elif key in settings.LIFE_KEYS:
                self.adjust_life(key, delta, reason)
            elif key == "action_points":
                self.adjust_action_points(delta, reason)

    def process_delayed_effects(self, force: bool = False) -> None:
        if not self.pending_delayed:
            return
        remaining: list[dict[str, Any]] = []
        for item in self.pending_delayed:
            if not force and int(item.get("due_turn", 0)) > self.turn:
                remaining.append(item)
                continue
            matched = self._condition_met(item.get("condition"))
            effects = item.get("effects") if matched else item.get("else_effects")
            text = str(item.get("text") if matched else item.get("else_text") or "")
            reason = f"延迟决策「{item.get('source_title', '')}」"
            self._apply_effect_map(effects, reason, metric_category="情报")
            if text:
                self.logs.add(
                    self.turn,
                    settings.clock_text(self.turn),
                    "情报",
                    f"延迟后果：{text}",
                )
                self.push_message(f"延迟后果：{text}", settings.ORANGE)
                self.effects.add_banner("延迟后果", text[:46], settings.ORANGE)
            actual = effects if isinstance(effects, dict) else {}
            summary = "、".join(
                f"{METRIC_LABELS.get(key, key)} {int(value):+d}"
                for key, value in actual.items()
                if key in METRIC_LABELS
            )
            life_summary = "、".join(
                f"{ALL_LABELS.get(key, key)} {settings.format_signed(int(value))}"
                for key, value in actual.items()
                if key in settings.LIFE_KEYS or key == "action_points"
            )
            self.record_timeline(
                "delayed",
                f"「{item.get('choice_label', '')}」的延迟后果：{text or '指标变化'}",
                source_id=str(item.get("source_id", "")),
                effects=dict(actual),
            )
            if summary:
                self.logs.add(
                    self.turn,
                    settings.clock_text(self.turn),
                    "系统",
                    f"延迟后果结算：{summary}",
                )
            if life_summary:
                # 生活键的延迟结算归到「生活」分类
                self.logs.add(
                    self.turn,
                    settings.clock_text(self.turn),
                    settings.LIFE_CATEGORY,
                    f"延迟后果结算：{life_summary}",
                )
        self.pending_delayed = remaining

    def save_game(self) -> bool:
        ok, message = self.save_manager.save(self)
        self.audio.play("success" if ok else "fail")
        self.push_message(("存档成功：" if ok else "存档失败：") + message, settings.GREEN if ok else settings.RED)
        if ok:
            self.effects.add_floater("进度已保存", settings.GREEN, (settings.SCREEN_WIDTH // 2, 96))
        return ok

    def load_game(self) -> bool:
        ok, message = self.save_manager.load(self)
        if ok:
            self.audio.play("success")
            self.effects.flash(settings.ACCENT, 36)
            self.effects.add_banner("读取存档", f"第 {self.turn} 回合，继续值班", settings.ACCENT)
        else:
            self.audio.play("fail")
            self.push_message(("读取失败：" if message else "读取失败"), settings.RED)
        return ok

    def break_combo(self, reason: str) -> None:
        if self.combo > 0:
            self.push_message(f"连击中断（{reason}）。", settings.ORANGE)
            self.combo = 0

    def adjust_metric(self, key: str, delta: int, reason: str, *, push: bool = True, category: str = "系统") -> int:
        actual = self.player.adjust(key, delta, reason)
        if actual == 0:
            return 0
        label = METRIC_LABELS.get(key, key)
        self.logs.add(
            self.turn,
            settings.clock_text(self.turn),
            category,
            f"{label} {actual:+d}（{reason}）",
        )
        if push:
            color = settings.GREEN if actual > 0 else settings.RED
            self.push_message(f"{label} {actual:+d}：{reason}", color)
        if actual <= -4:
            self.effects.flash(settings.RED, 36)
        return actual

    # ------------------------------------------------------------------
    # 生活线：体力 / 心情 / 家庭 / 行动点
    # ------------------------------------------------------------------
    def _apply_life_decay(self) -> None:
        """夜班消耗：每回合只写一条合并日志，避免日志刷屏。"""
        actual = self.player.decay_life()
        detail = " · ".join(
            f"{settings.LIFE_LABELS[key]} {settings.format_signed(actual[key])}"
            for key in settings.LIFE_KEYS
        )
        current = " / ".join(str(int(getattr(self.player, key))) for key in settings.LIFE_KEYS)
        self.logs.add(
            self.turn,
            settings.clock_text(self.turn),
            settings.LIFE_CATEGORY,
            f"夜班消耗：{detail}（当前 {current}）",
        )

    def _announce_ap_penalty(self) -> None:
        """体力档位扣行动点时，补一条明确提示（否则玩家只会觉得“少了”）。"""
        penalty = self.player.life_ap_penalty()
        if penalty <= 0:
            return
        text = f"体力不支：本回合行动点 −{penalty}（体力 {self.player.energy}）"
        self.logs.add(
            self.turn,
            settings.clock_text(self.turn),
            settings.LIFE_CATEGORY,
            text,
        )
        self.push_message(text, settings.RED if penalty >= settings.LIFE_AP_PENALTY_HEAVY else settings.ORANGE)

    def adjust_life(self, key: str, delta: int, reason: str, *, push: bool = True) -> int:
        """修改生活数值：写一条「生活」日志并推送消息。"""
        if key not in settings.LIFE_KEYS:
            return 0
        actual = self.player.adjust_life(key, delta, reason)
        if actual == 0:
            return 0
        label = settings.LIFE_LABELS.get(key, key)
        text = f"{label} {settings.format_signed(actual)}（{reason}）"
        self.logs.add(
            self.turn,
            settings.clock_text(self.turn),
            settings.LIFE_CATEGORY,
            text,
        )
        if push:
            self.push_message(text, settings.GREEN if actual > 0 else settings.RED)
        return actual

    def adjust_action_points(self, delta: int, reason: str, *, push: bool = True) -> int:
        """直接增减当前行动点（clamp 到 0–99），不进公司指标日志。"""
        delta = int(delta)
        if delta == 0:
            return 0
        old = int(self.player.action_points)
        new = max(0, min(99, old + delta))
        actual = new - old
        if actual == 0:
            return 0
        self.player.action_points = new
        text = f"行动点 {settings.format_signed(actual)}（{reason}）"
        self.logs.add(
            self.turn,
            settings.clock_text(self.turn),
            settings.LIFE_CATEGORY,
            text,
        )
        if push:
            self.push_message(text, settings.GREEN if actual > 0 else settings.ORANGE)
        return actual

    def spend_resources(self, ap: int, money: int, reason: str) -> bool:
        if not self.player.can_pay(ap, money):
            return False
        self.player.action_points -= ap
        if money:
            self.adjust_metric(MetricKey.FUNDS, -money, reason)
        return True

    def recompute_availability(self, reason: str) -> None:
        """按业务服务健康度重算可用性，而不是简单数设备。"""
        value = self.services.availability(self.devices)
        delta = value - self.player.availability
        if delta == 0:
            return
        self.player.adjust(MetricKey.AVAILABILITY, delta, reason)
        self.logs.add(
            self.turn,
            settings.clock_text(self.turn),
            "系统",
            f"{METRIC_LABELS[MetricKey.AVAILABILITY]} {delta:+d}（{reason}）",
        )
        if delta <= -5:
            self.push_message(f"服务可用性 {delta:+d}：{reason}", settings.ORANGE)

    # ==================================================================
    # 事件与选择
    # ==================================================================
    def contain_event(
        self,
        event: Any,
        method: str,
        *,
        security_gain: int = 2,
        device_id: str = "",
    ) -> None:
        """控制攻击：停止扩散，但事件仍处于“待清除”状态。"""
        if event.eradicated or event.contained:
            return
        event.mark_contained(method, self.turn, device_id=device_id)
        if event.response_turn is None:
            event.response_turn = max(1, self.turn - event.start_turn + 1)
            self.player.stats["response_turns"].append(event.response_turn)
        for alert in self.events.alerts:
            if alert.event_id == event.event_id and not alert.resolved:
                alert.mark_controlled(f"已通过「{method}」控制，等待清除")
        device = self.devices.get(event.active_device_id)
        if device is not None and not device.isolated and device.status in ("感染", "可疑"):
            device.set_status("正常")
        self.recompute_availability("事件控制后业务恢复")
        self.logs.add(
            self.turn,
            settings.clock_text(self.turn),
            "操作",
            f"事件「{event.name}」已被控制，方式：{method}；根因尚未清除。",
        )
        self.record_timeline(
            "contain",
            f"控制「{event.name}」：{method}",
            event_id=event.event_id,
        )
        self.push_message(
            f"「{event.name}」已控制，但还没清除。选择相关设备执行「清除威胁」。",
            settings.YELLOW,
        )
        self.audio.play("click")
        self.effects.flash(settings.YELLOW, 24)
        node_rect = self.network_view.node_rects.get(event.active_device_id)
        position = node_rect.center if node_rect else None
        self.effects.add_floater("已控制 · 待清除", settings.YELLOW, position)
        self.effects.add_burst(
            position or (settings.SCREEN_WIDTH // 2, settings.SCREEN_HEIGHT // 2 - 60),
            settings.YELLOW,
            10,
        )

    def eradicate_event(
        self,
        event: Any,
        method: str,
        *,
        security_gain: int = 3,
        device_id: str = "",
    ) -> None:
        """清除根因：事件真正解决，告警才会关闭，并结算连击。"""
        if event.eradicated:
            return
        event.mark_eradicated(method, self.turn, device_id=device_id)
        if event.response_turn is None:
            event.response_turn = max(1, self.turn - event.start_turn + 1)
            self.player.stats["response_turns"].append(event.response_turn)
        for alert in self.events.alerts:
            if alert.event_id == event.event_id and not alert.resolved:
                alert.resolve(f"已通过「{method}」清除根因")
        device = self.devices.get(event.active_device_id)
        if device is not None:
            if device.isolated:
                device.status_before_isolation = "正常"
            elif not device.online:
                device.status_before_offline = "正常"
            elif device.status in ("感染", "可疑"):
                device.set_status("正常")
        self.recompute_availability("事件清除后业务恢复")
        # 同一事件只奖励一次，避免“隔离→解除→再隔离”刷安全度
        if not event.rewarded:
            event.rewarded = True
            self.adjust_metric(MetricKey.SECURITY, security_gain, f"清除「{event.name}」（{method}）")
            self.adjust_metric(MetricKey.REPUTATION, 2, "彻底清除安全事件，客户信心回升")
            self.combo += 1
            self.best_combo = max(self.best_combo, self.combo)
            if self.combo > 1:
                self.push_message(f"干净处置连击 ×{self.combo}！", settings.ACCENT)
                self.effects.add_combo(f"COMBO ×{self.combo}")
                self.audio.play("combo")
            if self.combo % 2 == 0:
                gained = min(2, self.player.max_action_points + 2 - self.player.action_points)
                if gained > 0:
                    self.player.action_points += gained
                    self.push_message(f"连击奖励：行动点 +{gained}", settings.GREEN)
        self.logs.add(
            self.turn,
            settings.clock_text(self.turn),
            "操作",
            f"事件「{event.name}」根因已清除，方式：{method}。",
        )
        success_text = event.stage_text("success", "")
        if success_text:
            self.logs.add(
                self.turn,
                settings.clock_text(self.turn),
                "操作",
                f"清除结果：{success_text}",
            )
        self.push_message(f"事件「{event.name}」已彻底清除。", settings.GREEN)
        self.audio.play("success")
        self.effects.flash(settings.GREEN, 30)
        node_rect = self.network_view.node_rects.get(event.active_device_id)
        position = node_rect.center if node_rect else None
        self.effects.add_floater(f"清除 +{security_gain}", settings.GREEN, position)
        self.effects.add_burst(
            position or (settings.SCREEN_WIDTH // 2, settings.SCREEN_HEIGHT // 2 - 60),
            settings.GREEN,
            16,
        )
        self.record_timeline(
            "eradicate",
            f"清除「{event.name}」：{method}",
            event_id=event.event_id,
            severity=getattr(event, "severity", 0),
            stage=getattr(event, "stage_index", 0) + 1,
        )

    def resume_events_on(self, device_id: str, method: str = "隔离设备") -> list[str]:
        names: list[str] = []
        for event in self.events.events:
            if (
                event.contained
                and not event.eradicated
                and event.containment_method == method
                and event.containment_device == device_id
            ):
                event.resume()
                names.append(event.name)
                device = self.devices.get(device_id)
                device_name = device.name if device else device_id
                action_name = "解除隔离" if method == "隔离设备" else "重新启动"
                self.events.create_alert(
                    self,
                    title=f"事件重新活跃：{event.name}",
                    level="高危",
                    target_id=event.active_device_id,
                    event_id=event.event_id,
                    source_ip=event.source_ip,
                    account=event.account,
                    detail=f"{device_name} {action_name}后，之前被压制的攻击链重新活跃。",
                )
                self.logs.add(
                    self.turn,
                    settings.clock_text(self.turn),
                    "告警",
                    f"{device_name} {action_name}，事件「{event.name}」重新活跃。",
                    source=device_name,
                )
                self.push_message(f"警告：{action_name}使「{event.name}」重新活跃！", settings.RED)
        return names

    def event_for_alert(self, alert: Any) -> Any:
        if alert is None:
            return None
        return self.events.get_event(getattr(alert, "event_id", None))

    def campaign_for_alert(self, alert: Any) -> dict[str, Any] | None:
        """告警所属的攻击战役（同源情报）；独立事件返回 None。"""
        event = self.event_for_alert(alert)
        if event is None:
            return None
        return self.events.campaign_of(getattr(event, "event_id", ""))

    def related_alerts(self, alert: Any) -> list[Any]:
        """按事件、来源 IP 或账号找出有关联的告警，用于情报关联提示。"""
        if alert is None:
            return []
        related = []
        for other in self.events.alerts:
            if other.alert_id == alert.alert_id:
                continue
            if (
                (alert.event_id and other.event_id == alert.event_id)
                or (alert.source_ip and other.source_ip == alert.source_ip)
                or (alert.account and other.account == alert.account)
            ):
                related.append(other)
        return related

    def event_for_device(self, device_id: str) -> Any:
        events = self.events_for_device(device_id)
        return events[0] if events else None

    def events_for_device(self, device_id: str) -> list[Any]:
        return [
            event
            for event in self.events.active_events()
            if event.active_device_id == device_id
        ]

    def controlled_events_for_device(self, device_id: str) -> list[Any]:
        """该设备上已控制但尚未清除的事件。"""
        return [
            event
            for event in self.events.events
            if event.contained
            and not event.eradicated
            and not event.failed
            and event.active_device_id == device_id
        ]

    def has_event_relation(self, device_id: str) -> bool:
        """设备是否与任何已生成事件相关（包括已处置事件），用于避免误判误封。"""
        for event in self.events.events:
            if device_id in (event.active_device_id, event.target_id):
                return True
        return False

    def selected_device(self) -> Device | None:
        if self.selected_alert is not None:
            return self.devices.get(self.selected_alert.target_id)
        if self.selected_device_id:
            return self.devices.get(self.selected_device_id)
        return None

    def select_device(self, device_id: str) -> None:
        if device_id not in self.devices:
            return
        self.selected_device_id = device_id
        self.selected_alert = None
        self.action_panel._signature = None

    def clear_selection(self) -> None:
        """清空选择，回到业务总览。"""
        self.selected_device_id = None
        self.selected_alert = None
        self.action_panel._signature = None

    def select_alert(self, alert: Any) -> None:
        self.selected_alert = alert
        self.selected_device_id = alert.target_id
        self.action_panel._signature = None

    def current_target(self) -> Target | None:
        if self.selected_alert is not None:
            return Target(
                "alert",
                alert=self.selected_alert,
                device=self.devices.get(self.selected_alert.target_id),
            )
        if self.selected_device_id:
            device = self.devices.get(self.selected_device_id)
            if device is not None:
                return Target("device", device=device)
        return None

    # ==================================================================
    # 操作与消息
    # ==================================================================
    def perform_action(self, option: ActionOption, target: Target) -> ActionResult:
        result = self.actions.execute(self, option, target)
        self.action_panel.sync(self)
        self.log_panel._cache_key = None
        self._show_action_feedback(option, result)
        return result

    # ------------------------------------------------------------------
    # 技术台：真实防御手段（Defense Playbook）
    # ------------------------------------------------------------------
    def current_event(self) -> Any:
        """当前选中告警对应的事件；没选中就返回 None。"""
        alert = self.selected_alert
        if alert is None:
            return None
        return self.event_for_alert(alert)

    def available_techniques(self) -> list[dict[str, Any]]:
        """技术台列表：当前目标可用的真实安全控制、代价与禁用原因。"""
        return technique_view(self, self.current_event())

    def use_technique(self, technique_id: str) -> tuple[bool, str]:
        """执行一个真实安全控制，返回 (是否成功, 给玩家看的结果)。"""
        technique = self.playbook.get(technique_id)
        if technique is None:
            return False, f"没有这个安全控制：{technique_id}"
        event = self.current_event()
        enabled, reason = self.playbook.check(self, event, technique)
        if not enabled:
            self.audio.play("deny")
            self.push_message(f"{technique.name}：{reason}", settings.ORANGE)
            return False, reason
        # 先扣资源：选错层也要付学费——真实运维里工具不适用照样计工时
        self.spend_resources(technique.ap, technique.money, f"安全控制：{technique.name}")
        self.player.stats["actions_used"] = int(self.player.stats.get("actions_used", 0)) + 1
        ok, message = self.playbook.execute(self, event, technique)
        device = self.devices.get(str(getattr(event, "active_device_id", ""))) if event else None
        self.logs.add(
            self.turn,
            settings.clock_text(self.turn),
            "情报" if technique.effect == "intel" else "操作",
            f"{technique.name}：{message}",
            source=device.name if device else "",
            ip=str(getattr(event, "source_ip", "")) if event else "",
            account=str(getattr(event, "account", "")) if event else "",
        )
        if ok and technique.effect in ("contain", "eradicate"):
            self.record_timeline("contain", f"{technique.name}：{message}")
        self.action_panel.sync(self)
        self.log_panel._cache_key = None
        self.audio.play("success" if ok else "deny")
        self.push_message(
            f"{technique.name}：{message}",
            settings.GREEN if ok else settings.ORANGE,
        )
        return ok, message

    def _show_action_feedback(self, option: ActionOption, result: ActionResult) -> None:
        """把“这一步为什么对/为什么无效”写进操作面板的提示行，不只写进日志。"""
        action_id = option.action_id
        if not result.executed:
            self.audio.play("deny")
            return
        if not result.success:
            self.audio.play("deny")
            self.action_panel.set_feedback("操作未生效", result.message, settings.ORANGE)
            return

        stage = ""
        if action_id == "investigate":
            stage = "调查"
            title = "调查成功"
            detail = result.message
        elif action_id in ("isolate", "shutdown", "block_source"):
            stage = "控制"
            title = "控制成功"
            detail = "攻击已停止扩散，但根因还在。下一步：执行“清除威胁”，再恢复业务。"
        elif action_id in ("delete_mail", "reset_password", "patch", "eradicate"):
            stage = "清除"
            title = "清除成功"
            detail = "根因已移除，告警关闭。别忘了解除隔离或启动服务，让业务恢复。"
        elif action_id in ("unisolate", "startup", "restore_backup"):
            stage = "恢复"
            title = "恢复完成"
            detail = "业务已恢复；已经清除的事件不会因为恢复操作重新活跃。"
        elif action_id == "protect_backup":
            title = "加固完成"
            detail = "备份服务器已进入离线保护，勒索损失会明显降低。"
        else:
            title = "操作完成"
            detail = result.message
        # C1：每种操作一个音色，同一个“对了”听起来必须不一样
        self.audio.play(ACTION_SOUNDS.get(action_id, "click"))
        # C2：结果就地写在操作面板里，不再盖住屏幕中央
        self.action_panel.set_feedback(title, detail, settings.GREEN)

    # ------------------------------------------------------------------
    def notify_complaint(self, device: Device, penalty: int) -> None:
        """误封投诉：把“声誉 -5”换成一个人的一句话（只影响文案，不改判定）。"""
        contact = dict(getattr(device, "contact", None) or {})
        name = str(contact.get("name") or "业务方")
        role = str(contact.get("role") or "")
        line = str(contact.get("line") or f"你把 {device.name} 停了，我们这边做不了事。")
        who = f"{name}（{role}）" if role else name
        self.push_message(f"投诉 · {who}：{line}", settings.RED)
        self.logs.add(
            self.turn,
            settings.clock_text(self.turn),
            "情报",
            f"业务投诉：{who}「{line}」（误封 {device.name}，声誉 -{penalty}）",
            source=device.name,
        )
        self.effects.add_banner(f"投诉 · {who}", line, settings.RED)
        self.effects.flash(settings.RED, 26)

    def push_message(self, text: str, color: tuple[int, int, int] | None = None) -> None:
        self.messages.append(
            {"text": str(text), "color": color or settings.TEXT, "turn": self.turn}
        )

    def on_alert_created(self, alert: Any) -> None:
        """EventManager 生成新告警时调用，负责音效与横幅。"""
        self.audio.play("alert")
        target = self.devices.get(alert.target_id)
        target_name = target.short_name if target else alert.target_id
        self.effects.add_banner(
            f"新告警 · {alert.title}",
            f"目标 {alert.target_id} {target_name} · 等级待评估",
            alert.level_color if alert.investigated else settings.ACCENT,
        )

    def on_critical_event(self, event: Any) -> None:
        """高危事件出现时的全屏警示。"""
        self.audio.play("fail")
        self.effects.flash(settings.RED, 80)
        self.effects.add_banner(
            f"高危事件：{event.name}",
            "威胁等级上升 · 立即调查或隔离，不要等待",
            settings.RED,
        )

    # ==================================================================
    # 事件处理
    # ==================================================================
    def handle_event(self, event: pygame.event.Event) -> None:
        if event.type == pygame.QUIT:
            self.running = False
            return

        if self.briefing.visible:
            self.briefing.handle_event(event)
            return

        if self.tutorial_screen.visible:
            action = self.tutorial_screen.handle_event(event, self)
            if action == "practice":
                self.tutorial_screen.close()
                self.tutorial_guide.reset()
            elif action == "close":
                self.finish_tutorial(start=False)
            return

        if self.tutorial_mode and self.tutorial_guide.completed:
            self.tutorial_guide.handle_event(event, self)
            return

        if self.tutorial_mode and self.tutorial_guide.handle_event(event, self):
            return

        if event.type == pygame.KEYDOWN and event.key == pygame.K_F1:
            self.help.toggle()
            return

        if self.help.visible:
            self.help.handle_event(event)
            return

        if self.range_screen.visible:
            self.range_screen.handle_event(event, self)
            return

        if self.decision_screen.visible:
            self.decision_screen.handle_event(event, self)
            return

        if self.playbook_screen.visible:
            self.playbook_screen.handle_event(event, self)
            return

        if self.console_screen.visible:
            self.console_screen.handle_event(event, self)
            return

        if self.history_screen.visible:
            self.history_screen.handle_event(event)
            return

        if self.shop.visible:
            if event.type == pygame.KEYDOWN and event.key == pygame.K_u:
                self.shop.close()
                return
            self.shop.handle_event(event, self)
            return

        if (
            event.type == pygame.KEYDOWN
            and event.key == pygame.K_u
            and self.state in (GameState.PLAYING, GameState.PAUSED)
            and not self.tutorial_mode
            and not (self.state == GameState.PLAYING and self.log_panel.input_active)
        ):
            self.shop.open()
            return

        if (
            event.type == pygame.KEYDOWN
            and event.key == pygame.K_m
            and not (self.state == GameState.PLAYING and self.log_panel.input_active)
        ):
            muted = self.audio.toggle_mute()
            if not muted:
                self.audio.play("click")
            if self.state == GameState.PLAYING:
                self.push_message(f"音效已{'关闭' if muted else '开启'}。", settings.TEXT_DIM)
            return

        if self.state == GameState.MENU:
            self._handle_menu_event(event)
        elif self.state == GameState.PLAYING:
            self._handle_playing_event(event)
        elif self.state == GameState.PAUSED:
            self._handle_paused_event(event)
        elif self.state == GameState.RESULT:
            self._handle_result_event(event)

    def _handle_menu_event(self, event: pygame.event.Event) -> None:
        if event.type == pygame.KEYDOWN and event.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
            self.new_game(briefing=True)
            return
        action = self.menu.handle_event(event)
        if action == "start":
            self.new_game(briefing=True)
        elif action == "continue":
            self.load_game()
        elif action == "tutorial":
            self.new_game(tutorial=True)
            self.effects.banners.clear()
            self.effects.floaters.clear()
            self.effects.flash_alpha = 0
            self.tutorial_screen.open()
        elif action == "help":
            self.help.show()
        elif action == "history":
            self.history_screen.open()
        elif action == "range":
            self.range_screen.open(self)
        elif action == "seed":
            self.seed = random.randint(1000, 9999)
        elif action == "difficulty":
            modes = [mode.mode_id for mode in self.difficulty_set.modes]
            try:
                index = (modes.index(self.difficulty_id) + 1) % len(modes)
            except ValueError:
                index = 0
            self.difficulty_id = modes[index]
            self.push_message(f"难度已切换为：{self.difficulty_mode.name}", settings.ACCENT)
        elif action == "quit":
            self.running = False

    def _handle_playing_event(self, event: pygame.event.Event) -> None:
        # 日志输入框优先获得键盘事件（否则 Esc 会被当成暂停）
        if self.log_panel.handle_event(event, self):
            return
        if self.log_panel.input_active and event.type == pygame.KEYDOWN:
            # 输入状态下的其他按键交给 TEXTINPUT 处理，不能触发暂停/推进回合
            return

        if event.type == pygame.KEYDOWN:
            if event.key == pygame.K_F5:
                self.save_game()
                return
            if event.key == pygame.K_F9:
                self.load_game()
                return

        if event.type == pygame.KEYDOWN:
            if event.key == pygame.K_ESCAPE:
                self.state = GameState.PAUSED
                return
            if event.key == pygame.K_SPACE:
                self.end_turn()
                return
            if event.key in (pygame.K_BACKQUOTE, pygame.K_F2):
                self.console_screen.open(self)
                return
            if event.key == pygame.K_t:
                self.playbook_screen.open()
                return

        if self.console_button.handle_event(event):
            self.console_screen.open(self)
            return
        if self.bottom_buttons["advance"].handle_event(event):
            self.end_turn()
            return
        if self.bottom_buttons["pause"].handle_event(event):
            self.state = GameState.PAUSED
            return

        if self.network_view.handle_event(event, self):
            return
        if self.alert_panel.handle_event(event, self):
            return
        if self.action_panel.handle_event(event, self):
            return

    def _handle_paused_event(self, event: pygame.event.Event) -> None:
        if event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE:
            self.state = GameState.PLAYING
            return
        if self.pause_buttons["resume"].handle_event(event):
            self.state = GameState.PLAYING
        elif self.pause_buttons["save"].handle_event(event):
            self.save_game()
        elif self.pause_buttons["load"].handle_event(event):
            self.load_game()
        elif self.pause_buttons["shop"].handle_event(event):
            self.shop.open()
        elif self.pause_buttons["restart"].handle_event(event):
            self.new_game()
        elif self.pause_buttons["menu"].handle_event(event):
            self.audio.stop_ambient()
            self.state = GameState.MENU

    def _handle_result_event(self, event: pygame.event.Event) -> None:
        if event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE:
            self.audio.stop_ambient()
            self.state = GameState.MENU
            return
        action = self.result_screen.handle_event(event)
        if action == "restart":
            self.new_game()
        elif action == "menu":
            self.audio.stop_ambient()
            self.state = GameState.MENU

    # ==================================================================
    # 更新
    # ==================================================================
    def update(self, dt: float) -> None:
        if self.state == GameState.MENU:
            self.menu.update(dt)
        elif self.state == GameState.PLAYING:
            self.action_panel.sync(self)
            self.action_panel.update(dt)
            for button in self.bottom_buttons.values():
                button.update(dt)
        elif self.state == GameState.PAUSED:
            for button in self.pause_buttons.values():
                button.update(dt)
        elif self.state == GameState.RESULT:
            self.result_screen.update(dt)
        if self.shop.visible:
            self.shop.update(dt)
        if self.history_screen.visible:
            self.history_screen.update(dt)
        if self.playbook_screen.visible:
            self.playbook_screen.update(dt)
        if self.console_screen.visible:
            self.console_screen.update(dt)
        if self.range_screen.visible:
            self.range_screen.update(dt)
        if self.state == GameState.PLAYING:
            self.console_button.update(dt)
        if self.decision_screen.visible:
            self.decision_screen.update(dt)
        if self.tutorial_screen.visible:
            self.tutorial_screen.update(dt)
        if self.tutorial_mode:
            self.tutorial_guide.update_step(self)
            self.tutorial_guide.update(dt)
        if self.briefing.visible:
            self.briefing.update(dt)
        self.effects.update(dt)
        self.help.update(dt)

    # ==================================================================
    # 绘制
    # ==================================================================
    def draw(self) -> None:
        self.screen.blit(self.background, (0, 0))
        self._draw_scanline()
        if self.state == GameState.MENU:
            self.menu.draw(self.screen, self)
        else:
            self._draw_play()
            self._draw_night_tint()
            self._draw_collapse_warning()
            if self.state == GameState.PLAYING:
                self.effects.draw(self.screen)
            if self.state == GameState.PAUSED:
                self._draw_pause()
            elif self.state == GameState.RESULT and self.report is not None:
                self.result_screen.draw(self.screen, self.report, self)
        self._draw_turn_recap()
        if self.decision_screen.visible:
            self.decision_screen.draw(self.screen, self)
        if self.shop.visible:
            self.shop.draw(self.screen, self)
        if self.history_screen.visible:
            self.history_screen.draw(self.screen, self)
        if self.playbook_screen.visible:
            self.playbook_screen.draw(self.screen, self)
        if self.console_screen.visible:
            self.console_screen.draw(self.screen, self)
        if self.range_screen.visible:
            self.range_screen.draw(self.screen, self)
        if self.tutorial_screen.visible:
            self.tutorial_screen.draw(self.screen, self)
        elif self.tutorial_mode:
            self.tutorial_guide.draw(self.screen, self)
        if self.briefing.visible:
            self.briefing.draw(self.screen)
        if draw_utils.FONT_FALLBACK:
            self._draw_font_warning()
        if self.help.visible:
            self.help.draw(self.screen)
        pygame.display.flip()

    def _draw_scanline(self) -> None:
        """缓慢移动的扫描线，让背景有一点“正在监控”的感觉。"""
        ticks = pygame.time.get_ticks()
        y = (ticks // 26) % (settings.SCREEN_HEIGHT + 160) - 80
        line = pygame.Surface((settings.SCREEN_WIDTH, 2), pygame.SRCALPHA)
        line.fill((0, 224, 255, 12))
        self.screen.blit(line, (0, y))
        glow = pygame.Surface((settings.SCREEN_WIDTH, 26), pygame.SRCALPHA)
        for offset in range(26):
            alpha = max(0, int(7 * (1 - offset / 26)))
            pygame.draw.line(glow, (0, 224, 255, alpha), (0, offset), (settings.SCREEN_WIDTH, offset))
        self.screen.blit(glow, (0, y + 2))

    def _draw_font_warning(self) -> None:
        font = draw_utils.get_font(12, True)
        text = "未找到中文字体：中文可能显示为方块，请安装微软雅黑或黑体。"
        image = font.render(text, True, settings.RED)
        rect = pygame.Rect(8, settings.SCREEN_HEIGHT - 24, image.get_width() + 16, 20)
        pygame.draw.rect(self.screen, (30, 10, 12), rect, border_radius=4)
        self.screen.blit(image, (rect.x + 8, rect.y + 3))

    def _draw_play(self) -> None:
        self.dashboard.draw(self.screen, self)
        self.network_view.draw(self.screen, self)
        self.device_panel.draw(self.screen, self)
        self.alert_panel.draw(self.screen, self)
        self.log_panel.draw(self.screen, self)
        self.action_panel.draw(self.screen, self)
        self.console_button.draw(self.screen, pygame.mouse.get_pos())
        self._draw_bottom()
        # 顶栏「值班员状态」的悬停提示最后画，避免被下面的面板盖住
        self.dashboard.draw_tooltip(self.screen)

    def _draw_turn_recap(self) -> None:
        """B1：推进回合后的 1.7 秒“呼吸”，压在拓扑图上，不挡告警列表。"""
        if self.state != GameState.PLAYING or not self.recap_visible():
            return
        recap = self.turn_recap or {}
        items: list[tuple[str, tuple[int, int, int]]] = list(recap.get("items", []))
        next_lines: list[str] = list(recap.get("next", []))

        title_font = draw_utils.get_font(13, True)
        body_font = draw_utils.get_font(11)
        small_font = draw_utils.get_font(10)
        width = 576
        inner = width - 24
        line_height = 16

        # 先按行宽把条目排成若干行，再算卡片高度
        lines: list[list[tuple[str, tuple[int, int, int], int]]] = [[]]
        used = 0
        sep_w = body_font.size("  ·  ")[0]
        for text, color in items:
            text_w = body_font.size(text)[0]
            advance = text_w + (sep_w if lines[-1] else 0)
            if lines[-1] and used + advance > inner:
                lines.append([])
                used = 0
                advance = text_w
            lines[-1].append((text, color, sep_w))
            used += advance
        if not items:
            lines = [[("这一小时风平浪静，没有任何指标变化。", settings.TEXT_FAINT, 0)]]

        wrapped_next: list[str] = []
        for text in next_lines:
            wrapped_next.extend(draw_utils.wrap_text(f"预警 · {text}", small_font, inner))

        height = 12 + 20 + len(lines) * line_height + (len(wrapped_next) * 14 + 4 if wrapped_next else 0) + 8
        rect = pygame.Rect(20, 72, width, height)
        panel = self._overlay((11, 18, 27, 236))
        self.screen.blit(panel, (rect.x, rect.y), pygame.Rect(0, 0, rect.width, rect.height))
        pygame.draw.rect(self.screen, settings.ACCENT_DARK, rect, 1, border_radius=8)
        pygame.draw.rect(
            self.screen, settings.ACCENT, (rect.x, rect.y + 8, 3, rect.height - 16), border_radius=2
        )

        title = title_font.render(f"第 {recap.get('turn', self.turn)} 回合结算", True, settings.ACCENT)
        self.screen.blit(title, (rect.x + 12, rect.y + 8))
        clock = small_font.render(f"{recap.get('clock', '')} 结束", True, settings.TEXT_FAINT)
        self.screen.blit(clock, (rect.x + 20 + title.get_width(), rect.y + 11))

        y = rect.y + 30
        for line in lines:
            x = rect.x + 12
            for index, (text, color, sep) in enumerate(line):
                if index and sep:
                    self.screen.blit(body_font.render("  ·  ", True, settings.TEXT_FAINT), (x, y))
                    x += sep
                image = body_font.render(text, True, color)
                self.screen.blit(image, (x, y))
                x += image.get_width()
            y += line_height

        if wrapped_next:
            y += 2
            for line in wrapped_next:
                image = small_font.render(line, True, settings.ORANGE)
                self.screen.blit(image, (rect.x + 12, y))
                y += 14

    def _draw_bottom(self) -> None:
        rect = pygame.Rect(settings.LAYOUT["bottom"])
        header = f"行动点 {self.player.action_points} / {self.player.max_action_points}"
        if self.combo > 1:
            header += f"  ·  连击 ×{self.combo}"
        draw_utils.draw_panel(self.screen, rect, "消息 / 指标变化", header_right=header)

        small = draw_utils.get_font(11)
        messages = list(self.messages)[-6:]
        y = rect.y + 40
        max_width = rect.width - 232
        for message in messages:
            text = draw_utils.ellipsize(f"· {message['text']}", small, max_width)
            image = small.render(text, True, message["color"])
            self.screen.blit(image, (rect.x + 12, y))
            y += 16

        mouse_pos = pygame.mouse.get_pos()
        for button in self.bottom_buttons.values():
            button.draw(self.screen, mouse_pos)

    def _draw_pause(self) -> None:
        overlay = draw_utils.dim_surface(settings.SCREEN_SIZE, 180)
        self.screen.blit(overlay, (0, 0))
        rect = pygame.Rect(390, 80, 500, 560)
        pygame.draw.rect(self.screen, settings.PANEL_BG, rect, border_radius=12)
        pygame.draw.rect(self.screen, settings.PANEL_BORDER_LIGHT, rect, 1, border_radius=12)
        title = draw_utils.get_font(26, True).render("值班暂停", True, settings.ACCENT)
        self.screen.blit(title, (rect.centerx - title.get_width() // 2, rect.y + 24))

        info_font = draw_utils.get_font(13)
        lines = (
            f"当前回合：第 {self.turn} / {settings.TOTAL_TURNS} 回合（{settings.clock_text(self.turn)}）",
            f"随机种子：{self.seed}",
            f"安全度 {self.player.security}%   ·   资金 {settings.format_money(self.player.funds)}",
            f"可用性 {self.player.availability}%   ·   数据完整度 {self.player.integrity}%",
            f"{self.audio.state_text}（按 M 切换）   ·   连击 ×{self.combo}",
        )
        for index, line in enumerate(lines):
            image = info_font.render(line, True, settings.TEXT_DIM)
            self.screen.blit(image, (rect.centerx - image.get_width() // 2, rect.y + 74 + index * 22))

        mouse_pos = pygame.mouse.get_pos()
        for button in self.pause_buttons.values():
            button.draw(self.screen, mouse_pos)

    # ==================================================================
    # 主循环
    # ==================================================================
    def run(self) -> None:
        while self.running:
            dt = self.clock.tick(settings.FPS) / 1000.0
            for event in pygame.event.get():
                self.handle_event(event)
            self.update(dt)
            self.draw()
