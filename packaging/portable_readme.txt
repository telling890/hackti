HACKTI · 红队行动  v1.0.0（Windows 64 位）
=========================================================

【启动】
双击“HACKTI.exe”即可开始。

首次启动可能被 Windows SmartScreen 拦截，这是未做代码签名的
PyInstaller 程序的常见现象：
  更多信息 → 仍要运行。

【怎么玩】
启动就是终端：

  contracts                 看合同
  select 02                 选一个任务
  nmap -sV 203.0.113.10     侦察
  hydra -l admin -P rockyou.txt ssh://203.0.113.10
  ssh admin@203.0.113.10
  cat /home/admin/flag.txt

任务内：
  help                      看命令
  objectives / map          看目标与网络
  hint                      花 10 分换提示
  persona blue              切蓝队，用传感器看自己
  debrief                   复盘
  abort                     放弃

【文件】
  saves/hackti_progress.json  你的完成记录；删除即可重置。
  删除整个“HACKTI”文件夹即可卸载，不会写注册表。

【边界】
所有目标、账号、漏洞均为虚构；游戏不连接真实网络，
不包含可运行的恶意代码，只用于教学演示。
