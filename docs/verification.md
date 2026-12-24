# 算法验证与 AI 接口

## A4 本地联锁

`lnb_a4` 只接受整数 flags 0～255，从最低位依次表示 CC_OUT1、CC_OUT2、OC_N、WIN_OK、EXT_SEL、运行请求、本轮配置已完成、锁定。返回 rf_req、mcu_on、mcu_mute 三个布尔量。仅适用于 CC 去抖完成且输入有效时。

`a4_interlock` 用 BitVec 8 证明三个掩码判据与逐位规格等价。Python 通过 MCP 对 Rust 遍历 256 种输入，按 CC 状态表独立重算。OUT1 低且无过流并有请求才允许供电。窗口有效、本地控制且配置完成才允许 ON，锁定后才允许解除静音。外控时这些 GPIO 被隔离。证明不覆盖外部控制器、故障锁存、模数转换、USB 时序、硬件响应和编译器。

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

### IQ 数学模型

|定理|覆盖范围|
|---|---|
|`iq_pair`、`shift_index`|I/Q 分量配对索引、4096 点移频排列的可逆性与瀑布列边界|
|`fft_split`、`hann_nonnegative`|复数 DFT 偶奇拆分等式与余弦在 [−1,1] 时的窗值范围|
|`psd_integral`、`waterfall_average`|以 Parseval 等式为前提验证归一化，证明两块按窗能量合并的恒等式。回放另检验 Parseval 数值误差|
|`power_bounds`、`peak_interval`|两侧舍弃功率各不超过 0.5% 时的保留功率下界，以及频偏候选搜索边界|
|`mixer_energy`、`mixer_phase`|单位旋转能量守恒、有参考相位差乘积的展开|
|`passband`、`doppler_residual`|理想接收窗的坐标等价与已知参考和振荡器偏置时的频移残差|

这里只验证数学性质，未证明 rustfft、相位解缠、峰的物理身份或实际多普勒可辨识性。参见 [IQ 验证协议](iq.md)。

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
|lnb_iq|{"slot":6}|仅 4 或 6。特例返回 kind=derived、录波分析摘要、候选峰和受控注入结果。工作目录必须为仓库根目录。原始文件缺失或校验失败时返回 isError，绝不写文件。|
|lnb_a4|{"flags":0}|0～255，返回 A4 本地联锁计算值。位序及使用限制见上文。|
|lnb_budget|{"scenario":3}|[共享预算模型](../tools/model/src/budget.rs)的六组计算情景。1/2、3/4、5/6 的输入损耗分别是 0.2、0.4、0.7 dB，奇数档芯片增益 21 dB，偶数档 27 dB。保留浮点精度，CSV 显示两位小数|

先检查 isError，再解析 content[0].text 中的 JSON，核对 version 和 kind（录波为 derived，其他为 calculated）。输入必须为规定范围内的单个整数，附加字段被拒绝。服务不会读取仪器、修改硬件或推送仓库。仓库自带 [spacelibre-lnb Skill](../.agents/skills/spacelibre-lnb/SKILL.md)，需由支持项目 Skill 的客户端加载。
