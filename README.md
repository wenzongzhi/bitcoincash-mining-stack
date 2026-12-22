# Bitcoin Cash Mining Stack v1.0.0 · PRE-RELEASE

面向可信局域网的 BCH Solo Mining Server。配置节点和矿机前请读 [迁移指南](docs/migration.md) 和 [实测报告](docs/test-report.md)。**当前尚未完成三平台安装验收、真实 ASIC、Chipnet 或 72 小时测试。不要覆盖现有主网部署。**

在 Windows 上从源码生成安装包，只需完成下面三步。已有安装包可直接跳到[安装与初始化](#安装与初始化)。另见 [Windows 卸载](#windows-管理页与卸载)、[Debian 构建](#debian-构建)和[开发与测试](docs/development.md)。

## Windows 本地构建

准备 Windows x64、Git 和 **64 位 Python 3.12**（带 `py` 启动器）。打开 Windows 自带的 64 位 PowerShell 5.1，使用普通用户权限即可。首次构建需要联网，**不用预装 WinSW、Inno Setup、PyInstaller 或 BCHN**。只需本仓库，构建过程不会安装或启动系统服务。

### 1. 获取源码

已有 `codex/product-v1` 的本地副本时，在包含 `packaging` 和 `requirements.lock` 的项目根目录打开 PowerShell，直接进行第 2 步。首次下载可在一个可写目录中执行以下命令。

```powershell
git clone --branch codex/product-v1 --single-branch https://github.com/wenzongzhi/bitcoincash-mining-stack.git
Set-Location .\bitcoincash-mining-stack
```

### 2. 创建独立环境并构建

在同一个 PowerShell 窗口依次执行。脚本会校验仓库内的核心源码，安装锁定的 Python 依赖，运行回归测试，再下载打包工具、生成程序并自检。**会覆盖当前目录下同名的构建产物**，需要保留旧包时请用新的源码目录。

```powershell
py -3.12 -m venv .venv
if ($LASTEXITCODE -eq 0) {
    $env:Path = "$PWD\.venv\Scripts;$env:Path"
    $env:PYTEST_DEBUG_TEMPROOT = "$PWD\.work"
    powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File .\packaging\build_windows.ps1
    if ($LASTEXITCODE -ne 0) { throw "Windows build failed" }
}
```

上述命令只在当前窗口和子进程中选择虚拟环境，并将 pytest 临时文件放在 `.work`，避免系统临时目录权限冲突。执行策略只对这次脚本进程生效。再次构建可复用 `.venv` 和 `.work`。

### 3. 查看安装包

成功后使用 **`dist\bitcoincash-mining-stack_1.0.0_windows_x64.exe`**。同名 `.sha256` 和 `.json` 分别记录校验值和构建信息。`dist\bch-mining-stack\` 是包含依赖的程序目录，其中的 EXE 不能单独分发。下面两条命令显示的哈希应一致，忽略大小写。

```powershell
Get-FileHash .\dist\bitcoincash-mining-stack_1.0.0_windows_x64.exe -Algorithm SHA256
Get-Content .\dist\bitcoincash-mining-stack_1.0.0_windows_x64.sha256
```

**只需要安装包的话，到这里就完成了。** `start.bat` 是开发入口。`packaging\test_windows.ps1` 会实际安装和卸载服务，仅在可丢弃的干净虚拟机上运行。

<details>
<summary>找不到 py 命令</summary>

在 PowerShell 运行 `python --version` 和 `python -c "import struct; print(struct.calcsize('P') * 8)"`。如果分别显示 3.12.x 和 64，可将第 2 步的首行改为 `python -m venv .venv`。否则请先安装 64 位 Python 3.12。

</details>

<details>
<summary>WinSW、Inno Setup 下载失败或需要提前准备文件</summary>

[构建脚本](packaging/build_windows.ps1)会自动下载以下文件，并在每次使用前校验 SHA256。若构建机无法访问下载地址，可在能联网的机器上下载原文件，放到下表的相对路径，再运行第 2 步。

| 下载文件 | 在项目根目录下保存为 | 用途 |
|---|---|---|
| [WinSW 2.12.0 x64](https://github.com/winsw/winsw/releases/download/v2.12.0/WinSW-x64.exe) | `.work\WinSW-x64.exe` | 随安装包提供两个 Windows 服务的启动程序 |
| [Tools.InnoSetup 6.4.3 NuGet 包](https://api.nuget.org/v3-flatcontainer/tools.innosetup/6.4.3/tools.innosetup.6.4.3.nupkg) | `.work\inno.zip` | 将下载的 `.nupkg` 原样改名，脚本自动解压并验证编译器签名 |

若看到 `Dependency checksum mismatch`，请检查下载是否中断或文件版本是否正确，移走损坏的缓存后重试。保留校验步骤。若在 `pip install` 阶段失败，请先检查 Python 包索引和网络，预存以上两个文件无法代替 Python 依赖。

</details>

## 安装与初始化

BCHN 由操作者另行安装和同步，参阅 [官方发布页](https://bitcoincashnode.org/en/download)。在节点端启用 server 和受限的 RPC，只允许矿池服务器访问。RPC 及 Stratum V1 使用明文传输，仅供回环、受信任私网或独立加密隧道。无需把钱包或私钥交给本服务。

使用他人提供的安装包时，安装前比对受信任渠道提供的 SHA256。当前本地生成的 Windows 包未签名，SmartScreen 可能警告。

* Windows x64 使用管理员权限运行 bitcoincash-mining-stack_1.0.0_windows_x64.exe。在提升权限的 PowerShell 中执行 `& "$env:ProgramFiles\BCH Mining Stack\bch-mining-stack.exe" admin setup-token`。通过开始菜单进入 Admin Console。可选防火墙规则仅面向专用网络的本地子网。端口变更需手工调整。
* Debian 12 amd64 或 arm64（包括 64 位 Pi OS 目标）在包目录执行 `sudo apt install ./bitcoincash-mining-stack_1.0.0_$(dpkg --print-architecture).deb`。然后执行 `sudo bch-mining-stack admin setup-token`。Debian 13 兼容性待实测。
* 远程 Debian 在操作员电脑运行 `ssh -N -L 8001:127.0.0.1:8001 user@server`，打开 [管理端](http://127.0.0.1:8001)。不要将管理或控制端口映射到公网。自定义管理端口后两端都要用同一端口。

1. 在 15 分钟内用一次性代码设置管理员，密码 12–256 字符。重复生成将使旧代码失效。
2. 选择网络，填入 RPC 主机名或 IPv4、端口、用户名和密码。使用 Test connection 确认实际 chain 及模板。节点明确 IBD 时可初始化，随后等待节点同步。凭据、网络或模板错误时修正后重试。
3. 设置 Stratum、最大连接和公开端口。展示地址填矿机能到达的 host:port，例如 miner.lan:3333。只向可信来源开放实际 Public 和 Stratum 端口。
4. 提交后如遇中断，用刚创建的账户登录并继续。管理端可单独测试、应用配置，查询异步操作，重启、停机或查看审计。修改节点或挖矿设置会中断连接。手动停止会跨重启保留，Start 重新启用。仅修改展示地址不重启挖矿。
5. 矿池 URL 填 `stratum+tcp://miner.lan:3333`（替换为实际地址），用户名填 `<本网络合法 BCH 地址>.NerdQaxe-01`，密码可填 x。地址决定 Coinbase 收益。没有默认收款地址或注册账户，非法地址会拒绝授权。Worker 名可省略，若填写则 1–64 个 ASCII 字母、数字、点、连字符或下划线。
6. 打开 `http://服务器地址:8000`，输入完整或无前缀 CashAddr、等价 Legacy 地址查询。知道地址的人均可查询。重名 Worker 合并计数。算力只按尚在线的会话、有效 Share 分配难度和滚动窗口估算。离线时实时信息标为未知，历史不能证明私钥归属。

| 网络 | RPC | Stratum | 前缀 |
|---|---:|---:|---|
| mainnet | 8332 | 3333 | bitcoincash |
| testnet4 | 28332 | 3334 | bchtest |
| scalenet | 38332 | 3335 | bchtest |
| chipnet | 48332 | 3336 | bchtest |
| regtest | 18443 | 3337 | bchreg |

## Windows 管理页与卸载

打开 [本机管理页](http://127.0.0.1:8001/) 时使用英文半角冒号。首次打开会进入 `/admin/setup`。如果无法连接，在 PowerShell 运行 `Get-Service BCHMiningCore,BCHMiningWeb`，应看到两个服务均为 `Running`。若安装目录存在但服务缺失，旧版安装器可能在处理含空格的路径时失败。使用[测试报告](docs/test-report.md)中注明的修复版安装包以管理员权限覆盖安装，无需先卸载。如果仍失败，查看安装目录下的 `service-install.log` 和数据目录下的 `logs`。

在 Windows 的“设置 → 应用 → 已安装的应用”中找到 **BCH Mining Stack**，选择“卸载”。也可以从开始菜单选择 **Uninstall BCH Mining Stack**，或直接运行默认路径 `C:\Program Files\BCH Mining Stack\unins000.exe`。安装器已包含卸载程序。

卸载程序会停止并移除两个服务。询问是否永久删除数据和本地备份时，**选“否”保留配置、数据库和备份**。选“是”会永久删除 `%ProgramData%\BCH Mining Stack` 整个目录，包含其中的备份。静默卸载默认保留数据。

## 运维

* CLI 支持 --help、--version、status、core、web、self-test、admin setup-token、admin reset-password、backup --out PATH。维护命令使用本机管理员权限。reset-password 交互输入并撤销所有会话。setup-token 不能覆盖已有管理员。
* Debian 使用 `sudo systemctl status bch-mining-core bch-mining-web` 和 `sudo journalctl -u bch-mining-core -u bch-mining-web -n 100`。Windows 使用 `Get-Service BCHMiningCore,BCHMiningWeb`，日志在 ProgramData 下本产品的 logs 子目录。控制台显示有限的审计条目。
* 升级前停两个系统服务并执行 `bch-mining-stack backup --out 受限目录中的新路径`。备份包含密钥和明文 RPC 凭据，禁止上传。安装器覆盖升级保留数据。Debian `apt remove bitcoincash-mining-stack` 和 Windows 默认卸载保留数据，`apt purge bitcoincash-mining-stack` 或 Windows 明确确认清理将永久删除产品数据及所在目录的备份。完整恢复步骤见 [迁移指南](docs/migration.md)。

## Debian 构建

在 Debian 12 amd64 和 arm64 原生环境中分别执行 `bash packaging/build_linux.sh --arch auto`，需 Python 3.12、dpkg、Git、file、binutils。容器与 runner 定义见 [发布工作流](.github/workflows/release.yml)。安装用户不需要系统 Python。

## 架构与开发

| 进程 | 默认端点 | 数据 |
|---|---|---|
| Core | Stratum 0.0.0.0:3333，内部控制 127.0.0.1:17333 | core.db、stats.db、原子快照 |
| Web | [本机管理](http://127.0.0.1:8001)，[公开查询](http://127.0.0.1:8000) | web.db，经带 token 的 HTTP 查询 Core |

独立代理提供网络、连接、模板、Job、Share 和候选提交。SQLite 只在本仓库的产品集成层使用。通用 Dashboard 保持独立。仓库内的 python-service-dashboard 仅用于兼容旧状态文件，首页只显示 BCH 代理状态，已移除温度模拟插件。生产进程不导入它，禁止把旧插件应用作为公开端启动。产品公开页面每 2 秒刷新。管理端不代理任意命令、文件路径或 RPC。Web 停止不会通知 Core 停机。

源码调试、测试、OpenAPI 和 CI 说明见[开发与测试](docs/development.md)。发布前请查看[设计调整](docs/design-adjustments.md)、[验证报告](docs/test-report.md)与[现场验收](docs/hardware.md)。

Apache-2.0，见 [LICENSE](LICENSE)。发行清单包含核心提交、依赖摘要和第三方声明。
