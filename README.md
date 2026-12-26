# SpaceLibre-LNB

[GitHub 仓库](https://github.com/spacelibres/spacelibre-LNB) · [设计说明](hardware/lnb-v1/design.md) · [频率表](data/reference/channels.csv) · [变更记录](CHANGELOG.md)

单信道 Ku 接收板。采用 ADL8107 和 ADMV4640，八个可选频槽，固定中频窗口 1850～2100 MHz。硬件方案代号 V1 与软件版本独立。

**A4 板上接口与时钟**　J1（Ku 输入）和 J2（IF 输出）均为正面贴装 I-PEX MHF 7S（20981-001E-02），分别接一根 8-22-0127 双头线。四层一阶 HDI，L2 在两个接口各走 1.15 mm，待板厂确认。在[正面图](hardware/lnb-v1/pcb/A4-review/front.png)找到同一行的 **25 MHz G1**，紧靠它右侧的四个大焊盘就是 [G1 温补晶振](hardware/lnb-v1/pcb/A4.md#板载-25-mhz-参考时钟)。[图纸和制板文件核对结果](hardware/lnb-v1/pcb/A4-review/README.md#图纸与制板文件核对)

[四角 M2 安装孔](hardware/lnb-v1/pcb/A4.md#安装孔) · [按扣座与配线](hardware/lnb-v1/pcb/A4.md#微型同轴接口选型) · [分层走线与回流检查](hardware/lnb-v1/pcb/A4-review/README.md#布线核对)

**[A4 整机时序、时钟与采样](docs/receiver.md)**　USB 常电域给 G1、U5 和 J4 输出缓冲 U19 供电。J4.18 是高阻负载用的常开 25 MHz 输出。关闭射频时只切断送往 U2 的时钟支路及射频电源。U7 的 PH0 通过 R63 接入同一 25 MHz，运行时检查 HSE 与 TIM2 读回。J4.20 预留同步，默认高阻。共用参考仍须由外部采样端提供同步时刻、计数和相位观测。

## 工程结构

[A4 全装交付包](hardware/lnb-v1/fabrication/A4-PCBA.zip) · [工厂要求](hardware/lnb-v1/fabrication/A4/README.md) · [A4 四层工程与验证状态](hardware/lnb-v1/pcb/A4.md) · [A4 单页原理图](hardware/lnb-v1/pcb/A4.pdf) · [工程入口与录波复评](hardware/lnb-v1/pcb/README.md)。工程验证中，禁止投产。

[0.0.3 离线 IQ 回放、频谱与仿真](docs/iq.md) · 原始录波保存在本地，CI 采用明确标记的合成信号。

[算法证明、MCP 配置与调用](docs/verification.md) · [AI Skill](.agents/skills/spacelibre-lnb/SKILL.md)

[文件管理、数据来源及输入输出协议](docs/quality.md)

- `firmware/src/lib.rs` 是纯 Rust 的 no_std 固件核心，提供选台、寄存器写入序列、衰减编码和锁定状态解析。`firmware/src/receiver.rs` 联合处理供电、时钟、配置读回、采样许可及周跳判定。[U7 资源与接收机分工](docs/system.md)列明 49 脚、内存与验收边界。独立时钟启动程序只供 SWD 调试，保持射频关闭，完整接收驱动及外机未接入。
- `tools/plan/src/main.rs` 是 Rust 主机程序，输出八信道 CSV 和增益、噪声预算。所有频率以 MHz 表示。
- `tests/` 只放 Python 测试与验证脚本。CI 调用 Cargo 和 Python，不在工作流中实现业务逻辑。

## 本地验证

需要 Rust stable、Cargo、Python 3.11+、Git 和 elan。先按[验证说明](docs/verification.md)准备 mathlib 缓存。MCP 的 serde_json 仅在启用 mcp 特性时引入。命令在仓库根目录执行。

```text
cargo run --quiet --locked --bin plan -- --run check01
rustup target add thumbv6m-none-eabi thumbv8m.main-none-eabihf
cargo rustc --locked --release --bin a4-clock --features u585 --target thumbv8m.main-none-eabihf -- -C link-arg=-Tfirmware/board/a4.ld
python tests/verify.py
```

首条命令把计算结果写到 target/plan/run-check01/，重复执行需换编号。第二条安装交叉编译目标。每次修改后暂存待提交文件并运行第三条，执行主机构建、两个 ARM 目标的固件库交叉构建、Python 回归及 Lean 验证。需有 Git 历史。尚无可烧录镜像和实测记录。

## 版本和变更记录

Cargo.toml 的 package.version 是唯一版本源，固件和主机程序自动读取。首版 0.0.0，之后每个新版本只将最右一段加一，例如 0.0.1、0.0.2、0.0.3。提交次数与版本号独立。

每个新版本同步更新 Cargo.toml、Cargo.lock 和 CHANGELOG.md，在最上方增加日期、具体变更、验证和限制。保留历史记录。发布标签使用 v0.0.N，必须匹配当前版本。设置 LNB_BASE 为上一版本的 Git 引用可检查相对上版的增量。
