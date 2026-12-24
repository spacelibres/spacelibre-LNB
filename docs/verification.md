# 算法验证与 AI 接口

## 证明边界

[Lean 源码](../proofs/LNB.lean) 对应 [固件核心](../firmware/src/lib.rs) 和 [规划工具](../tools/plan/src/main.rs)。Lean 和 mathlib 固定为 4.19.0 对应版本，依赖提交见 proofs/lake-manifest.json。以下是规格索引，验证结果以对应提交的检查日志为准。

|Rust 计算|Lean 定理|前提和结论|
|---|---|---|
|Channel、midpoint_mhz、lo_mhz、divider、tuning_writes|`tuning`|输入 1～8，PFD 25 MHz，验证 LO 范围、整除、N 分频高低字节与频槽上限|
|plan 的 RF、IF、镜像与测试点|`frequencies`|每槽宽 250 MHz，频槽两端、中间有效带边缘及镜像均映射到指定 IF|
|attenuation_code|`attenuation`|0～31 dB 内反向编码可逆|
|locked|`lock_bit`|对全部 8 位读数，位掩码等价于取低位|
|budget 的五级级联|`friis`|正线性增益与损耗下，逐级递推等于独立展开式。无源级噪声因子等于损耗|
|功率比与 dB|`db_roundtrip`、`db_of_product`|用实数指数定义线性倍率，验证分贝逆变换和正数乘积的对数加法|
|240 MHz 积分热噪声|`noise_power`|正的谱密度、噪声带宽、噪声因子与增益的乘积转换成 dB 和|

定理证明的是显式数学模型。Python 调用 Rust 进程检查全部支持的离散输入和六组预算，精度以 [质量规范](quality.md) 为准。尚无 Rust 到 Lean 的机器级等价证明、通用浮点误差界或实物 RF 性能保证。寄存器地址、时序与器件典型值属于外部输入，须另查手册和实测。MCP 仅封装现有函数。文件 I/O、JSON 协议与版本流程由软件测试覆盖。

## 重现

安装 Rust、Python 3.11+、Git、elan，准备 thumbv6m-none-eabi 目标。首次在 proofs 目录运行以下命令获取所需 mathlib 编译缓存。

```text
lake exe cache get Mathlib.Analysis.SpecialFunctions.Log.Basic Mathlib.Tactic.FieldSimp Mathlib.Tactic.Ring
lake env lean -DwarningAsError=true LNB.lean
```

回到仓库根目录执行 `python tests/verify.py`。验证失败、缺少 Lean 工具或 mathlib 缓存时不得报告全部通过。禁止用占位证明、新公理或修改期望值掩盖失败。新增算法时先写前提、单位、不变量、独立反例和定理，再更新本表与测试。

## MCP 与 Skill

运行 `cargo build --locked --release --features mcp --bin lnb-mcp`。在 MCP 客户端配置本地 stdio 服务，command 指向构建产物的绝对路径，Windows 示例为 `D:\spacelibre-LNB\target\release\lnb-mcp.exe`。无参数，无需访问令牌。客户端按 [MCP 2025-06-18](https://modelcontextprotocol.io/specification/2025-06-18/server/tools) 进行初始化、发送 initialized 通知、列举并调用工具。标准输出只包含逐行 JSON-RPC。

|工具|arguments|返回的 result|
|---|---|---|
|lnb_channel|{"slot":4}|频槽、RF/LO/IF（MHz）、分频值和按顺序排列的十进制 [地址, 数据]|
|lnb_attenuation|{"db":20}|db 和 0x300 的 code|
|lnb_lock|{"status":1}|输入字节与 locked 布尔值|
|lnb_budget|{"scenario":3}|[共享预算模型](../tools/model/src/budget.rs)的六组计算情景。1/2、3/4、5/6 的输入损耗分别是 0.2、0.4、0.7 dB，奇数档芯片增益 21 dB，偶数档 27 dB。保留浮点精度，CSV 显示两位小数|

解析 content[0].text 中的 JSON，检查 kind=calculated 和 version。输入必须为规定范围内的单个整数，附加字段被拒绝。服务不会读取仪器、修改硬件或推送仓库。仓库自带 [spacelibre-lnb Skill](../.agents/skills/spacelibre-lnb/SKILL.md)，需由支持项目 Skill 的客户端加载。
