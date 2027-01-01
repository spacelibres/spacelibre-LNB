# ADI 接收卡的芯片接口与自检

[单页原理图，底部 21～24 区](review/IFD-ADI.pdf) · [PCB 走线](review/PCB.svg) · [逐脚表](review/signal-map.csv) · [FPGA 约束](fpga/board.xdc) · [寄存器字段](registers.csv)

单子带基线保留单通道、V1 的 1975 MHz 与 V2 候选 2000 MHz、两条 7.375 Gb/s JESD204B、PCIe Gen3 ×4。LNB V1 不变。以下区分已布铜、寄存器计划、离线判据与尚缺的硬件实现。所有端口名以原生网表为准。

## 新增连接

|路径|接口和方向|用途与默认状态|
|---|---|---|
|U1.14 → U20 → U6.G11|DSA_ECHO → F_DSA_ECHO|5 V 侧经 1.8 V 缓冲输入，R93 下拉。移位寄存器回读，不能确认实际增益|
|U2.L9 ↔ U21.14/3 ↔ U6.B26|ADC_A0，DIR_A0 接 B25|快速检测 FD、NCO 选择、传送或触发|
|U2.L4 ↔ U21.13/4 ↔ U6.C26|ADC_B0，DIR_B0 接 C24|LMFC、NCO 选择或触发|
|U2.L11 ↔ U21.12/5 ↔ U6.D26|ADC_A1，DIR_A1 接 D24|NCO 选择或触发|
|U2.L2 ↔ U21.11/6 ↔ U6.E26|ADC_B1，DIR_B1 接 D25|NCO 选择或触发|
|U6.D23 → U21.9|AUX_OE_N|R92 拉高隔离，与 U16～U18 的使能分开。R94～R97 把方向拉低|
|U6.H9 → U5.6|CLK_SYNC|R89 下拉，避免意外同步。U5.63 的 SYSREF_REQ 仍由 D13 单独驱动|
|U6.J9 → U24.2，U24.4 → U5.62|F_CLK_WAKE、CLK_SLEEP|R90 下拉请求，R104 上拉休眠。默认休眠，J9 高请求唤醒。C217 给 U24 旁路。见[休眠顺序](clock.md#gpio3-上电休眠)|
|U5.52 → U22 → U6.H11|CLK_STATUS → F_CLK_STATUS|GPIO2 CMOS 输出相位状态，R91 下拉。与 GPIO1 的 PLL2_LOCK 分开采样|

U20、U22 用 [74LVC1G34](https://assets.nexperia.com/documents/data-sheet/74LVC1G34.pdf)，U21 用 [SN74AXC4T774](https://www.ti.com/lit/ds/symlink/sn74axc4t774.pdf)，A 侧 1.8 V，B 侧 IO1V9。C211～C214 各 100 nF。ADC 的 1.9 V 逻辑和 FPGA 之间靠 U21 隔离。开关电源和 LDO 的电流预算还缺翻转率及实际负载。还需核对掉电钳位、握手建立保持和板级逻辑电平，特别是 U5 输入要求低电平不超过 0.24 V。

## 一次受控切换

1. 遵循[启动顺序](startup.md)。停 DMA，结束当前 epoch，关闭 ADC 测试输出，AUX_OE_N 拉高，FPGA 四个数据脚高阻。确认器件供电及参考持续有效。未知状态禁止使能。任何掉电、失锁、超时、SPI 方向冲突都要撤销使能并重新自检。
2. 按 [HMC625B 的串行控制和上电表](https://www.analog.com/media/en/technical-documentation/data-sheets/hmc625b.pdf)，P/S 固定串行，PUP1、PUP2 和 LE 上电均低时为最大衰减。等待上电锁存完成，手册约 200 ms 并非保证上限。保持 LE 低，相同六位字按 MSB 先行移入两遍，第二遍比对前一字延迟六个时钟的 SEROUT。匹配后才允许 LE 锁存。衰减以 0.5 dB 为单位，编码为 63 减档位。仍需交替码检查卡死以及 IF 扫幅标定。
3. U5 在 [HMC7044B 表 3、57、58、70](https://www.analog.com/media/en/technical-documentation/data-sheets/HMC7044B.pdf) 的 CMOS 输出最低 1.6 V。3.3 V 供电的 U17、U18 B 侧 VIH 至少 2.0 V。将 R63 从对地下拉改为上拉，新增 R88。二者均为 1 kΩ 到 U8 CH3 的 V3V3_CLK。配置 SDATA 控制 0x0054 低两位为 01，GPIO1 开漏。GPIO2 经过 U22，选 CMOS。U5 的 GPIO1/2 输入功能关断。U17 读回前先释放 FPGA 数据脚并切换方向。R57、R58、R60、R61 从 10 kΩ 改为 4.7 kΩ，满足转换器对数据侧外部上拉不大于 7 kΩ 的建议。
4. 先强制交叉电平，再切到状态输出。每步分别读回 0x0050、0x0051、0x0054 并在稳定后采样，不能复用历史值。三步期望值如下。最后一步还检查 0x007D 的 bit 2 和 bit 0 为 1，bit 4 和 bit 1 为 0，拒绝从未同步或仍待同步的状态。完整顺序见[时钟审核](clock.md)。该寄存器 bit 0 的近锁指示不能替代独立的 PLL2 锁定。持续运行中仍需监测时钟有效性与参考丢失。

|阶段|0x0050|0x0051|U6.D10 锁定脚|U6.H11 状态脚|
|---|---|---|---:|---:|
|低、高|81|7D|0|1|
|高、低|7D|83|1|0|
|锁定且相位有效|29|33|1|1|

5. [AD9699 表 45](https://www.analog.com/media/en/technical-documentation/data-sheets/ad9699.pdf) 逐字段选择复用功能，先禁用再切换。保持 0x0040 的 PDWN/STBY 高两位，更新 0x0041 和 0x0042，再恢复 0x0040 低六位。核对回读后，先设 DIR 和输出锁存值，释放不驱动的 FPGA 脚，等待方向稳定后才允许拉低 AUX_OE_N。退出反向执行。表中掩码从最低位依次为 A0、B0、A1、B1，1 表示该列有效。未用线保持 ADC 弱下拉、FPGA 输入，U21 空闲时整体高阻。

|配置|40 低六位|41|42|FPGA 驱动|FPGA 观察|功能|
|---|---|---|---|---|---|---|
|idle|3F|00|FF|0|0|隔离|
|monitor|08|00|FF|0|3|A0 快速检测，B0 帧组时钟|
|hop|36|00|00|F|0|四位 NCO 选择|
|transfer|36|01|00|F|0|A0 传送，其余选择|
|trigger|36|98|FF|2|1|A0 主触发输出，B0 从触发输入|
|trigger_alt|3F|00|98|8|4|A1 主触发输出，B1 从触发输入|

以上只定义引脚功能。FD 门限与滞回、NCO 频率表、触发分配、同步跨域、FPGA IOBUF 及硬件时序未实现。LMFC 用于诊断，不能替代采样时钟或提供 UTC。改变模式应重新建立采样时间基准并记录间断。

## 功能覆盖和边界

|芯片|已接|未接或未验证|
|---|---|---|
|U1、U2|IF 增益与回读，ADC 时钟、同步、SPI、四个复用脚和两条数据通道|其余六条 SERDOUT 差分对未接，不能切八路原始采集。内部基准时 H10 悬空，E1/F1 禁接|
|U5|PLL2、25 MHz 输入、ADC 与 FPGA 时钟及两对 SYSREF、四个 GPIO、SYNC、SPI|[J5/J6](multiband.md) 引出另十对输出、四对 PLL1 参考和 OSCOUT1。CPOUT1 仍开路，PLL1 旁路，未用输出须关闭|
|U3、U4、U15、U20、U22|参考、锁定、复位和诊断缓冲|各自 1 脚 NC|
|U6、U9|QSPI、JTAG、供电许可、同步、控制、GTH 与 PCIe 端点引脚|U6 的 280 个未联网球按 [U6.csv](fpga/U6.csv) 分类。仍缺 Vivado 实现、固件烧录、驱动与传输验证|
|U7、U8|八个电源通道含核心并联、反馈、软启动及 PG|TEMP、CLKOUT 未引出，独立通道保留内部补偿，不强接 COMP。无实时电源温度回读|
|U10～U14、U19|输入、使能、设定、输出、感测及 PG|上游为固定输出，VIOC 悬空。各轨没有独立反向掉电和主动浪涌限制|
|U25|12 V 入口硬件限流和反向保护，FLAG、UVOV 开漏汇入 DIG_PG|[EN 内部上拉，CLMODE 配置锁断](entry.md)。无法单独读出故障来源|
|U16～U18、U21|电平转换、方向和使能全接|实际切换延迟、争用窗口、空闲与掉电后的钳位待测|

## 离线复核

只读 MCP `lnb_ifd_aux` 输入 `profile`、`half_db`、`echo`、`adc`、`clock` 和 `alarm`。半分贝档与回读均为 0～63，adc 是三字节回读，alarm 是 0x007D 原值。clock 是按上表先后获得的三行，每行四个整数，依次是 GPO1、GPO2、SDATA 控制字和锁定脚加两倍状态脚。没有实测记录时只能用明确标记的合成向量。返回的 aux_oe_n_model 仅评价辅助接口，调用者仍须核验供电和独立时钟、时序及数据新鲜度。该工具没有写板能力，也没有接管启动 ROM。

[独立回归](../../../tests/test_ifd_aux.py)交叉检查两份原生网表与字段。另运行 `python tests/check_ifd_power.py`，对两条开漏回路分别扫描 3.135 和 3.465 V、1% 电阻两端及 10、50、100 pF。按典型 60 Ω 下拉与 71 kΩ 接收端弱下拉，24 组 ngspice 仿真从释放到 2 V 最长 98.36 ns。模型不包括器件最慢角、PCB 分布参数、反射和采样相位，不能由此批准总线频率。
