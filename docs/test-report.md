# v1.0.0 预发布验证

本机 Windows x64，Python 3.12.6，2026-12-21 开始。全部模拟节点仅绑定回环，未接触生产 RPC、真实钱包或在用矿机。基线提交见 design-adjustments.md。

## M0

* 独立 main 归档加本机 test，python -B -m unittest discover -s test -v，58 项中 57 通过，test_client_message_uses_standard_notification_shape 因缺少 send_client_message 报错。原 test 未纳入上游提交。
* Dashboard main 归档及 Stack 内嵌 Dashboard 分别 python -B -m pytest -q -p no:cacheprovider，3/3、4/4 通过，各有一条 warning，退出时另有 pyreadline3 析构 WinError，pytest 退出 0。
* 原协议行为包括错误码 21 stale、22 重复，先看当前连接难度再判区块，旧任务被 clean 清空，worker 未绑定，地址回退。后四项会造成归属和候选风险，按 02 修正。
* 回环 fake BCHN 对原版 GBT/submitblock 测试通过，固定原版空块/含交易、workid、字节序、版本位和合成地址输出为独立代理 test/vectors.json。

## M1

独立代理 00115d97，unittest discover -s test，31/31 通过，含移植的 26 项算法向量及五组协议、故障、网络、候选集成测试。不是原 58 项逐一重跑。Windows 11 build 26300，Intel Family 6 Model 165，8 逻辑 CPU，默认 1 s 探测，回环模拟节点，20 个真实 TCP 客户端，连续 100 次同高度换 tip。修改 fake tip 至全部客户端读取 clean notify，P50 1.047 s，P95 1.078 s，max 1.094 s。未测实际 BCHN、ASIC 和网络传播。

## M2

python -m pytest -q --tb=short，4/4 组通过（9.95 s）。控制 token、RPC 认证失败、明确 IBD 后恢复、revision 冲突和幂等、停止后应用、端口占用、候选启动注入 RPC 失败并回滚、切 Chipnet、重名双会话、地址等价、锁住 stats 写事务时提交候选、重组及算力清零、重启恢复、拒绝新 schema。注入 RUNNING 行模拟崩溃，不等于真实断电。Starlette TestClient 兼容警告和本机 pyreadline3 析构消息。长时间背压、真实磁盘满及断电待验收。

## M3

python -m pytest -q，累计 7/7 组通过（19.88 s）。同 M2 警告。node --check 两份脚本通过。Playwright 1.56.0 / Chrome 158.0.8127.108 首测失败，Windows MIME 推断 .js 为 text/plain，修正后 tests/browser_e2e.py 通过。临时目录、三个回环 HTTP listener、fake BCHN，向导连接检查、设置、恢复、登录、概览、TCP 模拟矿工连接、390×844 地址查询及无横向溢出。尚未验证实际断电及手机系统。

## M4

Windows x64 原生 3.12.6，pip --require-hashes + pip check 成功。首次发现缺少 sniffio，补锁重测。代理 31/31，Stack 8/8（20.27 s），含受控目录、旧 code 作废、运行锁和 SQLite 备份完整性。PyInstaller 6.21.0 onedir、--version、--help、self-test（资源、三 DB、Argon2、三 HTTP listener 和模拟 Regtest RPC）通过。tzdata hidden import 警告，应用只用 UTC。WinSW 2.12.0 x64 取自官方发布并锁定下载摘要，Inno Setup 6.4.3 使用 NuGet Tools.InnoSetup，ISCC Authenticode Valid。Windows 安装器编译成功，未签名，未在当前机器安装。Bash -n 检查构建及四个维护脚本，PowerShell AST 检查三个脚本，Workflow YAML 解析通过。无 Docker、可用 WSL 或原生 Debian 环境，两种 DEB 未生成。正式 CI、三目标 PKG-01–08（安装、升级、系统 ACL、服务重启和卸载等）仍待验收。

## M5 · 2026-12-22（本机时间）

真实 Windows BCHN 双节点，仅用临时 Regtest 数据目录、一次性本机 RPC cookie、合成矿工地址和回环 TCP。首次使用单节点时 GBT 返回 -9（无对等连接）。补上第二个只监听回环的临时节点后重测。下载 ZIP 对照发布摘要，未独立验证 GPG 身份。

