# v1.0.0 设计调整记录

## M0 · 2026-12-21，编码前审查

按 00→01→02→03→04 全文审阅。本地 main 与 GitHub main 对应的提交如下。三个项目均未发现 AGENTS.md。

* [Stack](https://github.com/wenzongzhi/bitcoincash-mining-stack/tree/9508cd0869216dae11f4bf0db5d272d56bb72232) Apache-2.0，main 上有未跟踪 design-requirement、document、start-stack.ps1/bat。README 所指根 requirements.txt 缺失。保留用户文件，切到 codex/product-v1。
* [Proxy](https://github.com/wenzongzhi/bitcoincash-stratum-proxy/tree/4da0f0adaa564ea70988d2b023f69d133508d1a8) Apache-2.0，源码和 README 声明 requests、base58、ecashaddress。主分支没有 test，使用本地 feature/provide-status-json-for-web-dashboard 6d4e93b 未跟踪的测试，原 test、document 和缓存不动，独立工作树 .work/proxy 从 main 分支建立 codex/product-v1。
* [Dashboard](https://github.com/wenzongzhi/python-service-dashboard/tree/a4afb87f91659b4439c03529fa18652f0de52721) 本机目录 python-cli-web-wrapper-framework，当前 feature/bitcoincash-solo-miner-dashboard cab102f，未跟踪 .gitignore。main 无 LICENSE，pyproject 无许可声明，不能据此推断独立发行授权。仅沿用本 Stack 已收录的样式与展示布局，发行前维护者仍须确认权属。依赖 FastAPI、Uvicorn、Pydantic，开发测试 httpx/pytest。通用插件可执行动作并经 WebSocket 返回整份状态，不接入产品路由，不改框架。
* Git 树对比 proxy/main → Stack 仅主脚本 114 行差异与 runtime_status.py 新增 435 行，无独立主线额外协议修复。沿用连接事件、assigned work、原子快照，旧快照含 IP 和 RPC host，不能直接公开。两个项目的 testnet 脚本相同。独立代理没有自动 VarDiff，仅有固定值和协商，保留协商、增加每单难度和上限。测试网已有 CashAddr 校验可参数化复用，统一按 20 字节 P2PKH/P2SH，拒绝旧函数会错误拼接的其他长度。移除 ecashaddress，RPC 走标准库独立连接，避免默认代理、重定向和盲重试。保留 proposal 可选诊断及 workid。原测试依赖已删除的 show_message，恢复显式调用能力，默认成功响应维持 README 语义。
* M1 采用每连接串行校验与有界发送队列，TCP 背压代替额外 submit 队列，候选独立执行。SQLite、配置事务、快照与历史只在 Stack。为使尚未推送的独立提交也能离线复现，Stack 锁定独立仓库提交与源码归档哈希，发布构建校验后使用同一份包。M1 回归后退出旧内嵌实现。文档 00–04 和验收门槛不变，外部实机项目保留待验收。
BCHN 当前 [submitblock 文档](https://docs.bitcoincashnode.org/doc/json-rpc/submitblock/) 将第二参数注明为兼容性占位串。保持旧实现仅在模板明确给出 workid 时传原对象，需在指定 BCHN 实测，不能将模拟结果视为正式接口确认。
