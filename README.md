# SpaceLibre-LNB

**[硬件 V2 · 国产控制 SoC 架构](hardware/lnb-v2/README.md)** 采用科塔 KTD1025QA 目录八档本振规划 2000 MHz 模拟 IF，保留 25 MHz 共参考。已形成[候选引脚分配](hardware/lnb-v2/control-pins.csv)与[国产化审查](hardware/lnb-v2/qualification.md)，原厂引脚、整板减件及产地尚未核实，不能投板。

## 冻结基线 V1

**硬件 V1 已冻结，可询价和提交制造评审。首板下单待确认，上电与性能验收未完成。**

[冻结结论和证据](hardware/lnb-v1/README.md) · [V1 嘉立创工程](hardware/lnb-v1/pcb/SpaceLibre-LNB-RF-V1/SpaceLibre-LNB-RF-V1.eprj3) · [冻结文件清单](hardware/lnb-v1/V1.lock.json)

[GitHub 仓库](https://github.com/spacelibres/spacelibre-LNB) · [设计说明](hardware/lnb-v1/design.md) · [频率表](data/reference/channels.csv) · [变更记录](CHANGELOG.md)

单信道 Ku 接收板。采用 ADL8107 和 ADMV4640，八个可选频槽，固定中频窗口 1850～2100 MHz。V1 是硬件版号，软件包独立按 Cargo 递增。

**V1 板上接口与时钟**　J1（Ku 输入）和 J2（IF 输出）均为正面贴装 I-PEX MHF 7S（20981-001E-02），分别接一根 8-22-0127 双头线。四层一阶 HDI，L2 在两个接口各走 1.15 mm，待板厂确认。在[正面图](hardware/lnb-v1/pcb/V1-review/front.png)找到同一行的 **25 MHz G1**，紧靠它右侧的四个大焊盘就是 [G1 温补晶振](hardware/lnb-v1/pcb/V1.md#板载-25-mhz-参考时钟)。[图纸和制板文件核对结果](hardware/lnb-v1/pcb/V1-review/README.md#图纸与制板文件核对)

[四角 M2 安装孔](hardware/lnb-v1/pcb/V1.md#安装孔) · [按扣座与配线](hardware/lnb-v1/pcb/V1.md#微型同轴接口选型) · [分层走线与回流检查](hardware/lnb-v1/pcb/V1-review/README.md#布线核对)

**[V1 整机时序、时钟与采样](docs/receiver.md)**　USB 常电域给 G1、U5 和 J4 输出缓冲 U19 供电。J4.18 是高阻负载用的常开 25 MHz 输出。关闭射频时只切断送往 U2 的时钟支路及射频电源。U7 的 PH0 通过 R63 接入同一 25 MHz，运行时检查 HSE 与 TIM2 读回。J4.20 预留同步，默认高阻。共用参考仍须由外部采样端提供同步时刻、计数和相位观测。

## 配套接收卡

**[SpaceLibre-IFD 单通道 SDR 接收卡 · ADI 主版](hardware/ifd/adi/README.md)** 采用全高 PCIe Gen3 ×4、HMC625B、AD9699、HMC7044B 与 AMD Artix UltraScale+。查看[单页原理图](hardware/ifd/adi/review/IFD-ADI.pdf)及[嘉立创工程](hardware/ifd/adi/SpaceLibre-IFD-ADI/SpaceLibre-IFD-ADI.eprj3)。[本卡 J1 接 LNB，J4 接外部信号，二选一](hardware/ifd/adi/multiband.md)。单 ADC 2950 MS/s 实采，单子带八抽一，输出 368.75 MS/s 复样本。同源双、四子带提供 [FPGA 静态配置和 SLIF 3 离线解帧](hardware/ifd/sdr/interface.md#slif-3-多子带诊断)。另有[时钟、参考、GPIO 扩展](hardware/ifd/adi/expansion.csv)。[PCB 布局和布线](hardware/ifd/adi/review/PCB.svg)已纳入工程，[供电、配置和控制](hardware/ifd/adi/startup.md)已布线，尚缺电源与 FPGA 实现签核，禁止投板或插机。[国产备选](hardware/ifd/sdr/README.md)独立审查资料与产地。两版共用 [SLIF 2](hardware/ifd/sdr/interface.md)。V1 保持冻结，V2 等待器件参数。

[接收卡接口与原图](hardware/ifd/README.md)列出[V1 1975 MHz 与 V2 2000 MHz 两种接收模式](hardware/ifd/README.md#频率和采样)，从 LNB J2 送往接收卡 J1，经 LNB J4.18 共用 25 MHz 参考，规划通过 PCIe Gen3 ×4 向电脑或工控机连续传输 I/Q。已绘制[早期 TI 模拟采集参考图](hardware/ifd/review/IFD.pdf)，计算净载荷 1.475 GB/s。[逐脚连接表](hardware/ifd/lnb-interface.csv)与 V1 网表交叉核对。[TI 历史工程](hardware/ifd/SpaceLibre-IFD/SpaceLibre-IFD.eprj3)尚缺时钟合成、FPGA、PCIe、供电和 PCB。

## 工程结构

[V1 全装询价包](hardware/lnb-v1/fabrication/V1-PCBA.zip) · [工厂要求](hardware/lnb-v1/fabrication/V1/README.md) · [V1 四层工程与验证状态](hardware/lnb-v1/pcb/V1.md) · [V1 单页原理图](hardware/lnb-v1/pcb/V1.pdf) · [工程入口与录波复评](hardware/lnb-v1/pcb/README.md)。工程验证中，禁止投产。

[离线 IQ 回放、频谱与仿真](docs/iq.md) · 原始录波保存在本地，CI 采用明确标记的合成信号。

[算法证明、MCP 配置与调用](docs/verification.md) · [AI Skill](.agents/skills/spacelibre-lnb/SKILL.md)

[文件管理、数据来源及输入输出协议](docs/quality.md)

- `firmware/src/lib.rs` 是纯 Rust 的 no_std 固件核心，提供选台、寄存器写入序列、衰减编码和锁定状态解析。`firmware/src/receiver.rs` 联合处理供电、时钟、配置读回、采样许可及周跳判定。[U7 资源与接收机分工](docs/system.md)列明 49 脚、内存与验收边界。独立时钟启动程序只供 SWD 调试，保持射频关闭，完整接收驱动及外机未接入。
- `tools/plan/src/main.rs` 是 Rust 主机程序，输出八信道 CSV 和增益、噪声预算。所有频率以 MHz 表示。
- `tests/` 只放 Python 测试与验证脚本。CI 调用 Cargo 和 Python，不在工作流中实现业务逻辑。

## 本地验证

需要 Rust stable、Cargo、Python 3.11+、Git 和 elan。先按[验证说明](docs/verification.md)准备 mathlib 缓存。MCP 的 serde_json 仅在启用 mcp 特性时引入。命令在仓库根目录执行。

```text
rustup target add thumbv6m-none-eabi thumbv8m.main-none-eabihf
python tests/verify.py
./target/release/plan --run check01
```

接收卡另有[联合诊断测试](hardware/ifd/sdr/validation.md#adi-主版联合回归)和[供电故障注入](hardware/ifd/adi/startup.md#电源故障注入)。常规回归包括启动、单轮监测、时基、块头和回压检查。需要本地录波或 ngspice 的试验分别运行 `python tests/check_sdr_recordings.py` 和 `python tests/check_ifd_power.py`，独立报告结果。

首次使用先安装两个交叉编译目标。每次修改后先暂存待提交文件，再运行第二条命令，检查版本历史、主机构建、两个 ARM 目标的固件库交叉构建、V1 时钟固件链接、Python 回归及 Lean 证明。需有完整 Git 历史。最后一条按需运行已验证的工具，计算结果写入 `target/plan/run-check01/`，重复执行需换编号。Windows 可用 `./target/release/plan.exe`。

## 编译成果保留规则

**只保留最新一次完整验证通过的一套编译成果，每个工具和目标架构各一份。** 日常使用 `python tests/verify.py`。该命令包含时钟固件链接检查，使用独立的 Cargo 临时目录。成功后更新下表中的固定文件，失败时保留上一套。正常退出或发生可处理的错误时都清理本次临时目录。

|位置|内容|
|---|---|
|`target/release/`|plan、iq、lnb-mcp、ifd-boot、ifd-sdr 和主机库|
|`target/thumbv6m-none-eabi/release/`|ARMv6-M 固件库|
|`target/thumbv8m.main-none-eabihf/release/`|ARMv8-M 固件库和 v1-clock ELF|
|`target/verified.json`|本套软件版本和以上 9 项的 SHA-256|

直接执行 Cargo 命令不会触发验证脚本。单独调试时应将 `CARGO_TARGET_DIR` 指向本次专用临时目录，用完立即清理。禁止使用 `git clean` 清理编译成果，也禁止对默认目录执行整目录 `cargo clean`，其中还保存着按编号归档的计算结果。详见[清理边界](docs/quality.md#编译与清理)。

## 版本和变更记录

**每次提交都必须更新版本和变更记录，文档、测试和硬件变更也适用。** 首次提交为 0.0.0。后续每次提交以父提交的 `Cargo.toml` 中 `package.version` 为准，仅将补丁号加 1。固件、主机工具和 MCP 读取同一软件版本。硬件 V1 保持冻结。

1. 同步更新 `Cargo.toml` 和 `Cargo.lock` 中本项目的版本，核对依赖项没有无关变化。
2. 在 [CHANGELOG.md](CHANGELOG.md) 顶部新增且仅新增一条 `## [0.0.N] - YYYY-MM-DD`。依次填写中文的“变更”“验证”“限制”，记录失败、复测、跳过项和未实测范围。原有记录保持不变。
3. 三个文件随实际改动一起暂存。运行 `python tests/check_version.py --staged` 和完整验证。若补写测试结果，重新暂存并复核。提交后核对提交号、版本及记录。未获授权不打发布标签。

提交前检查读取 Git 暂存区。本地启用方式和 CI 复核范围见[提交检查](docs/quality.md#提交检查)。发布标签使用 v0.0.N，必须匹配软件版本。
