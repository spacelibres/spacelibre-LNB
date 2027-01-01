# SpaceLibre-IFD · PCIe 12 V 入口

**只供工程复核，禁止投板、插机及上电。** [单页图 29～31 区](review/IFD-ADI.pdf) · [PCB](PCB.md) · [启动](startup.md) · [采购候选](review/bom.csv) · [逐脚网络](review/signal-map.csv)

## 电流路径和控制权

J3 A2、A3、B1～B3 → SLOT12 → F1 3 A → FUSE_OUT → U25 的 1～3 脚 → 内部开关 → 13～15 脚 → VIN12_F → U7、U8。F1 负责后备熔断，不能设定上电斜率。选择 [ADI MAX17613AATP+T](https://www.analog.com/media/en/technical-documentation/data-sheets/max17613a-max17613c.pdf)，A 型集成反向阻断、可调欠压和过压、限流、启动计时以及两路开漏告警。不得以 B、C 型代装。EN 使用内部上拉，控制先于 FPGA 配置生效。16～20 脚无连接。8 脚和 EP 接地。

|位号|连接与选值|审核要点|
|---|---|---|
|R105、R106|FUSE_OUT → [475 kΩ](https://www.digikey.com/en/products/detail/yageo/RT0603BRD07475KL/5927959) → SW_UV → [82.5 kΩ](https://www.digikey.com/en/products/detail/yageo/RT0603BRD0782K5L/1072657) → 地|4 脚。上臂偏离手册推荐的 2.2 MΩ，以额外分压电流换取更低的漏电误差。100 nA 折合 47.5 mV，原为 220 mV|
|R107、R108|FUSE_OUT → 475 kΩ → SW_OV → [59 kΩ](https://www.digikey.com/en/products/detail/yageo/RT0603BRD0759KL/5139142) → 地|5 脚。两组均使用 ±0.1%、25 ppm/K 薄膜电阻|
|R109、R110|6 脚 [150 kΩ](https://www.digikey.com/en/products/detail/yageo/RC0603FR-07150KL/726959) 到地，7 脚 [2.55 kΩ](https://www.digikey.com/en/products/detail/yageo/RT0603BRD072K55L/1072436) 到地|选择过流锁断。禁止把 CLMODE 悬空。SETI 未接长测试线，含寄生的总负载仍需核对 10 pF 上限|
|C218、C219|输入 [470 nF](https://www.digikey.com/en/products/detail/kemet/C0805C474K5RACTU/3471823)、输出 [4.7 µF](https://www.digikey.com/en/products/detail/murata-electronics/GRM21BR71E475KA73L/4905545)|输出另有八颗 22 µF，合计标称 180.7 µF。介质、温度、偏压和批差会改变有效值|
|C220|12 脚 [22 nF C0G](https://www.digikey.com/en/products/detail/kemet/C0805C223J5GACTU/2212282) 到地|设定启动消隐时间。不能设置输出压摆率|
|R35|V1V8_IO 经 10 kΩ 上拉 DIG_PG|10、11 脚与 U7.J2、U8.C3 共用 U6.E12。仅上拉电阻在 1.89 V、9.801 kΩ 时约 193 µA。需核对全部开漏漏电、掉电钳位和上升时间|

## 计算边界

按 [PCIe CEM 3.0 表 4-1 及注释](https://cdck-file-uploads-global.s3.dualstack.us-west-2.amazonaws.com/nvidia/original/3X/2/0/20a75bdbb6bc42db8b2cb0b7c77f3e492a274508.pdf#page=44)审查全高 ×4 插卡 25 W 档，12 V 范围 11.04～12.96 V，最大 2.1 A，电容 1000 µF，电流变化率上限 0.1 A/µs。限额以插槽为参考面。平台实际可用功率与复位、枚举时序还要独立确认。插槽建立至 PERST# 释放的时间不能全部留给 FPGA。

以 [U25 电气表及应用说明](https://www.analog.com/media/en/technical-documentation/data-sheets/max17613a-max17613c.pdf#page=3)为输入。[独立计算](../../../tests/test_ifd_entry.py)使用初差和 100 K 温差的乘积。对上下臂分别枚举 (1 ± 0.001)(1 ± 0.0025)，输入门限为 V比较 × (1 + R上/R下) ± 100 nA × R上。比较器上升取 1.47～1.53 V，下降取 1.42～1.48 V。漏电规格限于引脚 0～2 V。以下均为 FUSE_OUT 侧静态估计。

|项目|最小|最大|使用限制|
|---|---:|---:|---|
|欠压释放|9.827 V|10.449 V|核对保险丝、插槽和铜阻压降|
|欠压触发|9.491 V|10.109 V|不负责维持各轨稳压精度|
|过压触发|13.175 V|13.982 V|距 [LTM4644 工作上限](https://www.analog.com/media/en/technical-documentation/data-sheets/ltm4644-4644-1.pdf) 最少仅约 18 mV，不能保证拦截浪涌|
|过压恢复|12.725 V|13.527 V|故障恢复到 12.96 V 时可能尚未释放|
|连续限流设定|1.697 A|1.833 A|4500 / R110(kΩ) 得 mA，含电阻误差及芯片 ±3.5%。不限制瞬态峰值|
|启动消隐|5.399 ms|8.109 ms|C220 × 电压 / 电流。±5%、30 ppm/K，1.425～1.575 V，4.5～5.5 µA|

输入去抖 14.4～17.6 ms，正常过流消隐 18～22 ms。60 µs 限流平滑过渡只有典型值。反向阻断有判定与延迟。U25 不能替代瞬态钳位、反向关机时序及 F1 的脉冲耐量核算。尚未给带电插拔授权。以 230 mΩ 做敏感性计算，1 A 损耗 0.23 W，1.696 A 约 0.662 W。这个电阻上限的测试电流为 100 mA。热阻 33 °C/W 来自规定试板，不能外推为本板温升。需补 U5、U6 最坏活动负载、模块效率、上电安全工作区、板温及机箱气流数据。

## PCB 与制造核查

按 [ADI 90-0409](https://www.analog.com/media/en/package-pcb-resources/land-pattern/tqfn/90-0409.pdf)建立 4 × 4 mm TQFN 焊盘，脚距 0.50 mm，周边 0.30 × 0.60 mm，排距 3.85 mm，EP 2.85 × 2.85 mm。PCB1 正视中心 (112, 22) mm。入口 L1 主线宽 1.30 mm。输出经三个 Ø0.24/0.48 mm 通孔到 L8。EP 向外接四个 Ø0.20/0.40 mm 地孔到 L2，避免普通开孔落在焊盘内。

[铜图检查](../../../tests/check_ifd_copper.py)核对 F1、U25 两侧三个独立铜网、局部过孔、39 个新焊盘、阻焊和钢网。初稿脚距错误已按封装图修正。首轮锡膏导出把整块 EP 与四窗叠加，修正双面扩展属性后从实际 GTP 逐个核查，四个 1.10 mm 方窗覆盖约 59.59%。新增区域丝印到阻焊开窗最小约 0.352 mm。此分窗为工程选取，尚待工厂确认钢网厚度、回流、空洞率和散热。背面端接和其余背面器件仍有 15 个锡膏开口。

## 离线验证与整机影响

[ngspice 回归](../../../tests/check_ifd_power.py)使用本次[铜图摘要](startup.md#铜层复查)对应的 ZIP。入口模型单独运行，源电压在 100 µs 内升至 11.04、12 或 12.96 V，串 50 mΩ。取 180.7 或假设的 220 µF，负载在输出 0～5 V 随电压线性增加后恒流。16.1 ms 时开始用 60 µs 升至 1.696997 A 的限流参考，串联导通等效 230 mΩ。以最短消隐期末前 0.1 µs 的输入输出差与 400 mV 作比较，手册的差压测试条件为 24 V。忽略控制环、寄生振铃、分压及静态电流。

|设定负载|组数|期末前压差|24 ms 时输出|
|---|---:|---:|---:|
|空载|6|小于 0.004 mV|11.04～12.96 V|
|1 A|6|约 0.230 V|10.76～12.68 V|
|2 A|6|6.713～8.633 V|强制断开后低于 0.045 V|

2 A 组明确施加开关断开激励。仿真只说明负载对充电的影响，未验证保护芯片会按时关断。上述结果不得作为插槽浪涌、真实启动、功率或温升证据。

[只读入口核查](../../../docs/verification.md#插槽入口判据)只接受 DIG_PG 建立后同一轮的保守观测值。可选 slot_window 依次输入 12 V 最低 mV、最高 mV、峰值 mA、最大绝对变化率 mA/µs、其他插槽供电合计峰值 mW、DIG_PG 全程有效布尔值。前五项为非负 u32，须含仪器不确定度。峰值电流要求 1～1696 mA，峰值乘最高电压向上取整至 mW 后加其他功耗不得超过 25000 mW。缺测不判通过。尚无这组实测值，不能用模型补齐。该判据不处理初始浪涌。

冻结的 LNB V1 继续独立 USB 供电，25 MHz 高阻参考和控制权不变。J1 的 1975/2000 MHz 两档及 J4 宽带共用一颗 ADC，射频、差分主线、板框和记录格式未改。入口电流瞬变仍可能通过地回流影响参考、PLL、ADC 和 JESD。新增开漏只能拉低合并状态，电源崩溃时不保证 U6 能记录原因。要求故障后停止接收，隔离控制、撤销模拟使能、作废当前记录轮次。过流锁断须断电排故。重新获许可后复核供电、时钟锁定、SYSREF、ILAS 及时间戳，不能跨故障推定相位连续或无周跳。真实控制时延、掉电、抗干扰、PCIe 枚举与两台主机的持续采集仍待验证。
