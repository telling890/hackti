# -*- coding: utf-8 -*-
"""HACKTI · 红队行动：终端优先的网络攻防游戏。

没有 SOC 仪表盘、没有告警列表、没有生活线：
启动就是终端，选合同 → 侦察 → 打进去 → 拿 flag → 复盘；
想防守就 persona blue，用同一套传感器和世界。

所有目标、账号、漏洞均为虚构；不连接任何真实网络。
"""

from __future__ import annotations

import sys
from typing import Any

import pygame

import settings
from hackti_app import text
from hackti_app.progress import Progress
from sim.engine import RangeEngine
from sim.line import Line, out
from sim.world import load_missions

W, H = settings.SCREEN_WIDTH, settings.SCREEN_HEIGHT
BG = (5, 8, 6)
PANEL = (8, 17, 13)
PANEL_2 = (11, 24, 18)
BORDER = (27, 58, 42)
BORDER_LIGHT = (43, 90, 64)
TEXT = (217, 255, 231)
DIM = (143, 185, 161)
FAINT = (91, 125, 104)
ACCENT = (61, 255, 139)
RED = (255, 93, 108)
AMBER = (255, 209, 102)
BLUE = (92, 200, 255)
WHITE = (240, 255, 246)

STYLE = {
    "cmd": ACCENT,
    "out": TEXT,
    "dim": DIM,
    "ok": ACCENT,
    "warn": AMBER,
    "err": RED,
    "hint": FAINT,
    "head": ACCENT,
}

APP_COMMANDS = {
    "help": "看命令",
    "contracts": "回到合同列表",
    "select": "select <id> 开始任务",
    "records": "看已完成合同与最佳得分",
    "map": "看目标网络",
    "objectives": "看任务目标",
    "hint": "花 10 分换一条提示",
    "retry": "重开当前任务",
    "abort": "放弃当前任务",
    "debrief": "复盘",
    "clear": "清屏",
    "quit": "退出",
}


