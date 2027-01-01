# SpaceLibre-IFD · ADI 主版

**全高 PCIe Gen3 ×4 单通道 SDR 接收卡。首批目标 1～5 张，当前处于 PCB 评审，禁止按本清单投板或采购整套物料。**

[PCB 布线预览](review/PCB.svg) · [板图与检查报告](PCB.md) · [原生板图](SpaceLibre-IFD-ADI/pcb/PCB1.epcb2) · [单页原理图 PDF](review/IFD-ADI.pdf) · [嘉立创专业版工程](SpaceLibre-IFD-ADI/SpaceLibre-IFD-ADI.eprj3) · [审查物料](review/bom.csv) · [引脚表](review/signal-map.csv) · [电源表](power.csv) · [寄存器字段](registers.csv) · [主机接口](../sdr/interface.md) · [国产备选](../sdr/README.md)

推进入口为本目录。打开工程须保留 sch 和 pcb 子目录，在同一板下选择 PCB1。查看[供电与启动审查](startup.md)、[U6 全引脚与 FPGA 工程](fpga/README.md)。查看[芯片自检](auxiliary.md)、[输入切换及多子带](multiband.md)和[72 触点扩展表](expansion.csv)。严禁插机。

![已绘制的铜线与器件位置](review/PCB.svg)

上游 LNB V1 维持冻结，V2 等器件资料，只预留 2000 MHz。主版与国产备选共用全高卡和 Windows/Linux 记录目标，不能混装或互刷初始化表。[早期 TI 图](../review/README.md)用于追溯。

![ADI 主版信号、时钟、电源及 PCIe 数据路径](system.svg)

## 从中频到主机