| 运行版本 | 高度 106，只有 Coinbase | 高度 107，含一笔普通交易 |
|---|---|---|
| [29.2.0](https://github.com/bitcoin-cash-node/bitcoin-cash-node/releases/tag/v29.2.0) | 2c84d461b960d6df8f608bd862d5edf43a5a62e0c09fe76224b7cf8f31c28ccf | 08374278a46119092c4cbd58b6af62af4503e7092a39c8104d1c0ab4203919b8 |
| [29.2.1 upgrade2027_temp](https://download.bitcoincashnode.org/misc/builds/upgrade2027_temp/) | 7cd615d524453c70aa47de625ffe084c1cbd4f5696e2a4447d99dc537fff4d81 | 71293c94591dac3d764d24a54a1fc0ace18cff8817d0bff51787b303652fcf28 |

* 29.2.0 Windows ZIP SHA256 764ad61419a541148bc501ffd187c619eafea3b2e3f9c3a85e8db9550652b599。预览版 ZIP SHA256 5403829f2e37b59dcfb2d439c2ccca4912bb9a06f6a8f7bbc2c5c44f7bd39b16，与官方临时目录两份校验清单匹配。
* 两版 tests/regtest.py 均通过。先用临时钱包生成 105 块，再通过 Stratum 连接，测试两组不同的 Regtest 脚本。逐块以 getblock 确认 active、交易数、txid、实际 Coinbase 首个输出 scriptPubKey。对第 107 块 invalidateblock 后重查，孤块为 1。重启 Manager 后 blocks_found 仍为 2，历史 best 恢复，旧连接为 0。临时链销毁，哈希仅供核对该次运行。
* 29.2.0 加 --latency，默认 tip_poll_s=1，模板刷新 5 s，单个 TCP 客户端，100 次生成新区块。每次从发起 generatetoaddress 到收到对应 tip 的 clean notify（包含节点生成时间），P95 1.078 s、最大 1.094 s，满足本机此工况 2 秒目标。与 M1 相同主机，两轮统计恰好相同，按原始进程输出记录。未计量 ASIC 固件响应。
* 补测 tests/test_processes.py 1/1 通过（26.62 s）。子进程强制退出 Web，矿工 ping 成功；重开 Web，强制退出 Core，Public 转 OFFLINE；Core 恢复运行，手工 Stop 后再杀进程重开仍 STOPPED。未执行真实 OS 重启。

### 发布门槛

| SRS | 已有证据与待验收内容 |
|---|---|
| AT-01、20 | 已编译 Windows 包，三平台干净安装、升级、权限和卸载待验收 |
| AT-02–04 | 回环 RPC 认证失败、错链、IBD、重复设置、PENDING 恢复已测。设置竞争、设置期间断电仍待验收 |
| AT-05–09 | 模拟客户隔离、错误 worker、等价地址、重复会话、无历史、浏览器查询；两台真实 ASIC 并发待验收 |
| AT-10–14 | 路由隔离、CSRF、错误 token、限流、revision、端口回滚、密码变更、进程终止已测。真实系统服务恢复、应用中掉电待验收 |
| AT-15–19 | 回环故障、同高换 tip、难度边界、重复及过期、两个版本 Regtest 接受区块和重组、模拟网络切换。真实多网长跑待验收 |
| AT-21–23 | 未取得现场固件配置、Pi 3B+、可用 Chipnet ASIC 或正式 2027 激活节点。NerdQaxe、Avalon Nano 3/3S、Bitaxe、可选 Antminer/Whatsminer、72 h RSS≤256 MiB 和 CPU/磁盘/拒绝率、Chipnet payout、升级边界全部待验收。SQLite 写锁测试不代表磁盘耗尽。 |

截至本轮 M5，结论为 PRE-RELEASE。未发布 Git 标签或 Release，未修改现场节点、矿机或系统服务。后续 Windows 本机修复安装见文末。

## 首轮构建复测（旧安装包已撤回，请勿使用）

Windows 产品构建提交 088f0ed4ca857b404eb7608225198af02d64f75c，独立代理 00115d97aa12ff0410c1d0a457677712fa112465。2026-12-22 再次运行 packaging/build_windows.ps1，pip check 通过，独立代理 31/31（2.402 s），产品 pytest 13/13（52.87 s，1 条 Starlette 警告）。新增并发幂等和互斥、密码保留、分钟工作量、分页和外键、BIP310、重授权、proposal 显式拒绝与 RPC 故障、按 hash 追查和进程级恢复。proposal 测试首轮复用启用 proposal 的模拟模板导致预期不符，按诊断模式与正常提交分别建立模板后通过。

Ruff 通过。mypy --follow-imports=skip --ignore-missing-imports 对产品 12 个源文件无报错，未对未标注函数做严格类型证明。Chrome 向导、登录、手机宽度查询复测通过。git archive 解压后核心摘要和提交校验通过，独立回归 31/31，资源自检和开发 OpenAPI 导出成功。冻结 EXE 自检通过。Inno Setup 生成未签名安装器 22,674,563 字节，SHA256 为 6054ebde9a2789626142558721e58bb72b270ee2a0faccf98ce1883f8e0ff1cc。后续文档和源码 ZIP 版本识别的改动不影响程序载荷。

## 2026-12-22 Windows 修复安装与管理页复测

* 旧包复制了应用和卸载程序，但两个服务均未注册（查询返回 1060），8001 无监听。PowerShell 事件 4100 指向服务安装时的 sc.exe 调用。用 Windows PowerShell 5.1 复现了带引号的 Program Files 路径被拆成多个参数。此前的编译和冻结程序自检未覆盖系统注册。
* 改用 Win32_Service.Create 传递完整路径，回读注册信息，增加安装失败日志和卸载快捷方式。保留原构建的冻结程序和 WinSW。修复版未签名安装包共 22,676,366 字节，SHA256 为 `449a2b85c1690320151a660c6f6558834773b51cf5678a48fa43d235936e8d55`。
* Windows PowerShell 5.1.26100.10248 执行 packaging/test_service_args.ps1 通过。模拟 CIM 检查两个含空格的路径、服务账户、自动启动及非零返回码处理。该测试已加入构建入口。5 个 PowerShell 文件语法解析通过。
* 修复后在隔离测试目录执行 python -m pytest -q --tb=short，13/13 通过（53.03 s）。1 条 Starlette TestClient 对 httpx 的弃用警告。
* 在授权的本机覆盖修复已有的不完整安装，安装进程退出码 0。未启用 LAN 防火墙选项。两个服务均为 Running、Auto，账户分别为对应 NT SERVICE 虚拟账户，SCM 路径完整且带引号。8001 和 17333 只监听 127.0.0.1。8000 监听所有 IPv4 地址。
* Chrome 无头访问管理根路径，最终 /admin/setup 返回 HTTP 200，一次性代码输入框可见，未捕获页面脚本错误。admin.js、style.css、设置状态接口均返回 200，状态 UNINITIALIZED。8000 的 /healthz 返回 200，访问管理接口返回 404。17333 未授权访问健康接口返回 401。未生成初始化码，未提交配置，未连接主网。
* 已检查卸载程序、Windows 卸载注册项和开始菜单入口。保留本机安装，未执行卸载。干净无 Python 环境安装、带业务数据升级、重启恢复、卸载后数据保留和确认清理仍待验收。packaging/test_windows.ps1 仅用于可丢弃的测试机。发布状态仍为 PRE-RELEASE。

## 2026-12-22 移除 BCH 兼容页面的模拟温度采集

* Stack 内嵌应用和独立 Dashboard 的 BCH 分支原来均注册并默认选择模拟插件。新测试在旧代码上各复现两项失败。清理后，在两个目录分别执行 python -B -m pytest -q -p no:cacheprovider --tb=short，均为 4/4 通过。覆盖插件列表、旧页面和 REST 接口 404、旧 WebSocket 拒绝连接（1008）、缺少状态文件时无指标、有效状态文件中的矿工和算力。独立 BCH 分支本地提交 6026687，通用 main 仍为 a4afb87。
* 临时回环端口分别启动两份应用，Chrome 打开根路径和显式 BCH 链接均显示 Bitcoin Cash Stratum Proxy，WebSocket 已连接，缺少状态文件时为 STOPPED 且无模拟指标。旧链接 /?plugin=dummy 返回 404。未捕获页面脚本错误。
* 产品 pytest 14/14 通过（53.62 s）。上述三次测试各有一条 Starlette TestClient 弃用警告。CI 已加入内嵌应用测试，YAML 本地解析通过，远端运行待验收。
* 已安装的 v1.0.0 未包含旧插件。Chrome 复查 8000 和 8001 的根路径及带旧插件参数的链接，产品忽略该参数，分别显示 Pool dashboard 和 Mining console。两个端口的旧静态入口、旧脚本、插件列表、模拟快照和指标接口均返回 404。没有修改本机服务或重建安装器。

## 2026-12-22 Windows 本地构建指南复核

Windows 11 x64、CPython 3.12.6、Windows PowerShell 5.1.26100.10248，源码提交 `4e03582aa122bfbacd9c8dd70ee96cfe5ced89ce`。在两份独立目录验证构建，不覆盖原有交付目录。

* Git 归档解压到含空格的路径。首次联网受限，开放本次构建的网络访问后，pytest 仍因系统临时目录下的既有测试目录不可读而出现 13 项错误。按 README 将 `PYTEST_DEBUG_TEMPROOT` 指向当前项目的 `.work` 后重跑，31 项核心测试和 14 项产品测试全部通过。冻结程序自检、安装包生成和 SHA256 对照通过。未修改系统权限。
* 从 GitHub 克隆 `codex/product-v1`，确认提交与上述归档一致。开始时没有 `.venv`、`.work` 或 `dist`。设定 `PIP_NO_CACHE_DIR=1` 禁用 pip 缓存，按 README 建立虚拟环境并运行 `packaging/build_windows.ps1`。下载 34 个 wheel，pip check 和服务注册参数测试通过。核心 31/31（2.168 s），产品 14/14（35.00 s）。自动下载 WinSW 2.12.0 和 Tools.InnoSetup 6.4.3，两份文件的 SHA256 和 ISCC 签名验证均通过。
* GitHub 克隆目录内的 PyInstaller 6.21.0 冻结程序通过版本、帮助、资源和回环自检。构建退出码 0，未签名安装包 22,675,894 字节，SHA256 为 `fe923d60d8f7edf27c2d25b52f9930554792c260e399969634868f0d77b68974`，与同批次的 .sha256 和 .json 一致。不同构建的文件哈希可能不同，请始终比对同一批次的文件。
* 两次均有 Starlette TestClient 弃用警告和 PyInstaller 的 tzdata 隐式导入警告。本轮仅做独立构建验证，没有安装或卸载新生成的包。全新系统上的安装、升级和卸载继续待验收。
