# 接收卡 U6 配置、闲置引脚和接地

[单页原理图](../review/IFD-ADI.pdf) · [逐球清单](U6.csv) · [约束](board.xdc) · [启动审查](../startup.md) · [不接引脚](../PCB.md#原理图悬空脚复核)

## 封装与证据

用嘉立创器件库复查 [C6755022](https://item.szlcsc.com/7713126.html) 的 XCAU15P-2FFVB676I。原库 676 个盘号及中心对齐本卡网格，最大偏差小于 0.001 mm。两侧网表已同步供应商、型号、料号和该器件的 3D 资源及变换。绑定不证明模型方向、净空或实物可贴装。保留自建符号及封装，未套用原库标识，ERC 的 ATTRMATCHCODE 仍待人工核准。

在隔离副本中按同一料号放置库件。只修改供应商属性未消除 U6 报警。临时把本地封装改成原库同名后，ERC 不再提示，实际铜盘没有随之改变。恢复本地名后报警重现。正式工程保留 `SL_FFVB676_REVIEW` 和本地标识。不要使用原库封装覆盖本地定义，也不要靠改名消警。

[独立铜图检查](../../../../tests/check_ifd_copper.py)按 U6 的 26 × 26 坐标核对 GTL、GTS、GTP，每层均有 676 个圆形开口或焊盘，直径依次为 0.50、0.65、0.50 mm。它核查导出图元，不能验证阻焊对位、实物印刷或回流良率。

原库铜盘 Ø0.45 mm、阻焊 Ø0.55 mm、八边形钢网，与本卡不同。按 [AMD UG575 v1.23 第 541～542 页](https://docs.amd.com/api/khub/documents/GnuVZDIoTcrlIuu8Aok5XQ/content#page=541)复核 1 mm 节距方案，保留本卡 Ø0.50 mm NSMD 铜盘、Ø0.65 mm 阻焊、Ø0.50 mm 圆形锡膏开口。文档讨论的 5 mil 为 0.127 mm，本卡候选 0.12 mm，需按[双面钢网](../stencil.md)复核共面度与印刷。原库封装导出 FCBGA-676.efoo 的 SHA-256 为 `3049dea89f671d0c237e7e623caf2fe34daab9ba7787b123a63b4584ff72f422`。

用 [AMD 原厂管脚库](https://www.amd.com/en/developer/resources/adaptive-socs-and-fpgas/package-pinout-files/ultrascale-package-device-pinout-files.html)的 Artix UltraScale+ 归档执行 `python tests/check_ifd_package.py <本地ZIP路径>`。该独立检查固定了本次文件的 SHA-256，其他版本要先复核差异。原包不随仓库分发。

|输入|SHA-256|
|---|---|
|AMD ZIP|b6398572a94213a03961501ce96cbabba1266a0f5c8525c618ef6b62ba490de8|
|usaall/xcau15pffvb676pkg.csv|fea7c3e98a966605acdbe82bf21d54e453ad6e34e652ad2a228b223dbd1d31ff|

U6 原理图及管脚表的 676 个球号和功能名与文件一致。图、板和管脚表网络一致。[PCB 测试](../../../../tests/test_ifd_pcb.py)另查 A1 方向、26 × 26 个焊盘中心和 1 mm 栅距。原厂管脚库不能确认自建焊盘、阻焊、钢网、贴装能力或供货批次。

## 高速收发器

按 [AMD UG576 第 338 页](https://docs.amd.com/api/khub/documents/X8hVhAx~JVBkxiZRAjsdRg/content#page=338)区分长期闲置的接收端、发送端和参考端。此卡不预留闲置接收对作为后续输入。

|Quad|有效接口|永久接地的 RX|不连接的 TX 和参考|
|---|---|---|---|
|224|PCIe ×4、REFCLK0|无|REFCLK1|
|225|JESD 接收 0、1，REFCLK0|2 的 T1/T2，3 的 P1/P2|四对 TX、REFCLK1|
|226|无|0 的 M1/M2，1 的 K1/K2，2 的 H1/H2，3 的 F1/F2|四对 TX、REFCLK0/1|

- 12 个 RX 球在 L1 以 0.14 mm 线宽进入既有地孔，成品孔设计值 0.20 mm，焊盘直径 0.40 mm。F、H、K、M、P 行各两条直线。T1 和 T2 经过相邻 R 行地焊盘，各用一个相切 45° 圆弧接入对角线。T2 和 P1 共用孔心 (67, 43) mm 的地孔。无新增过孔或活跃差分对改线。
- 16 个 TX 球、8 个参考球保持不连接。禁止为闲置参考实例化 IBUFDS_GTE4，禁止使能已接地的 RX。生成 IP 后须检查实际通道、共享 PLL、参考选择、掉电控制和 GTPOWERGOOD 时序。若工具保留了空闲参考缓冲器，当前不接条件即失效。
- 仅有 ADC 的 SERDOUT0/1 接入。切换 J1/J4 或增加同源子带不会增加物理输入数。当前工程没有实现新增 JESD 通道或全速原始数据连续输出。

## 配置和调试

[AMD UG570](https://docs.amd.com/r/en-US/ug570-ultrascale-configuration/Configuration-Pin-Definitions)规定配置脚偏置。M2、M1、M0 依次是 AF12、AA9、AA10，固定 001。U9 为单片 1.8 V Flash。上电先以单线读配置头，再由位流切换到四线。R43 保持 22 Ω 串联。以下上拉均到 V1V8_IO。

|位号|球或功能|现值|依据|
|---|---|---|---|
|R44|AA12 FCS_B|2.4 kΩ|按推荐值，原 10 kΩ 超过 4.7 kΩ 上限|
|R45、R46|AC11 D02、AE11 D03|各 4.7 kΩ|原 10 kΩ，按 SPI 模式偏置|
|R47|AB9 PROGRAM_B|2.4 kΩ|给 4.7 kΩ 上限留出正公差余量|
|R48、R49|W10 INIT_B、AB11 DONE|各 4.7 kΩ|保持原标称值|
|R50、R51|TP1 的 TMS、TCK|各 10 kΩ|维持调试口偏置，外接调试器须核验驱动能力|

[ngspice 测试](../../../../tests/check_ifd_power.py)从网表取值。1.71 和 1.89 V，初始和附加阻值变化各取同向 ±1%，假设外部负载 5、15、30 pF。电源已稳定，节点从 0 V 释放，仅计外部 RC。在 24 个组合中，2.4 kΩ 到达 70% 供电的时间为 14.160～88.429 ns，4.7 kΩ 为 27.730～173.172 ns。70% 为比较阈值。四个变更的外部上拉同时被拉低时电流合计小于 2.428 mA，按 1.89 V 折算功率小于 4.59 mW。该值不含其余上拉、内部偏置、SPI 翻转、调试器和闪存电流。仍需核对灌电流、CCLK 反射、复位脉冲、电源爬升和实际负载。

POR_OVERRIDE 拉低。上电初期不得仅用 DONE、INIT_B 的高电平判断成功。验证流程须确认供电有效、复位低电平、随后有效释放及配置完成，再核对 PERST_N 和用户控制接管。PCIe 枚举前所需时间、配置速率、镜像大小和掉电恢复均待 Vivado 与实板验证。

## 复用边界和故障

177 个闲置 I/O 分布在 Bank 64、65、66、84、85、86，依次为 46、52、31、24、10、14 球。W9 固定高，配置期不依赖内部上拉。用户模式请求 Pullnone。禁止使用外部 VRP 的 DCI 或要求外部 VREF 的输入。Bank 65 不使用 BPI、双 Flash、外部配置时钟或外部地址选择。[UG908](https://docs.amd.com/r/2025.2-English/ug908-vivado-programming-debugging/Artix-Virtex-and-Kintex-UltraScale-Bitstream-Settings)对应约束为 PERSIST 关闭、EXTMASTERCCLK_EN 禁用。XDC 只表达意图，未在厂商工具内验证。

- 按 [UG580](https://docs.amd.com/api/khub/documents/DLdo8Aiuh9s2hefZMHZ9NQ/content#page=65)禁用 SYSMON I²C，核对 43h 的 I2C_EN。P19、N19、AA23 无外接总线。复核配置前后状态。P19、T19 不用于 Tandem PCIe。插槽复位经 U15 进 AF17。
- 不改动 LNB V1 的天线、降频、供电、时钟或控制权。J2.18 仍为高阻 25 MHz 参考，J2.11 只读锁定，J2.20 不接。不能据共参考推定采样绝对时刻。J1 的 1975 MHz 和预留 2000 MHz、J4、ADC 近端端接及 IF 回流保持原设计。
- U5 唤醒前后及撤静音前必须核验 [PLL1 关闭](../clock.md)。供电、配置、参考、PLL、SYSREF、JESD 或 DMA 连续性异常均须停止接收、作废当前记录轮次，重新建链后从新轮次开始。不能拼接缺失样本或把失锁后的载波相位当作连续。当前为离线判据，未验证热边界、时钟抖动、模拟回波、硬件联锁或记录连续性。