|级别|主版器件和动作|关键约束|
|---|---|---|
|J1 → FL1|I-PEX MHF 7S，50 Ω，BFCN-1860+ 暂列|输入无直流馈电。1850～2125 MHz 联合通带、825～1100 MHz 镜像和 2.4 GHz 阻塞待验证|
|J4 → C215 和 J1 → FL1 二选一|U23 ADG918，R98 默认选择 J1，U6.K10 可选 J4，两路共用 C1 及随后全部模拟级|J4 为本卡外部交流输入，旁路 FL1，须外接预选及限幅。与 LNB 的 J4 排线接口区分|
|U1 → T1|[ADI HMC625B](https://www.analog.com/en/products/hmc625b.html) 先衰减后放大，Marki BAL-0006SMG 单端转差分|上电先最大衰减，0～31.5 dB、步进 0.5 dB。校核 LNB 实际输出、OFDM 峰均比与 ADC 满量程后逐步释放|
|U2|[ADI AD9699BBPZ-3000](https://www.analog.com/en/products/ad9699.html) 14 位实采，片内 [1、2 或 4 路同源复数 DDC 与启动核对](adc.md)|基线 2950 MS/s → 368.75 MS/s，片内八抽一，降低 FPGA 输入通道和滤波运算量|
|U5|[ADI HMC7044BLP10BE](https://www.analog.com/en/products/hmc7044b.html) 合成并分配采样、GTH 参考与 SYSREF|仅 25 MHz 为采样母基准。PCIe 时钟来自主机独立域|
|U6|AMD XCAU15P-2FFVB676I，JESD204B 解帧、过量程、计数、跨域、DMA|基线两条 7.375 Gb/s RX，四子带候选两条 9.8333 Gb/s RX。PCIe Gen3 ×4 与前端独立，主机做 OFDM 同步、频偏和周跳监测|
|电源|U7、U8 两颗 LTM4644 和六路 LT3041，[U19 单供 VCO，U8 第三路给其他时钟脚和 ADC 前级](clock.md#分轨评审)，U9 启动存储，TP1 调试触点|已接入板图。供电资格、时序、保护和热仍须验证|

非 ADI 项包括 AMD FPGA、候选配置存储、I-PEX 和排线座、无源滤波器与巴伦、逻辑缓冲及必要配套件。保留 J2 侧 U3、U4 两个 74LVC1G34 的高阻及掉电隔离设计。LNB 保有调谐权，[板间定义](../lnb-interface.csv)在两个版本沿用，LNB 侧 J4.11 只读，J4.18 高阻接收，J4.20 断开。不得通过 50 Ω 输入拖载 LNB。

## 单槽工作点

此节和 [registers.csv](registers.csv) 只对应 LNB 单 DDC。切换至本卡 J4 或改变 DDC 数量时请看[独立配置表](multiband.md)，多子带使用 [SLIF 3](../sdr/interface.md#slif-3-多子带诊断) 诊断头。解帧与分带提取已离线验证，硬件组帧及驱动待实现。

[AD9699 Rev. B](https://www.analog.com/media/en/technical-documentation/data-sheets/ad9699.pdf) 第 8 页规定 2500～3100 MS/s。把 25 MHz 乘 118 后，第二奈奎斯特区涵盖两个预置。第 37 页图 83 的复混频符号为 exp(−jθ)，保留正 IF 的负频折叠分量，混频后偏移为 f − f中心。若用正的镜像频率做同向混频，会导致边带反向。

|上游|输入 MHz|折叠中心 MHz|重合的低侧实频带 MHz|48 位 FTW|
|---|---:|---:|---:|---|
|V1|1850～2100|−975|850～1100|0xAB63CBEEA4E2|
|V2 预留|1875～2125|−950|825～1075|0xAD8F2FBA9387|

- 依据第 23 页图 54 与表 10，T1 的每臂串 25 Ω，分压中点经 100 nF 接地，每臂隔直 100 nF、对地 0.4 pF、串入 10 Ω，跨差分线 0.4 pF，ADC 内部 200 Ω。须带巴伦、走线和焊盘寄生仿真，尤其是 0.4 pF 节点。C3 隔断 U1 偏置。[Mini-Circuits 典型数据](https://www.minicircuits.com/pages/s-params/BFCN-1860%2B_VIEW.pdf)在 2000 MHz 插损 1.56 dB，在 1100 MHz 为 25.45 dB，在 2400 MHz 仅 4.00 dB。2.4 GHz 强信号可能先使模拟级压缩。FL1 需用具体批次 S 参数确认，输入电平和阻塞指标缺失时不能给出所需抑制或灵敏度合格结论。
- DDC0 使用 HB3 → HB2 → HB1。按 80% 名义通带计 295 MHz，250 MHz 两侧各余 22.5 MHz。按第 64 页表 32 核对 L/M/F/S/K = 2/2/2/1/32，HD=0，N=15，N′=16，CS=1，开启扰码和 subclass 1。CS=1 取控制位 2，指定为过量程。15 位为输出字段宽度。寄存器表为字段审查，禁止按整表直接写总线。通道映射、NCO 同步、时钟校准、链路复位、SYSREF 窗口和回读顺序仍待实现。
- 两条 RX 经 C70～C73 到 Quad 225 的 Y2/Y1 和 V2/V1。GTREF 为 V7/V6。Bank 64 的 AC19/AD19 接 SYSREF，Y17/AA17 出 SYNCB，Y18 读锁定。按 [AMD PG213](https://docs.amd.com/r/en-US/pg213-pcie4-ultrascale-plus/Artix-UltraScale-Devices-Available-GT-Quads) 选 Quad 224 评估 PCIe。C107～C114 是发送对的 220 nF 隔直候选。禁止在板端 RX 重复加主机的 TX 隔直。需在 Vivado 用准确料号验证 IP、PLL、速率、管脚方向、引脚约束、时序、配置时限及授权。
- 两版的每个块均为 16384 对 IQ，含头 65600 B，约 1.47644 GB/s。SLIF 2 偏移 54 取 2 表示 ADI，每对跨 8 个原始 tick，每块加 131072。国产备选为 1、4、65536。运行期切换版本、失锁或停钟必须终止本段，不能按 PCIe 到达时刻推算采样时间。片内群延迟和起始相位须标定，J4.20 无共同事件，不能授权同步采集或宣称 UTC 对齐。

## 参考与环路

[HMC7044B Rev. 0](https://www.analog.com/media/en/technical-documentation/data-sheets/HMC7044B.pdf) 第 8～10、15～16、32 页。U3 输出后 R9 与 R27 位于缓冲侧，C78 交流送 47 脚，48 脚 C79 交流接地。R9 和 R27 均取 270 Ω ±1%。按理想高电平 1.8 V 估算，原 33 Ω 加 47 Ω 的静态负载为 22.5 mA。调整后约 3.33 mA，在 1.95 V 和两电阻负偏 1% 时为 3.65 mA。参照 [U3 手册第 5 页](https://assets.nexperia.com/documents/data-sheet/74LVC1G34.pdf#page=5)中 1.65 V、4 mA 的输出保证条件。这里只计算静态分压支路。按 HMC7044B 表 34 使能交流输入且不启用 100 Ω 终端，近似 1 kΩ 交流负载时估算 0.79 Vpp。板上仍须检查实际共模、峰值电流、占空比、至少 300 mV/ns 边沿目标及 0.2～1.4 Vpp 摆幅。PLL1 旁路，使用 PLL2 高段 VCO，R2=1，N2=118，不倍频。CLKOUT0 除 1 到 ADC，CLKOUT2 除 16 得 184.375 MHz，SCLKOUT1 和 3 除 1024 得 2.880859375 MHz，为 LMFC 的四分之一。上述为单带参数。直耦 LVDS 采用连续 SYSREF，须验证杂散和捕获窗口。多带参数、上电顺序、端接设计与待验证项、U19 负载扫描见[时钟审核](clock.md)。用实际驱动模式确认输出摆幅、端接、共模及接收窗口。C84 跨接 12 与 11 脚。

按图 44，50 脚外接 C105=680 pF，与 R28=560 Ω 串 C106=22 nF 的支路并联。电荷泵标称 2.56 mA，按 ±25% 扫描。用手册 2949.12 MHz 的 35～40 MHz/V 作为 2950 MHz 邻近估计，电阻 ±1%，两电容分别 ±5%、±10%。这些是选型约束，需核温漂和有效电容。以 s=jω，Z=1/(sC105+1/(R28+1/(sC106)))，开环 L=Icp·Kvco·Z/(118s)。[Rust 计算](../../../tools/sdr/src/profile.rs)与[独立复数回归](../../../tests/test_sdr.py)核对标称交越 70.56 kHz、相位裕度 70.32°。32 组端点组合给出约 49.81～93.80 kHz、67.01～71.68°。这是外部 RC 连续模型，未含芯片内部极点、采样延迟、板级寄生、相噪、供电耦合和失锁重捕。交越频率不能直接当成闭环带宽。

## 电源和制造状态

[电源表](power.csv)采用 AD9699 第 5 页与第 119 页表 46 的交集，空格表示未定。按各项最大值相加，0.975 V、1.9 V、2.5 V 分别为 1452.5、518.396、62.57 mA。AVDD1 包含时钟域只计一次。这是元件额定筛选输入，整卡功耗还需加入 FPGA、时钟、模拟与转换损耗。

- 插槽 12 V 经 F1、[U25 入口保护和 R111 阻尼](entry.md)进入两颗四通道模块，待数字电源建立，再由 U6 控制模拟域。U15 接收 PERST_N，U16～U18 转换 ADC、时钟和增益控制电平。电源良好信号无法证明 ADC 管脚电压一直在容差内。详见[原厂参数、连接、仿真与限制](startup.md)。
- [AMD 管脚库](https://www.amd.com/en/developer/resources/adaptive-socs-and-fpgas/package-pinout-files/ultrascale-package-device-pinout-files.html) 中 xcau15pffvb676pkg.csv 对应 U6 全部 676 球。[UG575](https://docs.amd.com/api/khub/documents/GnuVZDIoTcrlIuu8Aok5XQ/content#page=541) 表 8-1 评审 1 mm 栅距、0.50 mm 焊盘和 0.65 mm 阻焊开窗。U2 参见 AD9699 图 129 和 [ADI BGA 指南](https://www.analog.com/en/resources/app-notes/ball-grid-array-bga-packages-and-pcb-design-guidelines.html)。U5 参见 [HCP-68-1](https://www.analog.com/media/en/package-pcb-resources/package/pkg_pdf/hittite-legacy-packages/HCP-68-1.pdf)。[T1 原图](https://markimicrowave.com/assets/d2210483-bc8a-4335-9218-361d4f7a23a7/BAL-0006SMG-SURFACE-MOUNT%20BROADBAND%20BALUN.pdf) 的地焊盘凹口目前以矩形近似。上述自建焊盘、EP 分窗与钢网仍需复核，不能直接用于贴装。
- 定版前取得嘉立创叠层与阻抗参数，按 50 Ω IF、100 Ω JESD、85 Ω PCIe 分别核算，转弯必须用相切圆弧，禁直角。优先直达、连续参考平面、换层配回流孔，独立检查过孔残桩、差分偏斜、回波、串扰与热。详见[现有走线及限制](PCB.md)。

## 验证与采购

[双面钢网与装配检查](stencil.md)覆盖正面 2070 个开口和背面 15 个开口。J1 移至 (8.40, 79.40) mm。禁止复用此前导出的正面钢网。J1、J4 两处 80 µm 减薄区见[坐标表](stencil.csv)，尚未获工厂确认。

[嘉立创专业版 4.1.140 原生网表](review/native.json)有 308 个位号、2093 个逻辑引脚和 272 个命名网络。J3 和 TP1 属于板上触点，另有 306 项采购位号。R102、R103、C96、U24、R104、C217 采用背面机贴，见[端接、时钟供电与回流](clock.md)。[逐脚记录](review/signal-map.csv)覆盖 T1、U1～U25、J1～J7、C1 和 TP1，共 1545 项。[363 个未联网引脚已注明不连接](PCB.md#原理图悬空脚复核)。[电气检查原件](review/erc.json)剩 1 组 U6 的 ATTRMATCHCODE。[立创商城](https://item.szlcsc.com/7713126.html)列出 C6755022、XCAU15P-2FFVB676I 和 FCBGA-676，半离线库按编号可查到相同品牌、型号和封装描述。原理图与 PCB 使用自建符号和封装，库内 UUID 不同。[原厂逐球比对](fpga/pins.md)已完成，自动匹配仍有警告，不能把该编号作为自动下单依据。表中短横表示当前未接，不代表允许悬空。自建符号包含未定义电气类型，ERC 无法替代电压与驱动审核。图纸变更后从 EDA 重新导出并更新[散列](review/sha256.json)，用[独立测试](../../../tests/test_ifd_adi.py)复查。

```text
cargo run --locked --features sdr --bin ifd-sdr -- adi V1 4
cargo run --locked --features sdr --bin ifd-sdr -- adi V2 6
python tests/check_sdr_recordings.py
```

只读 MCP lnb_sdr 显式传入 `{"variant":"ADI","lnb_revision":"V1","slot":4}`。支持 headers，禁止将国产原始字送入 ADI 模式。返回设计与计算结果，未向硬件写入。

[录波来源与限制](../sdr/validation.md)沿用 CH4 和 CH6 两份指纹核对的数据。各取最前 40 μs，生成 118000 点实中频，分别叠加 925 或 900 MHz 镜像干扰和独立的 2400 MHz 干扰，使用 Rust 频率字及理想 ±125 MHz 数字掩模。四组预置的镜像都落在 +50 MHz，差分响应相对注入幅度约 0 dB。2400 MHz 一组约 −79.60～−79.52 dB，只描述本次理想掩模和量化测试。不能据此给模拟滤波器、芯片或实板标出阻塞性能。

采购优先核实 [AD9699](https://www.analog.com/en/products/ad9699.html)、[HMC7044B](https://www.analog.com/en/products/hmc7044b.html) 和 [AMD C6755022](https://jlcpcb.com/partdetail/AMDXILINX-UltraScale/C6755022)。前两者原厂列为推荐新设计，不能用旧 HMC7044 的库存替代带 B 型号。[HMC7044B 经销商条目](https://www.digikey.com/en/products/detail/analog-devices-inc/HMC7044BLP10BE/27544020)有零库存记录，首批交期、最小包装、报价和嘉立创代贴可用性均未确认。305 个采购位号均已填写候选料号。0.4 pF 选 GJM1555C1HR40WB01D，公差 ±0.05 pF。25 Ω 选 [Vishay 高频薄膜](https://www.digikey.com/en/products/detail/vishay-dale-thin-film/FC0402E25R0BST0/7102839)，不以 24.9 Ω 自动替代。C105 选 [KEMET C0G](https://jlcpcb.com/partdetail/KEMET-C0402C681J3GAC7867/C2178669)。R9 与 R27 采用 [YAGEO 270 Ω](https://jlcpcb.com/partdetail/YAGEO-RC0402FR07270RL/C163474)。需逐项核查库存、包装、替代风险、射频寄生、偏压降容及钢网。合作厂商确认前不生成生产 BOM、坐标或下单包。
