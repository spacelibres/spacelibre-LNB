---
name: spacelibre-lnb
description: 为 SpaceLibre-LNB 回放 CH4/CH6 IQ 录波，分析功率谱、瀑布图和候选频偏，计算 ADMV4640 寄存器与预算，审查项目算法和 Lean 验证结果。
---

从仓库根目录读取 AGENTS.md、docs/quality.md 和 docs/verification.md。以 Cargo.toml 为版本来源。

- 实际录波按 docs/iq.md 操作。查询使用 lnb_iq，slot 仅支持 4 或 6。读取 kind=derived，先检查覆盖范围、来源与校验状态。返回 isError 时禁止编造结果。需要图表时运行 iq 并用新编号保存。不得把含噪功率宽度当作发射带宽、把强峰当作卫星多普勒或把注入测试当成观测。禁止上传原始录波。

- 单槽计算优先调用 MCP 的 lnb_channel，slot 为 1～8 的整数。按原顺序列出十六进制地址和数据，0x200 最后写。CH4 校核点为 RF 11575 MHz、LO 9600 MHz、IF 1975 MHz。
- 单组预算调用 lnb_budget，先核对 docs/verification.md 中的 scenario 及假设。报告输入损耗、增益档、NF 和 240 MHz 噪声功率，标明计算值。不得把不在模型中的条件套入最相近的情景。
- 衰减使用 lnb_attenuation，db 为 0～31 的整数。锁定状态使用 lnb_lock，status 必须来自用户给出的 0x24D 字节。没有读数就说明未知。工具不接触实物。
- 需要全表或噪声预算时，用 cargo run --quiet --locked --bin plan -- --run ID，选择新的合规编号，按 stdout 的 manifest.toml 定位输出。MCP 不可用时可从该表读取信道。发现数据冲突时保留原文件并报告。
- 修改算法时同步更新 proofs/LNB.lean、独立 Python 测试和证明索引。运行 python tests/verify.py。分别报告 Lean、Rust、数值回归和实测状态。缺少验证证据时标为未验证，禁止用参考值替代实测值。
- 不因查询、计算或验证操作推送代码、发布版本或写入硬件。
- A4 本地联锁用 lnb_a4，按 docs/verification.md 的位序传入 flags。先核实供电授权和控制权。缺读数不推定安全，外控时不以本地输出代替板端电平。查阅 hardware/lnb-v1/pcb/A4.md 的打样限制。
