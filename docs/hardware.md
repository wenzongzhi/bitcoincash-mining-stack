# 现场验收记录方法

目前均待现场验收。只在维护者授权的隔离网络运行。真实地址、RPC 密码、控制 key、setup code、会话及完整矿机 IP 不进入报告。

1. 固定 Stack 版本、核心提交、BCHN 版本、激活规则、Pi OS 发行和架构、内存与温度、ASIC 型号及固件、网络延迟和合成连接数。保留原 NerdQaxe 配置的私有副本。两台 NerdQaxe 先验证连续运行，再分别换 Avalon Nano 3/3S、Bitaxe。按设备可用性补 Antminer 和 Whatsminer。
2. 每台记录订阅、版本位协商、授权、首个 clean Job、有效与无效 Share 的数量和错误码、重复、变难度后旧单、网线断开重连、Web 和 Core 分别重启、节点离线恢复和相同高度换链。按账户和 Worker 对照统计。用真实 Chipnet 节点独立核对提交哈希、active chain、coinbase 脚本与模板奖励，保存脱敏证据。
3. Pi 3B+ Debian 64 位，以有权限的监测用户运行 `python scripts/observe_pi.py --hours 72 --out /受限路径/pi.jsonl`。监测工具使用单独的 Python 环境及 httpx，读取两个 systemd PID、/proc、DB 容量和公开汇总，不读取 IPC key。每分钟汇总 RSS，取整套峰值并与 256 MiB 对照。CPU 使用相邻两行 CPU 秒之差除以墙钟秒差，PID 或启动 ticks 变动算重启。journal_usage 是主机总量，另用 journalctl 按单元统计区间日志字节。对照 OOM 日志、拒绝率和磁盘增长。采集失败或时长不足不能通过。另在实际节点时钟同步条件下记录至少 100 次 tip 与对应通知时间，报告 P50、P95、最大值和样本数。
4. 参照 [BCHN 公告](https://bitcoincashnode.org/en/newsroom/2026-11-14_opinion_on_faster_blocktime) 和正式发布说明核对预览、正式版、升级前后、激活边界与重组结果。每种记录 GBT 字段、bits/target、coinbasevalue、时间范围和 workid。Regtest 测试和正式激活验证分别签核。未经确认不升级生产主网。
