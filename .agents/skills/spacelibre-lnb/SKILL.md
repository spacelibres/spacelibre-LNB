---
name: spacelibre-lnb
description: 为 SpaceLibre-LNB 计算 ADMV4640 单信道频率、寄存器与衰减码，解释锁定状态，审查项目算法和 Lean 验证结果。用于该项目的离线设计与验证。
---

从仓库根目录读取 AGENTS.md、docs/quality.md 和 docs/verification.md。以 Cargo.toml 为版本来源。

- 单槽计算优先调用 MCP 的 lnb_channel，slot 为 1～8 的整数。按原顺序列出十六进制地址和数据，0x200 最后写。CH4 校核点为 RF 11575 MHz、LO 9600 MHz、IF 1975 MHz。
- 单组预算调用 lnb_budget，先核对 docs/verification.md 中的 scenario 及假设。报告输入损耗、增益档、NF 和 240 MHz 噪声功率，标明计算值。不得把不在模型中的条件套入最相近的情景。
- 衰减使用 lnb_attenuation，db 为 0～31 的整数。锁定状态使用 lnb_lock，status 必须来自用户给出的 0x24D 字节。没有读数就说明未知。工具不接触实物。
- 需要全表或噪声预算时，用 cargo run --quiet --locked --bin plan -- --run ID，选择新的合规编号，按 stdout 的 manifest.toml 定位输出。MCP 不可用时可从该表读取信道。发现数据冲突时保留原文件并报告。
- 修改算法时同步更新 proofs/LNB.lean、独立 Python 测试和证明索引。运行 python tests/verify.py。分别报告 Lean、Rust、数值回归和实测状态。缺少验证证据时标为未验证，禁止用参考值替代实测值。
- 不因查询、计算或验证操作推送代码、发布版本或写入硬件。