class App:
    def __init__(self, screen: pygame.Surface) -> None:
        self.screen = screen
        self.clock = pygame.time.Clock()
        self.running = True
        self.state = "boot"  # boot / mission / debrief
        self.missions = load_missions()
        self.progress = Progress()
        self.engine: RangeEngine | None = None
        self.mission_id = ""
        self.lines: list[Line] = []
        self.input = ""
        self.history: list[str] = []
        self.history_index = -1
        self.scroll = 0
        self.hint_used = False
        self.last_score = 0
        self.last_rank = ""
        self.last_outcome = ""
        self._input_rect = pygame.Rect(20, 78 + 600 - 40, 914 - 40, 30)
        self._boot()

    # ------------------------------------------------------------------
    # 合同 / 任务
    # ------------------------------------------------------------------
    def _boot(self) -> None:
        self.state = "boot"
        self.engine = None
        self.mission_id = ""
        self.lines = [
            Line("HACKTI // RED TEAM OPERATIONS", "head"),
            Line("本地模拟网络 · 不连接真实主机 · 所有目标与账号均为虚构", "dim"),
            Line("", "out"),
            Line("CONTRACTS", "head"),
        ]
        self._append_contracts()
        self.lines += [
            Line("", "out"),
            Line("select <id> 开始（例：select 02）；help 看命令；records 看记录。", "hint"),
        ]
        self.scroll = 0
        self.input = ""

    def _append_contracts(self) -> None:
        for mission in self.progress.sort_missions(self.missions):
            code = str(mission.get("code", "?"))
            name = str(mission.get("name", "?"))
            difficulty = str(mission.get("difficulty", ""))
            status = self.progress.status_text(mission, self.missions)
            style = "ok" if status.startswith("CLEARED") else ("warn" if status.startswith("LOCKED") else "out")
            self.lines.append(Line(f" {code}  {name:<8} [{difficulty:<2}]  {status}", style))

    def _mission_by_token(self, token: str) -> dict[str, Any] | None:
        text_token = str(token).strip()
        for mission in self.missions:
            if text_token in (str(mission.get("id")), str(mission.get("code"))):
                return mission
        return None

    def _start_mission(self, mission: dict[str, Any]) -> None:
        mission_id = str(mission.get("id", ""))
        if not self.progress.is_unlocked(mission):
            self.lines.append(Line(f"合同 {mission_id} 还没解锁：先完成前置合同。", "err"))
            return
        self.engine = RangeEngine.load(mission_id)
        self.mission_id = mission_id
        self.state = "mission"
        self.hint_used = False
        self.progress.record_attempt(mission_id)
        world = self.engine.world
        self.lines = [
            Line(f"MISSION {world.code} // {world.name}  [{world.difficulty}]", "head"),
            Line("", "out"),
            Line(str(mission.get("contract", world.briefing)), "out"),
            Line("", "out"),
            Line("OBJECTIVES", "head"),
        ]
        for item in mission.get("objectives", []):
            self.lines.append(Line(f"  · {item}", "dim"))
        self.lines += [
            Line("", "out"),
            Line("nmap 起步；help 看命令；hint 花 10 分换提示；abort 放弃。", "hint"),
        ]
        self.scroll = 0
        self.input = ""

    def _finish_mission(self) -> None:
        if self.engine is None:
            return
        world = self.engine.world
        success = world.flag_read
        if success:
            self.last_score = self._score(world)
            self.last_rank = self._rank(self.last_score)
            self.last_outcome = "成功"
            self.progress.record_complete(self.mission_id, self.last_score)
        elif world.detection >= 100:
            self.last_score = 0
            self.last_rank = "F"
            self.last_outcome = "被蓝队封禁"
        elif world.tick > world.max_ticks:
            self.last_score = 0
            self.last_rank = "F"
            self.last_outcome = "超时"
        else:
            self.last_score = 0
            self.last_rank = "F"
            self.last_outcome = "未完成"
        self.lines += [
            Line("", "out"),
            Line(f"结果：{self.last_outcome} · 得分 {self.last_score} · 评级 {self.last_rank}", "ok" if success else "warn"),
            Line(f"下一步：retry 重打 / contracts 回合同列表 / next 下一关", "hint"),
        ]
        self.state = "debrief"

    def _score(self, world: Any) -> int:
        if not world.flag_read:
            return 0
        value = 100 - int(world.detection) // 2 - max(0, int(world.tick) - 1 - 3) * 2
        if self.hint_used:
            value -= 10
        return max(0, min(100, value))

    @staticmethod
    def _rank(score: int) -> str:
        if score >= 90:
            return "S"
        if score >= 75:
            return "A"
        if score >= 60:
            return "B"
        return "C"

    # ------------------------------------------------------------------
    # 命令
    # ------------------------------------------------------------------
    def submit(self, raw: str) -> None:
        command = str(raw or "").strip()
        if not command:
            return
        self.history.append(command)
        self.history_index = len(self.history)
        self.input = ""
        self.scroll = 0
        if self.state == "boot":
            self._submit_boot(command)
        elif self.state == "debrief":
            self._submit_debrief(command)
        else:
            self._submit_mission(command)

    def _echo(self, command: str, prompt: str) -> None:
        self.lines.append(Line(f"{prompt} {command}", "cmd"))

    def _submit_boot(self, command: str) -> None:
        self._echo(command, "hackti>")
        parts = command.split()
        name = parts[0].lower()
        args = parts[1:]
        if name in ("quit", "exit"):
            self.running = False
            return
        if name in ("help", "?"):
            self._boot_help()
            return
        if name in ("contracts", "ls"):
            self._boot()
            return
        if name in ("records",):
            self._records()
            return
        if name == "select":
            if not args:
                self.lines.append(Line("用法：select <id>，例：select 02", "hint"))
                return
            mission = self._mission_by_token(args[0])
            if mission is None:
                self.lines.append(Line(f"没有这个合同：{args[0]}", "err"))
                return
            self._start_mission(mission)
            return
        if name == "clear":
            self.lines = []
            return
        self.lines.append(Line(f"hackti: command not found: {name}", "err"))
        self.lines.append(Line("可用：contracts / select <id> / records / help / quit", "hint"))

    def _boot_help(self) -> None:
        self.lines.append(Line("COMMANDS", "head"))
        for name, desc in APP_COMMANDS.items():
            self.lines.append(Line(f"  {name:<12} {desc}", "dim"))
        self.lines.append(Line("任务内还支持：nmap / gobuster / hydra / ssh / curl / mysql / cat / persona / trace / debrief", "hint"))

    def _records(self) -> None:
        if not self.progress.completed:
            self.lines.append(Line("还没有完成任何合同。", "warn"))
            return
        self.lines.append(Line("RECORDS", "head"))
        for mission in self.progress.sort_missions(self.missions):
            mission_id = str(mission.get("id"))
            if mission_id in self.progress.completed:
                self.lines.append(
                    Line(f"  {mission.get('code')}  {mission.get('name'):<8}  best {self.progress.best(mission_id)}", "ok")
                )

    def _submit_mission(self, command: str) -> None:
        if self.engine is None:
            self._boot()
            return
        self._echo(command, self.engine.prompt)
        parts = command.split()
        name = parts[0].lower()
        args = parts[1:]
        if name in ("abort", "contracts"):
            self._boot()
            return
        if name == "exit":
            self._boot()
            return
        if name == "hint":
            self._hint()
            return
        if name == "objectives":
            for item in self._current_mission().get("objectives", []):
                self.lines.append(Line(f"  · {item}", "dim"))
            return
        if name == "map":
            self._print_map()
            return
        if name == "help":
            self._mission_help()
            return
        if name == "clear":
            self.lines = []
            return
        if name == "retry":
            self._start_mission(self._current_mission())
            return
        if name in ("select", "mission") and args:
            mission = self._mission_by_token(args[0])
            if mission is None:
                self.lines.append(Line(f"没有这个合同：{args[0]}", "err"))
            else:
                self._start_mission(mission)
            return
        if name in ("missions", "contracts"):
            self._boot()
            return

        result = self.engine.run(command)
        for line in result:
            if line.style == "clear":
                self.lines = []
                continue
            if line.style == "exit":
                self._boot()
                return
            self.lines.append(line)
        world = self.engine.world
        if world.flag_read or world.detection >= 100 or world.tick > world.max_ticks:
            self._finish_mission()

    def _submit_debrief(self, command: str) -> None:
        self._echo(command, "hackti>")
        parts = command.split()
        name = parts[0].lower()
        if name in ("quit", "exit"):
            self.running = False
            return
        if name in ("contracts", "ls"):
            self._boot()
            return
        if name in ("retry", "again"):
            mission = self._current_mission()
            if mission:
                self._start_mission(mission)
            return
        if name == "debrief" and self.engine is not None:
            for line in self.engine.run("debrief"):
                self.lines.append(line)
            return
        if name == "next":
            for mission in self.progress.sort_missions(self.missions):
                mission_id = str(mission.get("id"))
                if mission_id == self.mission_id:
                    continue
                if self.progress.is_unlocked(mission) and not self.progress.is_completed(mission_id):
                    self._start_mission(mission)
                    return
            self.lines.append(Line("没有更多可打的合同了。", "warn"))
            return
        if name == "records":
            self._records()
            return
        if name in ("help", "?"):
            self.lines.append(Line("可用：retry / next / contracts / records / quit", "hint"))
            return
        self.lines.append(Line("可用：retry / next / contracts / records / quit", "hint"))

    def _hint(self) -> None:
        hint = str(self._current_mission().get("hint", "没有提示。"))
        if self.hint_used:
            self.lines.append(Line(f"提示（已付费）：{hint}", "hint"))
            return
        self.hint_used = True
        self.lines.append(Line(f"提示（-10 分）：{hint}", "warn"))

    def _current_mission(self) -> dict[str, Any]:
        for mission in self.missions:
            if str(mission.get("id")) == self.mission_id:
                return mission
        return {}

    def _mission_help(self) -> None:
        self.lines.append(Line("MISSION COMMANDS", "head"))
        self.lines.append(Line("  侦察：nmap / gobuster / dig / whoami / ls / cat / ps / netstat", "dim"))
        self.lines.append(Line("  进攻：hydra / ssh / curl / mysql / sudo", "dim"))
        self.lines.append(Line("  防守：persona blue → alerts / netflow / http-log / trace / iptables / waf / edr / patch", "dim"))
        self.lines.append(Line("  流程：objectives / map / hint / debrief / retry / abort", "dim"))

    def _print_map(self) -> None:
        if self.engine is None:
            return
        world = self.engine.world
        self.lines.append(Line("NETWORK", "head"))
        exposed = [item for item in world.hosts.values() if item.exposed]
        internal = [item for item in world.hosts.values() if not item.exposed]
        self.lines.append(Line(f"  ATK  {world.attacker_ip}", "out"))
        for host in exposed:
            ports = ",".join(str(port) for port in sorted(host.services))
            self.lines.append(Line(f"   └─ {host.host_id:<7} {host.ip:<15} [{ports}]", "ok"))
        for host in internal:
            ports = ",".join(str(port) for port in sorted(host.services))
            via = ",".join(host.reachable_from) or "—"
            self.lines.append(Line(f"   └─ {host.host_id:<7} {host.ip:<15} [{ports}]  ← {via}", "warn"))

    # ------------------------------------------------------------------
    # 事件
    # ------------------------------------------------------------------
    def handle_event(self, event: pygame.event.Event) -> None:
        if event.type == pygame.QUIT:
            self.running = False
            return
        if event.type == pygame.KEYDOWN:
            if event.key == pygame.K_ESCAPE:
                if self.state == "mission":
                    self._submit_mission("abort")
                else:
                    self.running = False
                return
            if event.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                self.submit(self.input)
                return
            if event.key == pygame.K_BACKSPACE:
                self.input = self.input[:-1]
                return
            if event.key == pygame.K_UP:
                self._history(-1)
                return
            if event.key == pygame.K_DOWN:
                self._history(1)
                return
            if event.key == pygame.K_PAGEUP:
                self.scroll += 8
                return
            if event.key == pygame.K_PAGEDOWN:
                self.scroll = max(0, self.scroll - 8)
                return
            if event.key == pygame.K_TAB:
                self._complete()
                return
            if event.key == pygame.K_l and (event.mod & pygame.KMOD_CTRL):
                self.lines = []
                return
        if event.type == pygame.TEXTINPUT:
            if event.text and event.text.isprintable():
                self.input += event.text
            return
        if event.type == pygame.MOUSEWHEEL:
            self.scroll = max(0, self.scroll + int(event.y) * 3)

    def _history(self, direction: int) -> None:
        if not self.history:
            return
        if self.history_index == -1:
            self.history_index = len(self.history)
        self.history_index = max(0, min(len(self.history) - 1, self.history_index + direction))
        self.input = self.history[self.history_index]

    def _complete(self) -> None:
        value = self.input
        if " " in value:
            return
        pool = list(APP_COMMANDS)
        if self.state == "mission" and self.engine is not None:
            pool += list(self.engine.handlers)
        if self.state == "boot":
            pool += [str(item.get("id")) for item in self.missions] + [str(item.get("code")) for item in self.missions]
        matches = sorted({item for item in pool if item.startswith(value)})
        if matches:
            self.input = matches[0] + " "

    # ------------------------------------------------------------------
    # 绘制
    # ------------------------------------------------------------------
    def draw(self) -> None:
        self.screen.fill(BG)
        self._grid()
        self._topbar()
        self._terminal()
        self._hud()
        pygame.display.flip()

    def _grid(self) -> None:
        for x in range(0, W, 32):
            pygame.draw.line(self.screen, (10, 18, 14), (x, 0), (x, H))
        for y in range(0, H, 32):
            pygame.draw.line(self.screen, (10, 18, 14), (0, y), (W, y))

    def _topbar(self) -> None:
        pygame.draw.rect(self.screen, (6, 11, 8), (0, 0, W, 64))
        pygame.draw.line(self.screen, BORDER, (0, 64), (W, 64))
        f = text.font(22, True)
        self.screen.blit(f.render("HACKTI", True, ACCENT), (24, 14))
        small = text.font(10)
        self.screen.blit(small.render("RED TEAM OPERATIONS", True, FAINT), (26, 42))
        if self.engine is not None:
            world = self.engine.world
            right = f"{world.code} {world.name}  ·  {world.clock}  ·  DETECTION {world.detection}%"
        else:
            right = "SELECT CONTRACT"
        rf = text.font(12, True)
        image = rf.render(right, True, DIM)
        self.screen.blit(image, (W - 24 - image.get_width(), 24))

    def _terminal(self) -> None:
        rect = pygame.Rect(20, 78, 914, 600)
        pygame.draw.rect(self.screen, PANEL, rect, border_radius=4)
        pygame.draw.rect(self.screen, BORDER, rect, 1, border_radius=4)
        view = pygame.Rect(rect.x + 16, rect.y + 14, rect.width - 32, rect.height - 62)
        f = text.font(13)
        line_h = 19
        rows: list[tuple[str, str]] = []
        for line in self.lines:
            for piece in text.wrap(line.text, f, view.width):
                rows.append((piece, line.style))
        visible = max(1, view.height // line_h)
        max_scroll = max(0, len(rows) - visible)
        self.scroll = max(0, min(max_scroll, self.scroll))
        start = max(0, len(rows) - visible - self.scroll)
        self.screen.set_clip(view)
        y = view.y
        for content, style in rows[start : start + visible]:
            self.screen.blit(f.render(content, True, STYLE.get(style, TEXT)), (view.x, y))
            y += line_h
        self.screen.set_clip(None)
        if max_scroll:
            track = pygame.Rect(rect.right - 8, view.y, 3, view.height)
            pygame.draw.rect(self.screen, (18, 36, 26), track)
            ratio = visible / max(1, len(rows))
            thumb = max(16, int(view.height * ratio))
            pos = 1 - self.scroll / max(1, max_scroll)
            pygame.draw.rect(self.screen, ACCENT, (track.x, view.y + int((view.height - thumb) * pos), 3, thumb))

        input_rect = pygame.Rect(rect.x + 16, rect.bottom - 42, rect.width - 32, 28)
        pygame.draw.rect(self.screen, (5, 10, 7), input_rect, border_radius=3)
        pygame.draw.rect(self.screen, BORDER_LIGHT if self.input else BORDER, input_rect, 1, border_radius=3)
        prompt = self._prompt()
        pf = text.font(13, True)
        self.screen.blit(pf.render(prompt, True, ACCENT if self.state != "mission" else (BLUE if self.engine and self.engine.world.persona == "blue" else ACCENT)), (input_rect.x + 8, input_rect.y + 6))
        pw = pf.size(prompt)[0]
        value = text.ellipsize(self.input, f, input_rect.width - pw - 30)
        self.screen.blit(f.render(value, True, TEXT), (input_rect.x + 16 + pw, input_rect.y + 6))
        if (pygame.time.get_ticks() // 520) % 2 == 0:
            cx = input_rect.x + 16 + pw + f.size(value)[0]
            pygame.draw.line(self.screen, ACCENT, (cx, input_rect.y + 5), (cx, input_rect.bottom - 5))

    def _prompt(self) -> str:
        if self.state == "mission" and self.engine is not None:
            return self.engine.prompt + " "
        if self.state == "debrief":
            return "hackti> "
        return "hackti> "

    def _hud(self) -> None:
        rect = pygame.Rect(950, 78, 310, 600)
        pygame.draw.rect(self.screen, PANEL, rect, border_radius=4)
        pygame.draw.rect(self.screen, BORDER, rect, 1, border_radius=4)
        y = rect.y + 14
        x = rect.x + 16
        width = rect.width - 32
        label = text.font(10, True)
        body = text.font(12)
        small = text.font(10)
        self.screen.blit(label.render("MISSION", True, FAINT), (x, y))
        y += 18
        if self.engine is None:
            self.screen.blit(body.render("未选择", True, DIM), (x, y))
            y += 24
            self.screen.blit(label.render("CONTRACTS", True, FAINT), (x, y))
            y += 18
            for mission in self.progress.sort_missions(self.missions):
                status = self.progress.status_text(mission, self.missions)
                color = ACCENT if status.startswith("CLEARED") else (DIM if status == "OPEN" else FAINT)
                self.screen.blit(small.render(f"{mission.get('code')} {mission.get('name')}", True, color), (x, y))
                y += 15
                self.screen.blit(small.render(f"   {status}", True, FAINT), (x, y))
                y += 17
            return

        world = self.engine.world
        self.screen.blit(body.render(f"{world.code} {world.name}", True, TEXT), (x, y))
        y += 18
        self.screen.blit(small.render(f"[{world.difficulty}]  {world.tick}/{world.max_ticks} turn", True, FAINT), (x, y))
        y += 24

        self.screen.blit(label.render("OBJECTIVE", True, FAINT), (x, y))
        y += 17
        for item in self._current_mission().get("objectives", []):
            for row in text.wrap(f"· {item}", small, width):
                self.screen.blit(small.render(row, True, DIM), (x, y))
                y += 14
        y += 8

        self.screen.blit(label.render("TARGETS", True, FAINT), (x, y))
        y += 17
        for host in world.hosts.values():
            ports = ",".join(str(port) for port in sorted(host.services))
            tag = "EXT" if host.exposed else "INT"
            self.screen.blit(small.render(f"{host.host_id:<7} {host.ip:<15} {tag}", True, TEXT), (x, y))
            y += 14
            self.screen.blit(small.render(f"        ports {ports}", True, FAINT), (x, y))
            y += 16
        y += 2

        self.screen.blit(label.render("DETECTION", True, FAINT), (x, y))
        y += 16
        bar = pygame.Rect(x, y, width, 6)
        pygame.draw.rect(self.screen, (18, 36, 26), bar)
        ratio = world.detection / 100
        color = ACCENT if ratio < 0.6 else (AMBER if ratio < 0.85 else RED)
        pygame.draw.rect(self.screen, color, (bar.x, bar.y, int(bar.width * ratio), 6))
        y += 12
        self.screen.blit(small.render(f"{world.detection}%", True, color), (x, y))
        if world.detection >= 85:
            self.screen.blit(small.render("!! BLUE TEAM TRACING SOURCE", True, RED), (x + 46, y))
        y += 22

        self.screen.blit(label.render("NETWORK", True, FAINT), (x, y))
        y += 16
        for host in world.hosts.values():
            if host.exposed:
                self.screen.blit(small.render(f"ATK → {host.host_id}", True, ACCENT), (x, y))
            else:
                via = ",".join(host.reachable_from) or "?"
                self.screen.blit(small.render(f"{via} → {host.host_id}", True, AMBER), (x, y))
            y += 14

    # ------------------------------------------------------------------
    def run(self) -> None:
        try:
            pygame.key.start_text_input()
        except pygame.error:
            pass
        while self.running:
            dt = self.clock.tick(60) / 1000.0
            for event in pygame.event.get():
                self.handle_event(event)
            self.draw()
        pygame.quit()


def main() -> int:
    pygame.init()
    screen = pygame.display.set_mode((W, H))
    pygame.display.set_caption(f"{settings.GAME_TITLE} {settings.GAME_VERSION}")
    text.set_font_path(settings.find_chinese_font())
    App(screen).run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
